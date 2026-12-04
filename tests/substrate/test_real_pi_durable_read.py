"""Opt-in hosted proof of one ordinary durable run through the real local Pi peer."""

import asyncio
import inspect
import json
import os
import re
import secrets
import time
from dataclasses import replace
from pathlib import Path

import pytest

from constructicon.api.control import ControlPlane
from constructicon.api.system import Constructicon
from constructicon.core.control import CancellationResult, RunSubmission
from constructicon.core.errors import ContractViolation
from constructicon.core.grants import ModelSelection, Posture
from constructicon.core.identity import Digest, digest
from constructicon.core.manifest import parse_manifest_json
from constructicon.core.workspace import acquisition_id_for
from constructicon.substrate.executors.linux import (
    LinuxLauncher,
    ProcessExchangeError,
    ProcessResult,
)
from constructicon.substrate.executors.pi_local import LOCAL_TIMEOUT_S, SERVER_BINARY
from constructicon.substrate.executors.pi_protocol import PiDecoder, ReadCall
from constructicon.substrate.executors.pi_provider import PiReadProvider
from constructicon.substrate.executors.pi_read import PI_LOCAL_MODEL
from constructicon.substrate.git.acquisition import AcquisitionPaths, acquisition_guard
from constructicon.substrate.git.authority import GitAuthority
from constructicon.substrate.git.contained import ContainedWorkspaceProvider
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.api.test_common_workspace_read import SCOPE, definition, descriptors, graph, register
from tests.api.test_control_response_loss import RUN_ACTOR
from tests.conftest import await_attempt_terminal
from tests.gitworld import seed_authority
from tests.substrate.test_linux_containment import launcher as launcher
from tests.substrate.test_pi_read import grants
from tests.substrate.test_real_pi_local_read import answer_matches, tool_text_matches
from tests.substrate.test_real_pi_startup import pi_startup_launcher as pi_startup_launcher

CAPABILITY = "pi-read-local"
WORKSPACE = "pi-workspace"
FILENAME = "fixture.txt"
_LINUX_SIGABRT_RETURNCODE = -6
# GCC 14.2 libstdc++-v3/libsupc++/vterminate.cc:59-78 prints the type and what().
# glibc 2.39 sysdeps/gnu/errlist.h:261 supplies the English EAGAIN text.
_RESOURCE_UNAVAILABLE_LINES = [
    b"terminate called after throwing an instance of 'std::system_error'",
    b"  what():  Resource temporarily unavailable",
]
_LOADER_COMMAND = (
    "/usr/bin/python3", "-I", "-c", "import os, sys; os.execv(sys.argv[1], sys.argv[1:])",
    SERVER_BINARY, "--version",
)
# Pinned b12069 common/build-info.cpp.in defines the line printed by --version.
_VERSION = b"version: 0.8.0-dev (build 12069, commit e6192de0a)"
_LOADER_ERRORS = {
    b"cannot open shared object file: No such file or directory": "missing_shared_object",
    b"cannot open shared object file: Permission denied": "shared_object_permission_denied",
    b"failed to map segment from shared object": "shared_object_mapping_failed",
}
_KNOWN_SONAMES = {
    b"libllama-server-impl.so", b"libllama.so.0", b"libggml.so.0", b"libggml-base.so.0",
    b"libggml-cpu.so.0", b"libomp.so.5", b"libgomp.so.1", b"libstdc++.so.6",
    b"libgcc_s.so.1", b"libc.so.6", b"libm.so.6", b"libllama-common.so.0", b"libmtmd.so.0",
    b"libssl.so.3", b"libcrypto.so.3", b"ld-linux-x86-64.so.2",
}


def loader_error(stderr: bytes) -> dict[str, str | None]:
    # Publish fixed values only. Unrecognized paths, messages and SONAMEs stay private.
    match = re.search(
        rb"^/opt/pi-local/llama-server: error while loading shared libraries: "
        rb"([^:\r\n]{1,128}): ([^\r\n]{1,128})$",
        stderr, re.MULTILINE,
    )
    if match is None:
        return {"loader_error": None, "loader_soname": None}
    soname, message = match.groups()
    return {
        "loader_error": _LOADER_ERRORS.get(message, "shared_object_load_failed"),
        "loader_soname": soname.decode("ascii") if soname in _KNOWN_SONAMES else None,
    }


def loader_evidence(result: ProcessResult) -> dict[str, bool | int | str | None]:
    version_matches = _VERSION in result.stderr.splitlines()
    return {
        "returncode": result.returncode,
        "payload_returncode": result.payload_returncode,
        "timed_out": result.timed_out,
        "bound_exceeded": result.bound_exceeded is not None,
        "pinned_version_observed": version_matches,
        "passed": (result.returncode == result.payload_returncode == 0
                   and not result.timed_out and result.bound_exceeded is None
                   and version_matches),
        **loader_error(result.stderr),
    }


async def require_version(server: LinuxLauncher, tmp_path: Path, report: dict) -> None:
    workspace = tmp_path / "loader-probe"
    workspace.mkdir(mode=0o700)
    paths = AcquisitionPaths(tmp_path / "loader-guard", acquisition_id_for("pi-local-loader", 1))
    async with acquisition_guard(paths) as guard:
        result = await server.run(
            _LOADER_COMMAND, workspace=workspace, posture=Posture.WRITE,
            guard_fds=(guard,), timeout_s=30,
        )
    evidence = loader_evidence(result)
    report["loader_probe"] = evidence
    assert evidence["passed"] is True


def peer_startup_evidence(result: ProcessResult) -> dict[str, int | str | None]:
    evidence: dict[str, int | str | None] = {
        "peer_startup_failure": None, "peer_launch_errno": None, "peer_child_returncode": None,
        "peer_abort_diagnostic": None,
    }
    if (result.stdout or result.timed_out or result.bound_exceeded is not None
            or result.payload_returncode != result.returncode):
        return evidence
    # The supervisor attests the wrapper status. Only the final wrapper
    # marker supplies the bounded detail; server log text is never published.
    # src/constructicon/substrate/executors/pi_local.py:33 writes the marker;
    # :45 binds launch errno, :85 binds poll status, and :87 binds the deadline.
    match = re.search(rb"\npi-local-startup:(70|71|72):(-?[0-9]{1,3})?\n\Z", result.stderr)
    if match is None or int(match[1]) != result.payload_returncode:
        return evidence
    code, value = int(match[1]), int(match[2]) if match[2] is not None else None
    if code == 70 and (value is None or 1 <= value <= 255):
        evidence.update(peer_startup_failure="server_launch_failed", peer_launch_errno=value)
    elif code == 71 and value is not None and -64 <= value <= 255:
        evidence.update(
            peer_startup_failure="server_exited_before_ready", peer_child_returncode=value,
        )
        if (value == _LINUX_SIGABRT_RETURNCODE
                and result.stderr[:match.start()].splitlines()[-2:] == _RESOURCE_UNAVAILABLE_LINES):
            evidence["peer_abort_diagnostic"] = "system_error_resource_unavailable"
    elif code == 72 and value is None:
        evidence.update(peer_startup_failure="server_readiness_deadline")
    return evidence


def tool_evidence(call: ReadCall, value: str) -> dict[str, bool | str | None]:
    path = call.arguments.get("path")
    if path == FILENAME:
        path_form = "bare"
    elif path == f"./{FILENAME}":
        path_form = "dot_relative"
    elif path == f"/workspace/{FILENAME}":
        path_form = "workspace_absolute"
    elif "path" not in call.arguments:
        path_form = "missing"
    else:
        path_form = "other"
    arguments_match = call.arguments == {"path": FILENAME}
    # A correlated tool-result message is retained only after validating isError=false.
    success_observed = call.result is not None
    content = call.content
    single_text_block = None
    if content is not None:
        single_text_block = (
            isinstance(content, list) and len(content) == 1 and isinstance(content[0], dict)
            and content[0].get("type") == "text" and isinstance(content[0].get("text"), str)
        )
    content_matches = tool_text_matches(content, value) if content is not None else None
    return {
        "read_path_form": path_form,
        "read_arguments_match": arguments_match,
        "read_correlated_success_observed": success_observed,
        "read_single_text_block": single_text_block,
        "read_content_matches": content_matches,
        "tool_result_matches": (
            arguments_match and call.started and call.ended and success_observed
            and content_matches is True
        ),
    }


def pi_rpc_usage_evidence(
    decoder: PiDecoder | None = None, result: ProcessResult | None = None,
) -> dict[str, int | str | None]:
    evidence: dict[str, int | str | None] = {
        "input_tokens": None,
        "output_tokens": None,
        "assistant_turns": None,
        "all_zero_turns": None,
        # Pi RPC may normalize upstream omissions to zero, even in a nonzero aggregate.
        "upstream_completeness": "unknown",
    }
    if decoder is not None and result is not None:
        usage = decoder.outcome(result).usage
        if usage is not None:
            # The decoder has verified every assistant's usage tuple and total.
            totals = [message["usage"]["totalTokens"] for message in decoder.messages
                      if message["role"] == "assistant"]
            evidence.update(
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                assistant_turns=len(totals),
                all_zero_turns=totals.count(0),
            )
    return evidence


def record_worker_result(report: dict, decoder: PiDecoder, result: ProcessResult) -> None:
    report.update(
        worker_joined=True, worker_returncode=result.returncode,
        worker_payload_returncode=result.payload_returncode,
        worker_elapsed_s=result.elapsed_s, worker_timed_out=result.timed_out,
        worker_bound_exceeded=result.bound_exceeded is not None,
        pi_rpc_usage=pi_rpc_usage_evidence(decoder, result),
    )


@pytest.mark.skipif(os.environ.get("PI_DURABLE_LOCAL_REQUIRED") != "1",
                    reason="manual durable local READ was not selected")
async def test_one_durable_local_read(pi_startup_launcher, tmp_path, monkeypatch):
    directory = Path(os.environ["PI_DURABLE_EVIDENCE_DIRECTORY"])
    start = time.monotonic()
    report = {
        "terminal": None, "checkpoint_observed": None,
        "worker_answer_matches": None, "durable_answer_matches": None,
        "read_path_form": None, "read_arguments_match": None,
        "read_correlated_success_observed": None,
        "read_single_text_block": None, "read_content_matches": None, "tool_result_matches": None,
        "workspace_unchanged": None, "leases_closed": None, "leases_released": None,
        "payloads_removed": None, "cancel_status": None, "timed_out_waiting_for_terminal": None,
        "binding_matches": None, "route_ready": None, "route_revoked": None,
        "loader_probe": None, "worker_exchanges": 0, "peer_exchanges": 0,
        "peer_live_at_worker_return": None,
        "peer_joined": None, "peer_cancelled": None, "peer_returncode": None,
        "peer_payload_returncode": None, "peer_timed_out": None, "peer_bound_exceeded": None,
        "peer_startup_failure": None, "peer_launch_errno": None, "peer_child_returncode": None,
        "peer_abort_diagnostic": None,
        "peer_loader_error": None, "peer_loader_soname": None,
        "worker_joined": None, "worker_exchange_error": None,
        "same_acquisition_guards": None, "failure_type": None,
        "worker_returncode": None, "worker_payload_returncode": None, "worker_elapsed_s": None,
        "worker_timed_out": None, "worker_bound_exceeded": None,
        "prompt_accepted": None, "stdout_eof": None, "protocol_settled": None,
        "protocol_damage_count": None, "protocol_refused": None, "read_calls": None,
        # Keep the legacy total fields nullable for readers of older receipts.
        "input_tokens": None, "output_tokens": None,
        "pi_rpc_usage": pi_rpc_usage_evidence(),
        "actions_billed_minutes": None,
        "provider_api_billable": False,
    }
    try:
        await durable_read(pi_startup_launcher, tmp_path, monkeypatch, report)
    except Exception as exc:
        report["failure_type"] = type(exc).__name__[:80]
        raise
    finally:
        report["elapsed_s"] = time.monotonic() - start
        (directory / "read.json").write_text(
            json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8",
        )


async def durable_read(pi_startup_launcher, tmp_path, monkeypatch, report):
    root = Path(os.environ["M8_PI_LOCAL_ROOT"])
    receipt = json.loads(root.with_suffix(".json").read_text(encoding="utf-8"))
    worker, _ = pi_startup_launcher
    server = replace(worker, runtime_root=root, expected_runtime=Digest(receipt["runtime_digest"]))
    report["runtime"] = {"pi": str(worker.expected_runtime), "server": str(server.expected_runtime)}
    await require_version(server, tmp_path, report)
    value = secrets.token_hex(12)
    authority = GitAuthority(seed_authority(tmp_path, {FILENAME: value}), tmp_path / "legacy")
    snapshot = ContainedWorkspaceProvider(
        authority, root=tmp_path / "workspace", target_ref="refs/heads/main",
        provider_id=WORKSPACE, posture=Posture.READ, launcher=worker,
    )
    revision = str(digest("pi-durable-local-workspace", 1, (
        inspect.getsource(ContainedWorkspaceProvider), snapshot.provider_id,
        snapshot.target_ref, snapshot.posture.value, worker.revision,
    )))
    executor = PiReadProvider.local(
        worker, server, workspace_provider=snapshot, workspace_capability_id=WORKSPACE,
        workspace_revision=revision, acquisition_root=tmp_path / "executor",
    )
    route_identity = executor.identity.provider_route
    assert route_identity is not None and route_identity.build_digest == server.expected_runtime
    report["executor_revision"] = executor.identity.revision
    report["route_identity"] = route_identity.model_dump(mode="json")
    report["workspace_revision"] = revision
    selected_grants = grants().model_copy(update={
        "model_selection": ModelSelection(kind="explicit", model=PI_LOCAL_MODEL),
        "timeout_s": LOCAL_TIMEOUT_S,
    })
    journal = SqliteJournal(tmp_path / "control.sqlite")
    system = Constructicon(
        journal=journal, root_grants=selected_grants,
        capabilities={CAPABILITY: executor, WORKSPACE: snapshot},
        catalog=descriptors(CAPABILITY, executor, WORKSPACE, revision),
    )
    control = ControlPlane(system=system, store=journal)
    original = LinuxLauncher.exchange
    peer_task = route = peer_guards = None

    async def observe_exchange(self, command, **kwargs):
        # Observe the production exchanges without replacing launch, IO, or teardown.
        nonlocal peer_task, route, peer_guards
        if self is server:
            report["peer_exchanges"] += 1
            assert report["peer_exchanges"] == 1
            peer_task = asyncio.current_task()
            peer_guards = kwargs["guard_fds"]
            assert kwargs["posture"] is Posture.WRITE and kwargs.get("pi_peer") is None
            result = None
            try:
                result = await original(self, command, **kwargs)
                return result
            except ProcessExchangeError as exc:
                result = exc.result
                raise
            finally:
                if result is not None:
                    report.update(
                        peer_returncode=result.returncode, peer_timed_out=result.timed_out,
                        peer_payload_returncode=result.payload_returncode,
                        peer_bound_exceeded=result.bound_exceeded is not None,
                    )
                    report.update(peer_startup_evidence(result))
                    if report["peer_startup_failure"] == "server_exited_before_ready":
                        report.update({
                            f"peer_{key}": value
                            for key, value in loader_error(result.stderr).items()
                        })
        assert self is worker and kwargs["posture"] is Posture.READ
        report["worker_exchanges"] += 1
        assert report["worker_exchanges"] == 1
        assert 0 < kwargs["timeout_s"] <= LOCAL_TIMEOUT_S
        report["same_acquisition_guards"] = (
            len(kwargs["guard_fds"]) == 2 and kwargs["guard_fds"] == peer_guards
        )
        route = kwargs["pi_peer"]
        route.require_current()
        report["route_ready"] = True
        workspace = kwargs["workspace"]
        unchanged = (sorted(path.name for path in workspace.iterdir()) == [FILENAME]
                     and (workspace / FILENAME).read_bytes() == value.encode())
        assert unchanged
        conversation = kwargs["conversation"]
        result = None
        try:
            result = await original(self, command, **kwargs)
        except ProcessExchangeError as exc:
            result = exc.result
            report["worker_exchange_error"] = True
            raise
        else:
            report["worker_exchange_error"] = False
        finally:
            decoder = conversation.decoder
            report.update(
                workspace_unchanged=unchanged and (
                    sorted(path.name for path in workspace.iterdir()) == [FILENAME]
                    and (workspace / FILENAME).read_bytes() == value.encode()
                ),
                peer_live_at_worker_return=peer_task is not None and not peer_task.done(),
                prompt_accepted=decoder.accepted, stdout_eof=decoder.eof,
                protocol_settled=decoder.settled, protocol_damage_count=decoder.damage_count,
                protocol_refused=decoder.refused, read_calls=len(decoder.calls),
            )
            if result is not None:
                record_worker_result(report, decoder, result)
            if decoder.final is not None:
                report["worker_answer_matches"] = answer_matches(decoder.final, value)
            if len(decoder.calls) == 1:
                call, = decoder.calls.values()
                report.update(tool_evidence(call, value))
        return result

    monkeypatch.setattr(LinuxLauncher, "exchange", observe_exchange)
    before = authority.read_ref(snapshot.target_ref)
    assert before is not None
    await executor.qualify()
    await control.startup()
    submitted = None
    try:
        await register(control)
        submitted = await control.runs_start(
            RUN_ACTOR, proposal=graph(CAPABILITY, WORKSPACE),
            inputs={"issue": {"title": FILENAME}}, idempotency_key="durable-local-pi-read",
        )
        assert isinstance(submitted, RunSubmission)
        try:
            terminal = await await_attempt_terminal(
                journal, submitted.run_id, baseline_event_seq=0, timeout_s=LOCAL_TIMEOUT_S + 30,
            )
        except TimeoutError:
            report["timed_out_waiting_for_terminal"] = True
            async with asyncio.timeout(15):
                cancellation = await control.runs_cancel(
                    RUN_ACTOR, run_id=submitted.run_id,
                    idempotency_key="stop-durable-local-pi-read",
                )
                assert isinstance(cancellation, CancellationResult)
                report["cancel_status"] = cancellation.status
                terminal = await await_attempt_terminal(
                    journal, submitted.run_id, baseline_event_seq=0, timeout_s=10,
                )
                report["terminal"] = terminal.kind
            raise
        report["terminal"] = terminal.kind
    finally:
        await control.shutdown()
        if peer_task is not None:
            report["peer_joined"] = peer_task.done()
            report["peer_cancelled"] = peer_task.cancelled()
        if route is not None:
            try:
                route.require_current()
            except ContractViolation:
                report["route_revoked"] = route._closed and route._fd is None
            else:
                report["route_revoked"] = False
        report["payloads_removed"] = not (
            list(snapshot.root.glob("payloads/*"))
            or list(executor.acquisition_root.glob("payloads/*"))
        )
        report["workspace_unchanged"] = (report["workspace_unchanged"] is True
                                         and authority.read_ref(snapshot.target_ref) == before)
        if isinstance(submitted, RunSubmission):
            rows = journal.capability_leases(submitted.run_id)
            report["leases_closed"] = (
                len(rows) == 2 and {row.binding_id for row in rows} == {"executor", "workspace"}
                and all(row.state == "closed" for row in rows)
            )
            report["leases_released"] = (
                report["leases_closed"] and all(row.disposition == "released" for row in rows)
            )

    assert report["terminal"] == "RunSucceeded"
    manifest_hash = journal.run_manifest_hash(submitted.run_id)
    assert manifest_hash is not None
    manifest_json = journal.load_manifest_json(manifest_hash)
    assert manifest_json is not None
    manifest = parse_manifest_json(manifest_json)
    resolved, = manifest.resolved_components
    bindings = {binding.binding: binding for binding in manifest.capability_bindings}
    report["binding_matches"] = (
        resolved.scope == SCOPE and resolved.resolved_version == definition().content_hash()
        and resolved.implementation_digest == definition().body.source_digest
        and bindings["executor"].capability_id == CAPABILITY
        and bindings["executor"].revision == executor.identity.revision
        and bindings["workspace"].capability_id == WORKSPACE
        and bindings["workspace"].revision == revision
        and all(binding.effective_grants == selected_grants for binding in bindings.values())
    )
    checkpoint = journal.checkpoint(submitted.run_id, rows[0].path)
    report["checkpoint_observed"] = checkpoint is not None
    assert checkpoint is not None
    answer = checkpoint.outputs["summary"].payload
    report["durable_answer_matches"] = isinstance(answer, str) and answer_matches(answer, value)
    assert all(report[key] is True for key in (
        "durable_answer_matches", "tool_result_matches", "workspace_unchanged", "leases_released",
        "payloads_removed", "binding_matches", "route_ready", "route_revoked",
        "peer_live_at_worker_return", "peer_joined", "peer_cancelled", "worker_joined",
        "prompt_accepted",
        "stdout_eof", "protocol_settled", "same_acquisition_guards",
    ))
    assert report["worker_exchanges"] == report["peer_exchanges"] == report["read_calls"] == 1
    assert report["worker_returncode"] == report["worker_payload_returncode"] == 0
    assert report["protocol_damage_count"] == 0 and report["protocol_refused"] is False
    assert report["worker_timed_out"] is report["worker_bound_exceeded"] is False
