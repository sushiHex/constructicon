"""Portable leased lifecycle proof; no credential, vendor binary or network."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest
from examples.change_review_commit import DOCUMENT_MAX_BYTES, ReviewSubject, expected_review_objects
from examples.source_review_consumer import recover_source_review, run_source_review
from examples.source_review_rehearsal import (
    OfflineApproval,
    _prepare,
    instruction_for,
    leased_window,
    rehearse_with_lifecycle,
)

from constructicon.api import source_review_guest
from constructicon.api.change_review_source import (
    EXECUTOR,
    WORKSPACE,
    SourceReviewInput,
    source_run_id,
)
from constructicon.api.claude_qualification import require_coherent
from constructicon.core.address import GitSha
from constructicon.core.errors import ContractViolation
from constructicon.core.executor import (
    ExecutorError,
    ExecutorFailure,
    ExecutorSuccess,
    RateLimitInfo,
    TaskSpec,
    Usage,
)
from constructicon.core.grants import EffectiveGrants, ModelSelection, Posture
from constructicon.core.identity import digest
from constructicon.core.native_operator import (
    NativeEgressIdentityV1,
    NativeOperatorExecutorProfileV3,
    NativeOperatorGrantPolicyV3,
    NativeOperatorIsolationProfileV3,
    NativeOperatorLaunchIdentityV3,
    NativeOperatorStoreIdentityV1,
)
from constructicon.core.qualification import QualificationAuthorization
from constructicon.core.run import RunStatus
from constructicon.core.workspace import acquisition_id_for
from constructicon.substrate._lifetime import finish_owned
from constructicon.substrate.executors import claude_provider as native
from constructicon.substrate.executors.claude_native import ClaudeNativeVendor
from constructicon.substrate.executors.claude_protocol import ClaudeAuthMode
from constructicon.substrate.executors.claude_read_worker import READ_PROGRAM, READ_WORKER_LIMITS
from constructicon.substrate.executors.egress import (
    EgressDestination,
    EgressPolicy,
    identity_digests,
)
from constructicon.substrate.executors.linux import LinuxLauncher, ProcessLimits, ProcessResult
from constructicon.substrate.executors.operator_store import BindingCheck
from constructicon.substrate.git import contained
from constructicon.substrate.git.acquisition import AcquisitionPaths
from constructicon.substrate.git.authority import _remove_tree
from constructicon.substrate.git.review_custody import SourceReviewCustody
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.e2e.test_source_review_rehearsal import AFTER, BEFORE, _document, _read_worker, _subject
from tests.gitworld import push_to_main
from tests.substrate.source_review_fixture import (
    SCRIPTED_SOURCE_TREE,
    assemble_source_review,
    placed_for_reservation,
)
from tests.substrate.source_review_installed import assert_wheel_imports, wheel_command
from tests.substrate.test_claude_read import NATIVE_UUID, SESSION, Peer, lifecycle
from tests.substrate.test_claude_write_worker import custody as write_custody  # noqa: F401
from tests.substrate.test_claude_write_worker import read_custody as read_custody
from tests.substrate.test_contained_workspace import context, stale_row
from tests.substrate.test_contained_workspace import provider as provider


def mark(name):
    return digest("claude-provider-test", 1, name)


async def portable_dispose(closure, paths, *, disposition="discard", candidate_ref=None):
    """Only Linux directory/flock custody is substituted; closure stays real."""
    await finish_owned(asyncio.create_task(asyncio.to_thread(
        closure.commit, paths, disposition=disposition, candidate_ref=candidate_ref,
    )))
    async with native.acquisition_guard(paths):
        if not paths.payload.exists():
            return False
        await finish_owned(asyncio.create_task(asyncio.to_thread(_remove_tree, paths.payload)))
        return True


def _fixture_recipe(provider, tmp_path):
    expected_base = provider.authority.resolve_ref(provider.target_ref)
    vendor = tmp_path / "vendor"
    vendor.mkdir(exist_ok=True)
    if not (vendor / "claude").exists():
        (vendor / "claude").write_bytes(b"harmless fixture, never executed")
    launcher = LinuxLauncher(
        runtime_root=tmp_path / "runtime", expected_runtime=mark("runtime"),
        bubblewrap=tmp_path / "bwrap", policy=tmp_path / "policy",
        expected_policy_sha256="0" * 64,
        claude=ClaudeNativeVendor(vendor, "model", "high", mark("vendor")),
    )
    worker = replace(launcher, claude=None, limits=READ_WORKER_LIMITS)
    provider.launcher = replace(worker, limits=ProcessLimits())
    policy = EgressPolicy((EgressDestination("api.anthropic.com", 443, "1.1.1.1"),), 4)
    store_identity = NativeOperatorStoreIdentityV1(
        operator_binding_digest=mark("binding"), layout_law_digest=mark("layout"),
        mount_lock_law_digest=mark("mount-lock"),
        subscription_mode_adapter_revision=mark("mode"), store_conformance_revision=mark("store"),
    )
    profile = NativeOperatorExecutorProfileV3(
        name="claude-read-test", posture=Posture.READ, structured_output=False,
        accepted_efforts=("high",), grant_policy=NativeOperatorGrantPolicyV3(
            tool_sets=(native.READ_CATALOG,), model_ids=("model",), environment_names=(),
            workspace_required=True, network_modes=("allow",),
            network_access="native_vendor_session_only", tool_path="mediated_callbacks_only",
        ), isolation=NativeOperatorIsolationProfileV3(
            filesystem="read_only_snapshot", process_tree_owned=True,
            environment_allowlisted=True, network_enforced=True, native_workspace="none",
            worker_network="none", credential_state="narrow_vendor_store_rw",
            zones="native_and_worker_separate",
        ), authentication="vendor_managed_subscription",
        account_assurance="operator_bound_vendor_identity_unverified",
        subscription_overage="operator_authorized",
    )
    identity = NativeOperatorLaunchIdentityV3(
        **native.identity_fields(launcher, worker, workspace_provider=provider,
                                 workspace_capability_id="owned-workspace",
                                 workspace_revision="test", mode=ClaudeAuthMode.SUBSCRIPTION,
                                 expected_base=expected_base),
        profile=profile, store=store_identity,
        egress=NativeEgressIdentityV1(**identity_digests(policy),
                                     physical_conformance_revision=mark("egress")),
        authenticated_startup_conformance_revision=mark("startup"),
        subscription_mode_conformance_revision=mark("subscription"),
    )
    grants = EffectiveGrants(
        posture=Posture.READ, model_selection=ModelSelection(kind="explicit", model="model"),
        effort="high", allowed_tools=native.READ_CATALOG, env_allowlist=(),
        network="allow", timeout_s=30,
    )
    base = context(binding="executor")
    authorization = QualificationAuthorization(
        authorization_id="claude-read-one", stage="qualification-read",
        actor_id="static:test", idempotency_key="claude-read-one", scope=base.path.scope,
        binding="executor", source_graph_hash=mark("graph"), capability_id="claude",
        revision=identity.revision, operator_binding_digest=store_identity.operator_binding_digest,
        journal=str(tmp_path / "journal"), max_epoch=1,
        not_after=datetime.now(UTC) + timedelta(minutes=5), grants=grants,
        attempt_record=str(tmp_path / "attempt.json"),
    )
    return (expected_base, launcher, worker, policy, store_identity, profile, identity,
            grants, base, authorization)


@pytest.fixture
async def assembled(provider, monkeypatch, tmp_path, portable_git_guard):
    (expected_base, launcher, worker, policy, store_identity, profile, identity,
     grants, base, authorization) = _fixture_recipe(provider, tmp_path)
    state = SimpleNamespace(guards=0, locks=0, probes=[], workers=[], exchanges=[],
                            binding=True, denied={}, closed=False, block=None, store_world=None,
                            native_joined=False, peer=Peer(), probe_hook=None,
                            break_terminal_binding=False, source_launcher=None)

    @asynccontextmanager
    async def guard(paths):
        if state.source_launcher is not None:
            paths.guard.parent.mkdir(parents=True, exist_ok=True)
            paths.payload.parent.mkdir(parents=True, exist_ok=True)
            paths.guard.touch()
        state.guards += 1
        try:
            yield 77
        finally:
            state.guards -= 1

    class Store:
        root = tmp_path / "binding"
        sealed = store_identity

        def open_candidate(self):
            state.locks += 1
            return object()

        async def acquire_lock(self, candidate, check_control, check_closure):
            check_control()
            await check_closure()
            return SimpleNamespace(lock_fd=88)

        def check_held(self, held):
            return BindingCheck(mark("binding")) if state.binding else None

        def open_credential(self, held):
            return os.open(os.devnull, os.O_RDONLY)

        def close_held(self, held):
            state.locks -= 1

    class Relay:
        def __init__(self, policy, directory, deadline, check_control):
            self.closed = False
            self.denied = state.denied
            self.destinations = {}

        async def __aenter__(self):
            return None

        async def __aexit__(self, *args):
            self.closed = True
            state.closed = True

    async def probe(self, *, deadline=None):
        state.probes.append(self)
        if state.probe_hook is not None:
            state.probe_hook()
        await asyncio.sleep(0)

    def held_store_lock():
        if state.store_world is None:
            assert state.locks == 1
            return 88
        assert state.store_world.holder is not None
        return state.store_world.holder

    async def run(self, command, **kwargs):
        assert self is worker and state.guards == 2
        held_store_lock()
        assert kwargs["posture"] is Posture.READ and kwargs["input_kind"] == "task"
        assert kwargs["stdin"] == b""
        state.workers.append((command, kwargs))
        if state.block is not None:
            state.block.set()
            await asyncio.Event().wait()
        if state.source_launcher is not None:
            assert command == ("/usr/bin/python3", "-I", "-c", READ_PROGRAM, "review.txt")
            snapshot = kwargs["workspace"]
            assert {path.name for path in snapshot.iterdir()} == {"review.txt"}
            code, output = await asyncio.to_thread(_read_worker, snapshot, command[-1])
            return ProcessResult(code, output, b"", .01, payload_returncode=code)
        return ProcessResult(0, b"file text", b"", .01, payload_returncode=0)

    async def exchange(self, command, **kwargs):
        assert (self is launcher or self is state.source_launcher) and kwargs["workspace"] is None
        assert state.guards == 1
        lock_fd = held_store_lock()
        assert kwargs["guard_fds"] == (77, lock_fd)
        assert kwargs["native_store"].lock_fd == lock_fd
        state.exchanges.append(kwargs)
        kwargs["native_store"].before_spawn()
        try:
            await kwargs["conversation"](state.peer)
            return ProcessResult(0, b"", b"", .01, payload_returncode=0)
        finally:
            state.native_joined = True
            if state.break_terminal_binding:
                state.binding = False

    monkeypatch.setattr(native, "acquisition_guard", guard)
    monkeypatch.setattr(contained, "acquisition_guard", guard)
    portable_git_guard(lambda descriptor: descriptor == 77 and state.guards > 0)
    monkeypatch.setattr(native, "EgressRelay", Relay)
    monkeypatch.setattr(native, "dispose_acquisition", portable_dispose)
    monkeypatch.setattr(contained, "dispose_acquisition", portable_dispose)
    # This portable double binds no UNIX socket. The production path bound is
    # independently retained; platform temp paths can exceed Linux sun_path.
    monkeypatch.setattr(native, "MAX_SOCKET_PATH_BYTES", 4096)
    monkeypatch.setattr(LinuxLauncher, "probe", probe)
    monkeypatch.setattr(LinuxLauncher, "run", run)
    monkeypatch.setattr(LinuxLauncher, "exchange", exchange)
    kwargs = dict(launcher=launcher, worker_launcher=worker, profile=profile, identity=identity,
                  binding_store=Store(), closure=provider.closure, workspace_provider=provider,
                  workspace_capability_id="owned-workspace", workspace_revision="test",
                  acquisition_root=tmp_path / "native", egress=policy,
                  mode=ClaudeAuthMode.SUBSCRIPTION, expected_base=expected_base,
                  qualification=authorization)
    executor = native.ClaudeOperatorProvider(**kwargs)
    lease = base.run_lease.model_copy(update={"run_id": authorization.run_id})
    ctx = replace(base, run_lease=lease,
                  binding=base.binding.model_copy(update={"capability_id": "claude",
                                                         "revision": identity.revision,
                                                         "effective_grants": grants}),
                  check_control=lambda: None, source_graph_hash=authorization.source_graph_hash)
    wsctx = replace(ctx, binding=context().binding)
    workspace = await provider.acquire(wsctx)
    await workspace.materialize()
    return SimpleNamespace(executor=executor, context=ctx, grants=grants, workspace=workspace,
                           state=state, kwargs=kwargs)


async def acquire_ready(assembled):
    acquired = await assembled.executor.acquire(assembled.context)
    await acquired.materialize()
    return acquired


async def execute(assembled, acquired):
    return await acquired.resource.execute(TaskSpec(instruction="read the file"),
                                           workspace=assembled.workspace.resource,
                                           grants=assembled.grants)


def record(assembled):
    return json.loads(assembled.executor.qualification.attempt_record and
                      native.Path(assembled.executor.qualification.attempt_record).read_text())


async def test_accepting_leased_path_is_inert_then_runs_one_native_and_one_owned_read(assembled):
    a = assembled
    assert a.executor.unavailable_reasons
    assert a.executor.authorizes_admission(source_graph_hash=a.context.source_graph_hash,
                                           capability_id="claude")
    acquired = await a.executor.acquire(a.context)
    assert not a.state.exchanges and not a.state.probes and a.state.locks == 0
    assert record(a)["phase"] == "acquired"
    await acquired.materialize()
    assert len(a.state.probes) == 2 and a.state.guards == a.state.locks == 1
    result = await execute(a, acquired)
    assert isinstance(result, ExecutorSuccess) and result.raw_reply == "task output"
    assert result.served_model is None
    assert len(a.state.workers) == len(a.state.exchanges) == 1
    assert a.state.native_joined and a.state.closed
    saved = record(a)
    assert saved["dispatch"] == "completed"
    assert saved["facts"]["callback_started"] == saved["facts"]["callback_completed"] == 1
    assert saved["facts"]["initial_binding_checked"] is True
    assert saved["facts"]["terminal_binding_checked"] is True
    acquired.resource.paths.payload.mkdir(parents=True)
    (acquired.resource.paths.payload / "transient").write_text("fixture scratch")
    await a.executor.close(acquired, "release")
    assert a.state.guards == a.state.locks == 0
    assert a.executor.closure.is_closed(acquired.resource.paths)
    assert not acquired.resource.paths.payload.exists()
    with pytest.raises(ContractViolation):
        await a.executor.acquire(a.context)


async def test_default_unavailability_has_no_admission_or_acquisition_exception(assembled):
    a = assembled
    executor = native.ClaudeOperatorProvider(**{**a.kwargs, "qualification": None})
    assert executor.unavailable_reasons
    assert not executor.authorizes_admission(source_graph_hash=a.context.source_graph_hash,
                                             capability_id="claude")
    with pytest.raises(ContractViolation):
        await executor.acquire(a.context)
    assert not a.state.probes and not a.state.exchanges and a.state.locks == 0


@pytest.mark.parametrize("change", ["run", "epoch", "graph", "capability", "grants", "revision"])
async def test_authorization_refuses_other_invocations_before_reservation(assembled, change):
    a = assembled
    ctx = a.context
    if change == "run":
        ctx = replace(ctx, run_lease=ctx.run_lease.model_copy(update={"run_id": "other"}))
    elif change == "epoch":
        ctx = replace(ctx, run_lease=ctx.run_lease.model_copy(update={"epoch": 2}))
    elif change == "graph":
        ctx = replace(ctx, source_graph_hash=mark("other"))
    else:
        field = {"capability": "capability_id", "grants": "effective_grants",
                 "revision": "revision"}[change]
        value = a.grants.model_copy(update={"timeout_s": 1}) if change == "grants" else "other"
        ctx = replace(ctx, binding=ctx.binding.model_copy(update={field: value}))
    with pytest.raises(ContractViolation):
        await a.executor.acquire(ctx)
    assert not native.Path(a.executor.qualification.attempt_record).exists()


@pytest.mark.parametrize("defect", ["binding", "closure", "control"])
async def test_materialization_resume_rechecks_before_readiness(assembled, defect):
    a = assembled
    acquired = await a.executor.acquire(a.context)

    def hook():
        if defect == "binding":
            a.state.binding = False
        elif defect == "closure":
            a.executor.closure.commit(acquired.resource.paths)
        else:
            acquired.resource.closed = True

    a.state.probe_hook = hook
    with pytest.raises((ContractViolation, BaseExceptionGroup)):
        await acquired.materialize()
    assert acquired.resource.ready is False
    assert not a.state.exchanges and record(a)["dispatch"] == "not dispatched"
    a.state.binding = True
    await a.executor.close(acquired, "discard")
    assert a.state.guards == a.state.locks == 0


@pytest.mark.parametrize("defect", ["no-callback", "relay-denial", "terminal-error",
                                   "user-write", "post-mode"])
async def test_native_success_cannot_replace_callback_relay_or_protocol_proof(assembled, defect):
    a = assembled
    if defect == "no-callback":
        a.state.peer.callback = False
    elif defect == "relay-denial":
        a.state.denied["denied:fixture"] = 1
    else:
        a.state.peer.defect = defect
    acquired = await acquire_ready(a)
    result = await execute(a, acquired)
    assert isinstance(result, ExecutorFailure)
    assert a.state.native_joined and a.state.closed
    assert record(a)["dispatch"] == "possibly dispatched"
    await a.executor.close(acquired, "discard")
    assert a.state.guards == a.state.locks == 0


async def test_completed_lifecycle_and_result_cannot_replace_provider_callback_proof(assembled):
    class CompletedPeer(Peer):
        def terminal(self):
            self.emit(lifecycle(self))
            super().terminal()

    a = assembled
    a.state.peer = CompletedPeer(callback=False)
    acquired = await acquire_ready(a)
    result = await execute(a, acquired)
    assert isinstance(result, ExecutorFailure)
    assert a.state.native_joined and a.state.closed
    assert a.state.peer.callback_replies == 0 and a.state.workers == []
    assert record(a)["dispatch"] == "possibly dispatched"
    await a.executor.close(acquired, "discard")
    assert a.state.guards == a.state.locks == 0


async def test_terminal_refusal_retains_emitted_telemetry_without_native_text(assembled):
    a = assembled

    class RatePeer(Peer):
        def terminal(self):
            self.emit({"type": "rate_limit_event", "uuid": NATIVE_UUID, "session_id": SESSION,
                       "rate_limit_info": {"status": "allowed", "isUsingOverage": False}})
            super().terminal()

    a.state.peer = RatePeer(callback=False)
    acquired = await acquire_ready(a)
    result = await execute(a, acquired)
    assert isinstance(result, ExecutorFailure)
    assert result.usage == Usage(input_tokens=1, output_tokens=1)
    assert result.rate_limit == RateLimitInfo(is_using_overage=False, detail={"status": "allowed"})
    assert result.elapsed_s > 0 and result.requested_model == "model"
    assert result.served_model is None and result.raw_reply is None and result.output is None
    await a.executor.close(acquired, "discard")


@pytest.mark.parametrize("detail", [
    "PRIVATE-ACCOUNT-CANARY", "Claude READ refused [known_refusal=PRIVATE-CANARY]",
    "Claude READ refused [initialize observed: verdict=mode-mismatch; "
    "reason=PRIVATE-CANARY; token_source=none; api_key_source=unknown]",
    "Claude READ refused [initialize observed: verdict=response-invalid; "
    "reason=credential-source-present; token_source=none; api_key_source=unknown]",
])
async def test_provider_does_not_forward_unknown_driver_detail(assembled, monkeypatch, detail):
    async def failed(*args, **kwargs):
        return ExecutorFailure(error=ExecutorError(kind="exit", detail=detail))

    monkeypatch.setattr(native.claude_read, "run_read_transaction", failed)
    acquired = await acquire_ready(assembled)
    outcome = await execute(assembled, acquired)
    assert isinstance(outcome, ExecutorFailure)
    assert outcome.error.detail == "Claude READ refused"
    assert "PRIVATE" not in outcome.model_dump_json()
    await assembled.executor.close(acquired, "discard")
    assert assembled.state.guards == assembled.state.locks == 0


@pytest.mark.parametrize("change", ["control", "expiry"])
async def test_intent_is_durable_before_user_write_and_expiry_rechecked_after_durability(
    assembled, monkeypatch, change,
):
    a = assembled
    acquired = await acquire_ready(a)
    original = acquired.resource.attempt.intend
    current = [a.executor.qualification.not_after - timedelta(seconds=1)]
    if change == "expiry":
        monkeypatch.setattr(native, "datetime", SimpleNamespace(now=lambda tz: current[0]))

    def intend():
        assert not a.state.peer.users
        result = original()
        assert record(a)["phase"] == "intent"
        if change == "control":
            acquired.resource.closed = True  # ownership changes while fsync blocks
        else:
            current[0] = a.executor.qualification.not_after
        return result

    monkeypatch.setattr(acquired.resource.attempt, "intend", intend)
    with pytest.raises(ContractViolation):
        await execute(a, acquired)
    assert not a.state.peer.users and not a.state.workers
    assert record(a)["dispatch"] == "not dispatched"
    await a.executor.close(acquired, "discard")


async def test_cancellation_joins_worker_native_and_relay_before_releasing_guards(assembled):
    a = assembled
    acquired = await acquire_ready(a)
    a.state.block = asyncio.Event()
    task = asyncio.create_task(execute(a, acquired))
    await a.state.block.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert a.state.native_joined and a.state.closed and a.state.guards == 1
    assert record(a)["dispatch"] == "possibly dispatched"
    await a.executor.close(acquired, "discard")
    assert a.state.guards == a.state.locks == 0


async def test_inert_close_settles_attempt_without_physical_work(assembled):
    a = assembled
    acquired = await a.executor.acquire(a.context)
    await a.executor.close(acquired, "discard")
    assert not a.state.probes and not a.state.exchanges and a.state.locks == 0
    assert record(a)["dispatch"] == "not dispatched"


async def test_recovery_validates_all_rows_before_fencing_then_never_dispatches(
    assembled, monkeypatch,
):
    a = assembled
    acquired = await a.executor.acquire(a.context)
    stale = stale_row(acquired, a.context)
    recovered = replace(a.context, run_lease=a.context.run_lease.model_copy(update={"epoch": 2}))
    calls = []

    async def dispose(closure, paths, *, disposition):
        calls.append(paths)

    monkeypatch.setattr(native, "dispose_acquisition", dispose)
    bad = replace(stale, lease=stale.lease.model_copy(update={"resource_ref": "{}"}))
    with pytest.raises(ContractViolation):
        await a.executor.reconcile(recovered, (stale, bad))
    assert calls == []
    result = await a.executor.reconcile(recovered, (stale,))
    assert result.reaped == (acquired.resource_ref,) and len(calls) == 1
    assert not a.state.exchanges


async def test_workspace_must_own_same_invocation_and_exact_admitted_binding(assembled):
    a = assembled
    acquired = await acquire_ready(a)
    original = a.workspace.resource.context
    object.__setattr__(a.workspace.resource, "context", replace(
        original, binding=original.binding.model_copy(update={"revision": "other"}),
    ))
    with pytest.raises(ContractViolation):
        await execute(a, acquired)
    assert not a.state.exchanges and not a.state.workers
    await a.executor.close(acquired, "discard")


async def test_terminal_binding_failure_preserves_primary_cancellation(assembled):
    a = assembled
    acquired = await acquire_ready(a)
    a.state.block = asyncio.Event()
    a.state.break_terminal_binding = True
    task = asyncio.create_task(execute(a, acquired))
    await a.state.block.wait()
    task.cancel()
    with pytest.raises(BaseExceptionGroup) as caught:
        await task
    cancellation, remainder = caught.value.split(asyncio.CancelledError)
    assert cancellation is not None and remainder is not None
    assert a.state.native_joined and a.state.closed
    assert record(a)["dispatch"] == "possibly dispatched"
    a.state.binding = True
    await a.executor.close(acquired, "discard")
    assert a.state.guards == a.state.locks == 0


async def test_completed_outcome_must_be_durable_before_success_is_published(
    assembled, monkeypatch,
):
    a = assembled
    acquired = await acquire_ready(a)

    def complete(dispatch, facts):
        assert dispatch == "completed" and facts["terminal_binding_checked"]
        raise OSError("private directory fsync failure")

    monkeypatch.setattr(acquired.resource.attempt, "complete", complete)
    with pytest.raises(ContractViolation, match="retain its outcome"):
        await execute(a, acquired)
    assert record(a)["phase"] == "intent"
    assert a.state.native_joined and a.state.closed
    await a.executor.close(acquired, "discard")


async def test_expected_fixture_commit_is_bound_and_ref_move_refuses_before_attempt(assembled):
    a = assembled
    push_to_main(a.executor.workspace_provider.authority._repo, {"moved": "fixture"}, "move")
    with pytest.raises(ContractViolation, match="target moved"):
        await a.executor.acquire(a.context)
    assert not native.Path(a.executor.qualification.attempt_record).exists()
    assert not a.state.exchanges


async def test_close_during_callback_joins_owned_work_before_releasing_custody(assembled):
    a = assembled
    acquired = await acquire_ready(a)
    a.state.block = asyncio.Event()
    task = asyncio.create_task(execute(a, acquired))
    await a.state.block.wait()
    await a.executor.close(acquired, "discard")
    with pytest.raises(asyncio.CancelledError):
        await task
    assert a.state.native_joined and a.state.closed
    assert a.state.guards == a.state.locks == 0
    assert record(a)["dispatch"] == "possibly dispatched"
    await a.executor.close(acquired, "discard")


async def test_post_exchange_resume_rechecks_closure_before_outcome_and_attempt_success(
    assembled, monkeypatch,
):
    a = assembled
    acquired = await acquire_ready(a)
    original = acquired.resource._run

    async def close_after_exchange(task, worker):
        result = await original(task, worker)
        assert isinstance(result, ExecutorSuccess)
        a.executor.closure.commit(acquired.resource.paths)
        return result

    monkeypatch.setattr(acquired.resource, "_run", close_after_exchange)
    with pytest.raises(ContractViolation):
        await execute(a, acquired)
    assert record(a)["dispatch"] == "possibly dispatched"
    await a.executor.close(acquired, "discard")


def test_protocol_revision_covers_the_closed_observation_law():
    import inspect

    from constructicon.core import claude_read_observation
    from constructicon.core.identity import digest
    from constructicon.substrate.executors import (
        claude_initialize,
        claude_native_events,
        claude_protocol,
        claude_provider,
        claude_read,
        claude_startup,
    )

    expected = digest("claude-read-protocol", 3, {
        module.__name__: inspect.getsource(module)
        for module in (claude_protocol, claude_startup, claude_read,
                       claude_initialize, claude_native_events, claude_read_observation)
    })
    assert claude_provider._protocol_revision() == expected
    assert expected == claude_provider.PROTOCOL_REVISION


def test_adapter_revision_covers_the_extracted_permit_law(monkeypatch):
    from constructicon.core import permit
    from constructicon.substrate.executors import claude_provider

    original = claude_provider._adapter_revision()
    source = claude_provider.inspect.getsource

    def changed(module):
        raw = source(module)
        return raw + "\n# changed permit law\n" if module is permit else raw

    monkeypatch.setattr(claude_provider.inspect, "getsource", changed)
    assert claude_provider._adapter_revision() != original
    # The adapter's published value is the source observed when it was loaded.
    assert original == claude_provider.ADAPTER_REVISION


def test_write_callback_progress_retains_only_completed_response(tmp_path):
    from constructicon.substrate.executors.attempt_record import AttemptRecord

    attempt = AttemptRecord.reserve(tmp_path / "attempt", {"authorization_id": "test"})
    attempt.enable_callbacks()
    assert attempt.intend() is None
    handle = object.__new__(native.ClaudeOperatorHandle)
    handle.attempt = attempt
    handle._callback_started = handle._callback_completed = 0
    handle._progress("started")
    assert attempt.callbacks.admitted_started == 1
    assert attempt.callbacks.worker_results == (None,)
    handle._worker_result("success")
    handle._progress("worker_success")
    assert attempt.callbacks.admitted_completed == 0
    handle._progress("response_completed")
    assert attempt.callbacks.admitted_completed == 1
    assert attempt.callbacks.worker_results == ("success",)


def test_write_callback_refuses_unobserved_worker_success(tmp_path):
    from constructicon.substrate.executors.attempt_record import AttemptRecord

    attempt = AttemptRecord.reserve(tmp_path / "attempt", {"authorization_id": "test"})
    attempt.enable_callbacks()
    assert attempt.intend() is None
    handle = object.__new__(native.ClaudeOperatorHandle)
    handle.attempt = attempt
    handle._callback_started = handle._callback_completed = 0
    handle._progress("started")
    with pytest.raises(ContractViolation):
        handle._progress("worker_success")
    assert attempt.callbacks.admitted_completed == 0


def test_write_multiple_callbacks_record_order_and_reject_unobserved_completion(tmp_path):
    from constructicon.substrate.executors.attempt_record import AttemptRecord

    attempt = AttemptRecord.reserve(tmp_path / "attempt", {"authorization_id": "test"})
    attempt.enable_callbacks()
    assert attempt.intend() is None
    handle = object.__new__(native.ClaudeOperatorHandle)
    handle.attempt = attempt
    handle._callback_started = handle._callback_completed = 0
    handle._progress("started")
    handle._worker_result("success")
    handle._progress("worker_success")
    handle._progress("response_completed")
    handle._progress("started")
    assert attempt.callbacks.worker_results == ("success", None)
    with pytest.raises(ContractViolation):
        handle._progress("worker_success")
    assert attempt.callbacks.admitted_completed == 1


async def test_write_provider_accepts_exact_workspace_recipe_and_refuses_read_recipe(assembled):
    from constructicon.substrate.executors.claude_native import ClaudeNativeRecipe
    from constructicon.substrate.git.capture import ContainedWriteWorkspaceProvider

    a = assembled
    original = a.kwargs["workspace_provider"]
    workspace = ContainedWriteWorkspaceProvider(
        original.authority, root=original.root, target_ref=original.target_ref,
        provider_id=original.provider_id, posture=Posture.WRITE, launcher=original.launcher,
    )
    launch = replace(a.kwargs["launcher"], claude_recipe=ClaudeNativeRecipe.STREAM_JSON_WRITE)
    worker = replace(a.kwargs["worker_launcher"], limits=native.WRITE_WORKER_LIMITS)
    read = a.kwargs["profile"]
    profile = read.model_copy(update={
        "posture": Posture.WRITE,
        "grant_policy": read.grant_policy.model_copy(update={"tool_sets": (native.WRITE_CATALOG,)}),
        "isolation": read.isolation.model_copy(update={"filesystem": "workspace_only"}),
    })
    identity = a.kwargs["identity"].model_copy(update={
        **native.identity_fields(
            launch, worker, workspace_provider=workspace,
            workspace_capability_id="owned-workspace", workspace_revision="test",
            mode=ClaudeAuthMode.SUBSCRIPTION, expected_base=a.kwargs["expected_base"],
        ),
        "profile": profile,
    })
    arguments = {**a.kwargs, "launcher": launch, "worker_launcher": worker,
                 "profile": profile, "identity": identity, "workspace_provider": workspace,
                 "qualification": None}
    assert native.ClaudeOperatorProvider(**arguments).unavailable_reasons
    with pytest.raises(ContractViolation):
        native.ClaudeOperatorProvider(**{**arguments, "launcher": a.kwargs["launcher"]})
    grants = a.grants.model_copy(update={
        "posture": Posture.WRITE, "allowed_tools": native.WRITE_CATALOG, "timeout_s": 300,
    })
    raw = a.kwargs["qualification"].model_dump(mode="python")
    raw.update({
        "stage": "qualification-write", "revision": identity.revision, "grants": grants,
        "write": {
            "workspace": {"capability_id": "owned-workspace", "revision": "test"},
            "gate": {"capability_id": "gate", "revision": mark("gate")},
            "fixture": {"identity": mark("fixture"), "base_commit": a.kwargs["expected_base"],
                        "target_ref": workspace.target_ref},
            "report_definition": mark("report"),
        },
    })
    # Capability revisions are digests; use a real digest in both the pin and provider.
    workspace_revision = str(mark("workspace"))
    raw["write"]["workspace"]["revision"] = workspace_revision
    arguments["workspace_revision"] = workspace_revision
    fields = native.identity_fields(
        launch, worker, workspace_provider=workspace,
        workspace_capability_id="owned-workspace", workspace_revision=workspace_revision,
        mode=ClaudeAuthMode.SUBSCRIPTION, expected_base=a.kwargs["expected_base"],
    )
    identity = identity.model_copy(update=fields)
    arguments["identity"] = identity
    raw["revision"] = identity.revision
    arguments["qualification"] = QualificationAuthorization.model_validate(raw)
    assert native.ClaudeOperatorProvider(**arguments).qualification.stage == "qualification-write"
    raw["write"]["fixture"]["target_ref"] = "refs/heads/other"
    arguments["qualification"] = QualificationAuthorization.model_validate(raw)
    with pytest.raises(ContractViolation):
        native.ClaudeOperatorProvider(**arguments)


async def test_write_provider_run_retains_actual_worker_and_eight_completed_responses(
    assembled, write_custody, monkeypatch, tmp_path,  # noqa: F811
):
    from constructicon.substrate.executors.attempt_record import AttemptRecord
    from constructicon.substrate.executors.claude_native import ClaudeNativeRecipe
    from constructicon.substrate.executors.claude_write_worker import ClaudeWriteWorker
    from tests.substrate.test_claude_write_protocol import WritePeer

    a = assembled
    launcher = replace(a.kwargs["launcher"], claude_recipe=ClaudeNativeRecipe.STREAM_JSON_WRITE)
    provider = SimpleNamespace(
        write=True, recipe=ClaudeNativeRecipe.STREAM_JSON_WRITE, launcher=launcher,
        egress=a.kwargs["egress"], mode=ClaudeAuthMode.SUBSCRIPTION,
        _check_workspace_base=lambda: None,
    )
    attempt = AttemptRecord.reserve(tmp_path / "write-attempt", {"authorization_id": "write"})
    attempt.enable_callbacks()
    handle = native.ClaudeOperatorHandle(provider, a.context, a.workspace.resource.paths, attempt)
    handle._deadline = asyncio.get_running_loop().time() + 60
    handle._held = SimpleNamespace(lock_fd=88)
    handle._guard_fd, handle._credential_fd = 77, 99
    handle._check = lambda: None
    handle._binding = lambda: BindingCheck(mark("binding"))
    peer = WritePeer(count=8)
    commands = []

    async def exchange(self, command, **kwargs):
        commands.append(command)
        assert kwargs["workspace"] is None and kwargs["posture"] is Posture.READ
        await kwargs["conversation"](peer)
        return ProcessResult(0, b"", b"", .01, payload_returncode=0)

    async def run(self, command, **kwargs):
        assert kwargs["stdin"] == b"print('ready')"
        assert kwargs["posture"] is Posture.WRITE
        return ProcessResult(0, b"file text", b"", .01, payload_returncode=0)

    workspace, ctx, acquired, worker_launcher, _ = write_custody
    worker = ClaudeWriteWorker(provider=workspace, context=ctx, workspace=acquired.resource,
                               launcher=worker_launcher, observe_result=handle._worker_result)
    monkeypatch.setattr(LinuxLauncher, "run", run)
    monkeypatch.setattr(LinuxLauncher, "exchange", exchange)
    result = await handle._run(TaskSpec(instruction="write the fixed file"), worker)
    assert isinstance(result, ExecutorSuccess)
    handle._settle(result)
    saved = json.loads((tmp_path / "write-attempt").read_text())
    assert saved["phase"] == "outcome" and saved["dispatch"] == "completed"
    assert saved["callbacks"]["admitted_started"] == 8
    assert saved["callbacks"]["admitted_completed"] == 8
    assert saved["callbacks"]["worker_results"] == ["success"] * 8
    assert commands == [ClaudeNativeRecipe.STREAM_JSON_WRITE.command(launcher.claude)]


@pytest.mark.parametrize("fault", ["worker-nonzero", "relay-denial", "none"])
async def test_assembled_provider_preserves_worker_refusal_through_callback_normalization(
    assembled, monkeypatch, fault,
):
    from constructicon.core.refusal import RefusalCode

    a = assembled
    # Real Git custody checks can exceed the fixture's usual 30s on Windows.
    # Assemble the same closed recipe under an explicit larger test grant.
    a.grants = a.grants.model_copy(update={"timeout_s": 120})
    a.executor = native.ClaudeOperatorProvider(**{
        **a.kwargs,
        "qualification": a.kwargs["qualification"].model_copy(update={"grants": a.grants}),
    })
    a.context = replace(a.context, binding=a.context.binding.model_copy(
        update={"effective_grants": a.grants}))
    original = LinuxLauncher.run
    async def run(self, command, **kwargs):
        result = await original(self, command, **kwargs)
        if fault == "worker-nonzero":
            return replace(result, returncode=1, payload_returncode=1)
        return result
    monkeypatch.setattr(LinuxLauncher, "run", run)
    if fault == "relay-denial":
        a.state.denied["denied:fixture"] = 1
    acquired = await acquire_ready(a)
    try:
        outcome = await execute(a, acquired)
        saved = record(a)
    finally:
        await a.executor.close(acquired, "discard")
    assert len(a.state.workers) == len(a.state.exchanges) == 1
    assert a.state.native_joined and a.state.closed
    assert a.state.guards == a.state.locks == 0
    if fault == "none":
        assert isinstance(outcome, ExecutorSuccess)
        assert outcome.raw_reply == "task output"
        assert saved["facts"]["callback_completed"] == 1
    else:
        assert isinstance(outcome, ExecutorFailure)
        expected = ((RefusalCode.CALLBACK_WORKER_NONZERO,) if fault == "worker-nonzero" else ())
        assert outcome.error.refusal == expected
        assert saved["facts"]["callback_started"] == 1
        assert saved["facts"]["callback_completed"] == (0 if fault == "worker-nonzero" else 1)
        assert outcome.raw_reply is None and outcome.output is None


async def test_source_review_recovery_requires_original_registered_window(
    assembled, tmp_path, monkeypatch,
):
    a = assembled
    old = a.context
    ws_old = replace(old, binding=context().binding)
    new = replace(old, run_lease=old.run_lease.model_copy(update={"epoch": 2}))
    ws_new = replace(new, binding=ws_old.binding)

    document = b"review document/2\nbefore-bytes 1\nafter-bytes 1\n1\n--- AFTER ---\n2"
    commit = GitSha(expected_review_objects(document)[1])

    def prepare_window():
        return _prepare(document, tmp_path, size=len(document),
                        sha256=hashlib.sha256(document).hexdigest(), commit=commit)

    def restart(custody, *, moved_vendor=False):
        return assemble_source_review(a, custody, commit, moved_vendor=moved_vendor)

    first = prepare_window()
    second = prepare_window()
    executor, workspace = restart(first)
    sibling_executor, sibling_workspace = restart(second, moved_vendor=True)
    recipe = {
        "workspace_provider": workspace, "workspace_capability_id": "owned-workspace",
        "workspace_revision": "test", "mode": executor.mode, "expected_base": commit,
    }
    for name, change in (
        ("expected_base", GitSha("f" * 40)), ("workspace_revision", "another-revision"),
    ):
        changed = native.identity_fields(
            executor.launcher, executor.worker_launcher, **(recipe | {name: change}),
        )
        assert executor.identity.model_copy(update=changed).revision != executor.identity.revision
    assert executor.identity.revision == sibling_executor.identity.revision
    assert executor.identity.revision != a.executor.identity.revision
    assert not executor.authorizes_admission(
        source_graph_hash=old.source_graph_hash, capability_id="claude",
    )
    old = replace(old, binding=old.binding.model_copy(update={
        "revision": executor.identity.revision,
    }))
    new = replace(new, binding=old.binding)
    with pytest.raises(ContractViolation, match="separate authorization"):
        await executor.acquire(old)
    assert not (first.directory / "attempt.json").exists()
    with placed_for_reservation(executor):
        execution = await executor.acquire(old)
    view = await workspace.acquire(ws_old)
    assert view.resource.git_ref().repository == str(first.authority)
    assert json.loads(execution.resource_ref)["window"] == first.window_id
    assert json.loads(view.resource_ref)["window"] == first.window_id
    with pytest.raises(ContractViolation, match="separate authorization"):
        await execution.materialize()
    with monkeypatch.context() as altered:
        altered.setattr(workspace, "_source_review_custody", None)
        assert not executor.authorizes_admission(
            source_graph_hash=old.source_graph_hash, capability_id="claude",
        )
        with pytest.raises(ContractViolation, match="custody changed"):
            await execution.materialize()
        assert not execution.resource.entered
    assert not a.state.exchanges and not a.state.probes and not a.state.locks

    workspace_row = stale_row(view, ws_old)
    executor_row = stale_row(execution, old)
    for recovery_provider, ctx, row, paths in (
        (sibling_executor, new, executor_row, execution.resource.paths),
        (sibling_workspace, ws_new, workspace_row, view.resource.paths),
    ):
        with pytest.raises(ContractViolation, match="recovery"):
            await recovery_provider.reconcile(ctx, (row,))
        assert not recovery_provider.closure.is_closed(paths)

    with placed_for_reservation(sibling_executor):
        later_execution = await sibling_executor.acquire(old)
    later_view = await sibling_workspace.acquire(ws_old)
    recovered_exec, recovered_ws = restart(first)
    for recovery_provider, ctx, original_row, sibling_row, paths in (
        (recovered_exec, new, executor_row, stale_row(later_execution, old),
         execution.resource.paths),
        (recovered_ws, ws_new, workspace_row, stale_row(later_view, ws_old),
         view.resource.paths),
    ):
        with pytest.raises(ContractViolation, match="recovery"):
            await recovery_provider.reconcile(ctx, (original_row, sibling_row))
        assert not recovery_provider.closure.is_closed(paths)

    registration = first.directory / "registration"
    saved = registration.rename(registration.with_name("registration.held"))
    for recovery_provider, ctx, row, paths in (
        (recovered_exec, new, executor_row, execution.resource.paths),
        (recovered_ws, ws_new, workspace_row, view.resource.paths),
    ):
        with pytest.raises(ContractViolation, match=r"custody|registration"):
            await recovery_provider.reconcile(ctx, (row,))
        assert not recovery_provider.closure.is_closed(paths)
    saved.rename(registration)
    for recovery_provider, ctx, row, paths in (
        (recovered_exec, new, executor_row, execution.resource.paths),
        (recovered_ws, ws_new, workspace_row, view.resource.paths),
    ):
        assert (await recovery_provider.reconcile(ctx, (row,))).reaped == (row.lease.resource_ref,)
        assert recovery_provider.closure.is_closed(paths)

    for recovery_provider, ctx, old_ctx, acquisition, previous in (
        (sibling_executor, new, old, later_execution, execution),
        (sibling_workspace, ws_new, ws_old, later_view, view),
    ):
        assert acquisition.acquisition_id == previous.acquisition_id
        assert acquisition.resource_ref != previous.resource_ref
        assert not recovery_provider.closure.is_closed(acquisition.resource.paths)
        row = stale_row(acquisition, old_ctx)
        assert (await recovery_provider.reconcile(ctx, (row,))).reaped == (row.lease.resource_ref,)
        assert recovery_provider.closure.is_closed(acquisition.resource.paths)


@pytest.mark.parametrize("fault", [None, "callback", "workspace", "executor"])
async def test_source_review_rehearsal_closes_both_leases_before_collection(
    assembled, tmp_path, fault, monkeypatch,
):
    subject = _subject(tmp_path, AFTER)
    parent = tmp_path / "windows"
    parent.mkdir(mode=0o700)
    instruction = instruction_for(subject)
    approval = OfflineApproval.issue(
        parent, subject, instruction, expires_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    acquired = []
    private = []
    metering = []
    reply = "The change replaces the addition of 2 with 7."

    def assert_closed():
        assert len(acquired) == 2
        assert len({item.resource.paths.closure_ref for item in acquired}) == 2
        for item in acquired:
            resource = item.resource
            assert resource.provider.closure.is_closed(resource.paths)
            assert not resource.paths.payload.exists()

    @asynccontextmanager
    async def open_window(custody, commit):
        executor, workspace = assemble_source_review(assembled, custody, GitSha(commit))
        old = assembled.context
        old = replace(old, binding=old.binding.model_copy(update={
            "revision": executor.identity.revision,
        }))
        ws_context = replace(old, binding=context().binding)
        for name, owner in (("executor", executor), ("workspace", workspace)):
            async def track(ctx, acquire=owner.acquire):
                with placed_for_reservation(executor):
                    item = await acquire(ctx)
                acquired.append(item)
                return item

            monkeypatch.setattr(owner, "acquire", track)
            if fault == name:
                async def fail(*args):
                    raise RuntimeError("injected cleanup failure")

                monkeypatch.setattr(owner, "close", fail)
        async with leased_window(custody, commit, executor, old, ws_context) as path:
            assert not acquired[0].resource.entered
            assert all(json.loads(item.resource_ref)["window"] == custody.window_id
                       for item in acquired)
            yield path

    def read(snapshot):
        assert {path.name for path in snapshot.iterdir()} == {"review.txt"}
        code, output = _read_worker(snapshot, "review.txt")
        assert code == 0
        return output

    def review(prompt, document):
        assert prompt == instruction
        assert document == _document(BEFORE, AFTER)
        if fault == "callback":
            raise RuntimeError("simulated review callback failed")
        return reply, Usage(input_tokens=11, output_tokens=4)

    def collect(text):
        assert_closed()
        private.append(text)

    async def run():
        return await rehearse_with_lifecycle(
            subject, parent, approval=approval, open_window=open_window,
            read=read, review=review, collect=collect, meter=metering.append,
        )

    if fault in ("workspace", "executor"):
        with pytest.raises(RuntimeError, match="injected cleanup failure"):
            await run()
        assert not private
        assert len(metering) == 1
        for name, item in zip(("executor", "workspace"), acquired, strict=True):
            assert item.resource.provider.closure.is_closed(item.resource.paths) == (name != fault)
        return
    if fault == "callback":
        with pytest.raises(RuntimeError, match="simulated review callback failed"):
            await run()
        assert private == []
    else:
        receipt = await run()
        assert receipt.window_id == json.loads(acquired[0].resource_ref)["window"]
        assert reply not in json.dumps(asdict(receipt))
        assert private == [reply]
    assert_closed()
    assert len(metering) == 1
    report, = metering
    directory = parent / report.window_id
    assert json.loads((directory / "intent.json").read_bytes()) == {
        "approval": approval.approval_id, "simulated": True,
    }
    assert json.loads((directory / "usage.json").read_bytes()) == asdict(report)
    with pytest.raises(ValueError, match="already_spent"):
        await run()
    assert len(metering) == 1 and len(acquired) == 2
    assert report.simulated and report.cost_usd is None
    assert report.result == ("failure" if fault == "callback" else "success")
    expected_usage = (None, None) if fault == "callback" else (11, 4)
    assert (report.input_tokens, report.output_tokens) == expected_usage
    assert not assembled.state.probes and not assembled.state.exchanges
    assert not assembled.state.workers and not assembled.state.locks


def _allow_scripted_source_peer(assembled, monkeypatch):
    original_disabled = native.ClaudeOperatorProvider._source_dispatch_disabled

    def disabled(provider):
        if (provider.launcher is assembled.state.source_launcher
                and provider.launcher.claude.expected_tree == SCRIPTED_SOURCE_TREE):
            return False
        return original_disabled(provider)

    monkeypatch.setattr(native.ClaudeOperatorProvider, "_source_dispatch_disabled", disabled)

    def assemble(custody, commit):
        executor, _ = assemble_source_review(assembled, custody, commit, scripted=True)
        assert assembled.state.source_launcher is None
        assert original_disabled(executor)
        assembled.state.source_launcher = executor.launcher
        return executor

    return assemble


@pytest.fixture
def scripted_source_transfer(request):
    if not getattr(request.config.option, "source_review_wheel", None):
        yield None
        return

    from scripts.ops.claude_read_session import stage_source_document

    from tests.substrate.source_review_staging import ScriptedSsh

    with TemporaryDirectory(prefix="source-review-home-", dir=Path.home()) as temporary:
        home = Path(temporary)
        captures = home / "captures"
        captures.mkdir(mode=0o700)
        transport = ScriptedSsh(home)

        def stage(document, request, alias="source-review-fixture"):
            name = stage_source_document(
                document, request, captures, "fixture", transport.boot,
                "review@192.0.2.1", alias, run=transport,
            )
            assert len(transport.calls) == 3
            return home / name

        yield stage


def _reserved_store(assembled, tmp_path, monkeypatch, *, root=None):
    from constructicon.api.source_review_store import DedicatedSourceStore
    from tests.operator_store_world import StoreWorld

    world = StoreWorld(tmp_path / "operator-store")
    if root is not None:
        world.root = root  # Reopen the supervisor's fixture locator in a fresh interpreter.
    world.exclusive = True
    world.install(monkeypatch)
    binding = world.binding()
    store = DedicatedSourceStore(binding, 1)
    assembled.state.store_world = world
    identity = assembled.executor.identity.model_copy(update={"store": world.sealed})
    qualification = assembled.executor.qualification.model_copy(update={
        "revision": identity.revision,
        "operator_binding_digest": identity.store.operator_binding_digest,
    })
    assembled.kwargs.update(
        identity=identity, binding_store=binding, qualification=qualification,
    )
    assembled.executor = native.ClaudeOperatorProvider(**assembled.kwargs)
    return world, store


def _simulate_meter(monkeypatch):
    # Scripted usage must stay outside the durable metering ledger.
    monkeypatch.setattr(SqliteJournal, "executor_meter", lambda *args, **kwargs: SimpleNamespace(
        intend=lambda: None, check_dispatch=lambda: None, settle=lambda outcome: None,
    ))


def _wheel_observations(install, monkeypatch):
    """Use the installed inventory and real boot, substituting the system-owned mount."""
    from constructicon.api import source_review_observation as observation
    from constructicon.substrate.executors.linux import runtime_digest

    monkeypatch.setattr(observation, "_CONTROLLER", install)
    monkeypatch.setattr(observation, "_open_trusted_directory", lambda path: os.open(path, 0))
    monkeypatch.setattr(
        observation, "runtime_digest", lambda path: runtime_digest(path, require_immutable=False),
    )
    return (
        observation._BOOT_ID.read_text(encoding="ascii").strip(),
        str(runtime_digest(install, require_immutable=False)),
    )


async def _source_phase(assembled, monkeypatch, parent, boot, installation, raw, staged):
    from constructicon.api import source_review_operator as operator

    def assemble(host, custody, commit):
        assert host is assembled
        provider = assemble_source_review(host, custody, commit, scripted=True)[0]
        if json.loads(raw)["phase"] == "run":
            assert provider.launcher.claude.expected_tree == SCRIPTED_SOURCE_TREE
            assembled.state.source_launcher = provider.launcher
        return provider

    monkeypatch.setattr(operator, "assemble_source_review", assemble)

    def read_placement(path):
        assert path == parent.parent / ("source-permit-" + json.loads(raw)["window_id"])
        if not path.is_file():
            raise ContractViolation("missing root placement")
        return path.read_bytes()

    monkeypatch.setattr(native.qualification, "_read_authorization_bytes", read_placement)
    phases = operator.SourceReviewOperator(assembled, parent, boot, installation)
    return await operator.source_command(phases, raw, staged=staged)


async def _installed_phase(case, wheel, parent, settings, raw, staged):
    """A new isolated interpreter per command. Exchange only files in private custody."""
    entry = parent / (json.loads(raw)["phase"] + ".input")
    entry.write_text(json.dumps({
        "settings": settings, "raw": raw.decode(), "staged": str(staged) if staged else None,
    }), encoding="utf-8")
    args = ["-q", case.node.nodeid, "--basetemp", str(entry.with_suffix(".tmp"))]
    child = await asyncio.to_thread(
        subprocess.run, wheel_command(*wheel, args, crash_subject=entry),
        cwd=case.config.rootpath, env=os.environ | {"PYTEST_ADDOPTS": ""},
        capture_output=True, timeout=120,
    )
    if settings["interrupt"] and json.loads(raw)["phase"] == "run":
        assert child.returncode == _CRASH_EXIT, (child.stdout, child.stderr)
        raise RuntimeError("lost run process")
    assert child.returncode == 0, (child.stdout, child.stderr)
    return entry.with_suffix(".output").read_bytes()


async def _phase_child(assembled, monkeypatch, tmp_path, entry, install):
    parent = entry.parent
    data = json.loads(entry.read_bytes())
    settings = data["settings"]
    _wheel_observations(install, monkeypatch)
    world, store = _reserved_store(
        assembled, tmp_path, monkeypatch, root=Path(settings["store"]),
    )
    phase = json.loads(data["raw"])["phase"]
    running = phase == "run"
    if phase == "recover":
        assert list(parent.glob("withdrawal-*"))
        store.withdraw()  # Reconstruct the withdrawn portable store double.
    if running and settings["interrupt"]:
        _expire_crashed_lease(monkeypatch)
        exchange = LinuxLauncher.exchange

        async def interrupt(self, command, **kwargs):
            result = await exchange(self, command, **kwargs)
            assert result.returncode == 0 and assembled.state.peer.callback_replies == 1
            assert len(list(parent.glob("selection-*"))) == 1
            assert_wheel_imports(install)
            os._exit(_CRASH_EXIT)

        monkeypatch.setattr(LinuxLauncher, "exchange", interrupt)
    peer = assembled.state.peer
    peer.read_path = "review.txt"
    peer.reply_text = _document(BEFORE, AFTER).decode()
    peer.result_text = "The change updates the charge computation."
    result = await _source_phase(
        assembled, monkeypatch, parent, settings["boot"], settings["installation"],
        data["raw"].encode(), Path(data["staged"]) if data["staged"] else None,
    )
    assert len(world.credential_opens) == peer.callback_replies == int(running)
    assert len(assembled.state.exchanges) == len(assembled.state.workers) == int(running)
    assert world.holder is None and assembled.state.guards == 0
    assert assembled.state.native_joined == running
    assert_wheel_imports(install)
    entry.with_suffix(".output").write_bytes(result)


@pytest.mark.parametrize(
    "fault", ["approved", "revoked", "missing", "unplaced", "different", "permit",
              "deadline", "interrupt", "reply", "withdrawn", "removed", "during-probe"],
)
async def test_source_review_consumer_operator_window(
    assembled, tmp_path, monkeypatch, fault, scripted_source_transfer, request,
):
    from scripts.ops import m9_owner_approval
    from scripts.ops.source_review_window import run_window, selection

    from constructicon.api.source_review_record import issue
    from constructicon.substrate.executors.claude_host import READ_SECONDS

    wheel = getattr(request.config.option, "source_review_wheel", None)
    if entry := getattr(request.config.option, "source_review_crash_subject", None):
        await _phase_child(assembled, monkeypatch, tmp_path, entry, wheel[0])
        return
    case = request
    if wheel and fault in ("approved", "interrupt"):
        # Measure a separate guest installation from the supervisor's own wheel.
        site = shutil.copytree(wheel[0], tmp_path / "guest")
        wheel = (site, wheel[1])
        boot, installation = _wheel_observations(site, monkeypatch)
    else:
        from scripts.ops import source_review_window

        from constructicon.api import source_review_operator

        boot, installation = "boot", "install"

        def check(*, expected_boot, expected_installation):
            assert (expected_boot, expected_installation) == (boot, installation)

        monkeypatch.setattr(source_review_window, "require_source_review_host", check)
        monkeypatch.setattr(source_review_operator, "require_source_review_observation", check)

    subject = _subject(tmp_path, AFTER)
    expected = _document(BEFORE, AFTER)
    request = SourceReviewInput(
        review_commit=subject.review_commit, document_sha256=subject.document_sha256,
        document_bytes=subject.document_bytes,
    )
    parent = tmp_path / "operator-window"
    parent.mkdir(mode=0o700)
    if os.name == "nt":
        # The Windows pytest temp ancestry can have inherited write ACEs.
        monkeypatch.setattr(m9_owner_approval, "_check_windows_acl", lambda *a, **kw: None)
    world, store = _reserved_store(assembled, tmp_path, monkeypatch)
    binding = store.binding

    selected = selection(
        subject, assembled.grants.model_copy(update={"timeout_s": READ_SECONDS}),
        controller="a" * 40, runtime=str(mark("runtime")), host_key_alias="source-review-fixture",
    )
    raw = issue(selected, not_after=datetime.now(UTC) + timedelta(minutes=10))
    record_sha256 = hashlib.sha256(raw).hexdigest()
    record_path = parent / "approval.json"
    fd = os.open(record_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)

    peer = assembled.state.peer
    peer.read_path = "review.txt"
    peer.reply_text = expected.decode("utf-8")
    peer.result_text = "The change updates the charge computation."
    transfers = []
    windows = []
    deliveries = []

    def transfer(document, observed_request, alias):
        assert observed_request == request and alias == "source-review-fixture"
        assert document == expected
        if scripted_source_transfer is None:
            stage = parent / "staging"
            stage.mkdir(mode=0o700)
            fd = os.open(stage / "review.txt", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(document)
        else:
            stage = scripted_source_transfer(document, observed_request, alias)
        assert (stage / "review.txt").read_bytes() == expected
        transfers.append(stage)
        if fault == "revoked":
            (parent / f"revoked-{record_sha256}").touch(mode=0o600)
        return stage

    calls = []

    async def command(raw, *, staged):
        phase = json.loads(raw)["phase"]
        calls.append(phase)
        if phase == "run" and fault == "permit":
            slot, = parent.glob("selection-*")
            slot.write_bytes(slot.read_bytes() + b" ")
        if phase == "run" and fault == "deadline":
            fields = json.loads(raw)
            slot, = parent.glob("selection-*")
            permit = QualificationAuthorization.model_validate_json(slot.read_bytes())
            altered = permit.model_copy(update={
                "not_after": permit.not_after + timedelta(seconds=1),
            })
            slot.write_bytes(altered.model_dump_json().encode())
            fields["permit_sha256"] = hashlib.sha256(slot.read_bytes()).hexdigest()
            raw = json.dumps(fields).encode()
        if wheel and fault in ("approved", "interrupt"):
            settings = dict(
                store=str(binding.root), boot=boot, installation=installation,
                interrupt=fault == "interrupt",
            )
            result = await _installed_phase(case, wheel, parent, settings, raw, staged)
        else:
            if phase == "run" and fault == "interrupt":
                raise RuntimeError("lost run process")
            result = await _source_phase(
                assembled, monkeypatch, parent, boot, installation, raw, staged,
            )
        if phase == "prepare":
            windows.append(parent / json.loads(result)["window_id"])
        if phase == "qualify" and fault == "missing":
            observed = json.loads(result)
            del observed["document_bytes"]
            return json.dumps(observed).encode()
        if phase == "run" and fault == "reply":
            (windows[0] / "reply.json").write_bytes(b"{}")
        assert expected not in result and peer.result_text.encode() not in result
        assert str(parent).encode() not in result
        return result

    receipt = parent / f"withdrawal-{record_sha256}"

    def collect(delivery):
        if not wheel:
            assert assembled.state.native_joined
        assert world.holder is None and assembled.state.guards == 0
        assert receipt.is_file()
        assert (windows[0] / "withdrawn").is_file()
        with pytest.raises(ContractViolation, match="selection"):
            binding.open_candidate()
        assert delivery.subject == subject and delivery.approval_id == record_sha256
        assert not delivery.simulated and delivery.cost_usd is None
        assert delivery.usage.intent.source == "claude_main_loop_v1"
        outcome = delivery.usage.outcome
        assert (outcome.input_tokens, outcome.output_tokens) == (1, 1)
        assert not list(parent.parent.glob("source-permit-*"))
        deliveries.append(delivery.reply)

    @contextmanager
    def place(path, data):
        assert path == parent.parent / ("source-permit-" + windows[0].name)
        if fault == "unplaced":
            yield
            return
        with path.open("xb") as stream:
            stream.write(data + b" " if fault == "different" else data)
        if fault in ("withdrawn", "removed"):
            acquire = native.ClaudeOperatorProvider.acquire

            async def lose_placement(provider, context):
                if fault == "withdrawn":
                    (windows[0] / "withdrawn").touch()
                else:
                    path.unlink()
                return await acquire(provider, context)

            monkeypatch.setattr(native.ClaudeOperatorProvider, "acquire", lose_placement)
        if fault == "during-probe":
            assembled.state.probe_hook = path.unlink
        try:
            yield
        finally:
            path.unlink(missing_ok=True)

    async def run():
        return await run_window(
            subject, parent, record_path=record_path, record_sha256=record_sha256,
            selected=selected, store=store, command=command, transfer=transfer, placement=place,
            controller="a" * 40, installation=installation, boot=boot, collect=collect,
        )

    if fault != "approved":
        error, reason = {
            "unplaced": (ContractViolation, "placement mismatch"),
            "different": (ContractViolation, "placement mismatch"),
            "withdrawn": (ContractViolation, "source review did not succeed"),
            "removed": (ContractViolation, "source review did not succeed"),
            "during-probe": (ContractViolation, "source review did not succeed"),
            "revoked": (ValueError, "approval-revoked"),
            "missing": (ValueError, "approval-observation"),
            "permit": (ContractViolation, "permit readback mismatch"),
            "deadline": (ContractViolation, "incoherent source review permit"),
            "interrupt": (RuntimeError, "lost run process"),
            "reply": (ValueError, "approval-reply-readback"),
        }[fault]
        with pytest.raises(error, match=reason):
            await run()
        assert (parent / f"suspended-{record_sha256}").is_file()
        spent = fault not in {"revoked", "missing"}
        assert len(list(parent.glob("selection-*"))) == int(spent)
        assert not deliveries and not (parent / "active").exists()
        window, = windows
        assert (window / "withdrawn").is_file() and not (window / "usage.json").exists()
        if wheel and fault == "interrupt":
            assert (window / "attempt.json").is_file()
            assert not (window / "reply.json").exists()
            slot, = parent.glob("selection-*")
            before = slot.read_bytes()
            recover = json.dumps({
                "phase": "recover", "window_id": window.name,
                "request": request.model_dump(mode="json"),
            }).encode()
            assert json.loads(await command(recover, staged=None)) == {"status": "cancelled"}
            assert list(parent.glob("selection-*")) == [slot] and slot.read_bytes() == before
            assert calls == ["prepare", "qualify", "run", "recover"]
            assert not (window / "usage.json").exists() and not deliveries
        elif fault in ("removed", "withdrawn", "during-probe"):
            assert not assembled.state.exchanges and not assembled.state.workers
            assert (window / "intent.json").is_file()
            assert (window / "attempt.json").exists() == (fault == "during-probe")
            if fault != "during-probe":
                assert not world.credential_opens and not assembled.state.probes
            else:
                assert len(assembled.state.probes) == 1
        elif fault != "reply":
            assert not assembled.state.exchanges and not assembled.state.workers
            assert not world.credential_opens
            assert not (window / "intent.json").exists()
            assert not (window / "attempt.json").exists()
            assert not (window / "review.sqlite").exists()
    else:
        assert await run() == source_run_id(instruction_for(subject))
        assert len(list(parent.glob("selection-*"))) == 1
        with pytest.raises(ValueError, match="approval-exhausted"):
            await run()
        assert calls == ["prepare", "qualify", "run"]
        if not wheel:
            assert len(assembled.state.exchanges) == len(assembled.state.workers) == 1
            assert len(world.credential_opens) == peer.callback_replies == 1
        assert deliveries == [peer.result_text]
    stage, = transfers
    assert not (stage / "review.txt").exists()
    assert json.loads(receipt.read_bytes()) == {
        "generation_floor": 1,
        "binding_digest": str(digest(
            "native-operator-maintenance", 1, {"key": world.key, "generation_floor": 1},
        )),
    }
    assert world.holder is None
    with pytest.raises(ContractViolation, match="selection"):
        binding.open_candidate()


@pytest.mark.parametrize("fault", [None, "collector", "callback"], ids=[
    "success", "collection-interrupted", "dispatched-failure",
])
async def test_source_review_consumer_relays_exact_read_bound_and_collects_after_closure(
    assembled, tmp_path, monkeypatch, fault, scripted_source_transfer,
):
    after = AFTER + b"#" * 60_000
    after += b"#" * (DOCUMENT_MAX_BYTES - len(_document(BEFORE, after)))
    expected = _document(BEFORE, after)
    assert len(expected) == DOCUMENT_MAX_BYTES
    subject = _subject(tmp_path, after)
    parent = tmp_path / "windows"
    parent.mkdir(mode=0o700)
    instruction = instruction_for(subject)
    approval = OfflineApproval.issue(
        parent, subject, instruction, expires_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    assert hashlib.sha256(expected).hexdigest() == subject.document_sha256

    peer = assembled.state.peer
    peer.read_path = "review.txt"
    peer.reply_text = expected.decode("utf-8")
    peer.result_text = "The change updates the charge computation. " * 100
    if fault == "callback":
        peer.defect = "callback-write"
    closed = []
    private = []
    windows = []
    meter_events = []
    staged = []
    routes = []

    def transfer(document):
        assert document == expected
        stage_path = scripted_source_transfer(document, SourceReviewInput(
            review_commit=subject.review_commit, document_sha256=subject.document_sha256,
            document_bytes=subject.document_bytes,
        ))
        assert (stage_path / "review.txt").read_bytes() == expected
        staged.append(stage_path)
        return stage_path

    def executor_meter(journal, context, *, revision, source, configured_model):
        assert context.run_lease.run_id == source_run_id(instruction)
        assert revision == context.binding.revision
        assert source == "claude_main_loop_v1" and configured_model == "model"
        return SimpleNamespace(
            intend=lambda: meter_events.append("intend"),
            check_dispatch=lambda: meter_events.append("check_dispatch"),
            settle=lambda outcome: meter_events.append(outcome),
        )

    monkeypatch.setattr(SqliteJournal, "executor_meter", executor_meter)
    async def dispose(closure, paths, **kwargs):
        result = await portable_dispose(closure, paths, **kwargs)
        assert closure.is_closed(paths)
        assert not paths.payload.exists()
        closed.append(paths.closure_ref)
        return result

    monkeypatch.setattr(native, "dispose_acquisition", dispose)
    monkeypatch.setattr(contained, "dispose_acquisition", dispose)
    assemble_scripted = _allow_scripted_source_peer(assembled, monkeypatch)

    def assemble(custody, commit):
        if scripted_source_transfer is not None:
            directory, = staged
            assert list(directory.iterdir()) == []
        executor = assemble_scripted(custody, commit)
        windows.append(custody.directory)
        return executor

    run_qualified = source_review_guest.run_qualified

    async def record_route(route, permit, **approval):
        routes.append(route)
        return await run_qualified(route, permit, **approval)

    read_system = source_review_guest.read_system

    def check_qualification(executor, journal, grants):
        assert executor.qualification is not None
        with pytest.raises(ContractViolation, match="does not name this exact Claude READ"):
            require_coherent(executor)
        return read_system(executor, journal, grants)

    monkeypatch.setattr(source_review_guest, "run_qualified", record_route)
    monkeypatch.setattr(source_review_guest, "read_system", check_qualification)

    def collect(delivery):
        assert len(closed) == len(set(closed)) == 2
        assert assembled.state.native_joined
        assert assembled.state.guards == assembled.state.locks == 0
        assert (windows[0] / "withdrawn").is_file()
        assert delivery.simulated and delivery.cost_usd is None
        assert delivery.subject == subject and delivery.approval_id == approval.approval_id
        assert delivery.usage.simulated and delivery.usage.cost_usd is None
        assert (delivery.usage.input_tokens, delivery.usage.output_tokens) == (1, 1)
        private.append(delivery.reply)
        if fault == "collector":
            raise RuntimeError("private collection interrupted")

    async def run():
        return await run_source_review(
            subject, parent, approval=approval, assemble=assemble, collect=collect,
            transfer=transfer if scripted_source_transfer is not None else None,
        )

    run_id = source_run_id(instruction)
    if fault == "collector":
        with pytest.raises(RuntimeError, match="private collection interrupted"):
            await run()
    elif fault == "callback":
        with pytest.raises(ContractViolation, match="source review did not succeed"):
            await run()
    else:
        assert await run() == run_id

    assert [user["message"]["content"] for user in peer.users] == [instruction]
    assert peer.callback_replies == len(assembled.state.workers) == 1
    assert len(assembled.state.exchanges) == 1
    window, = windows
    route, = routes
    assert (window / "withdrawn").is_file()
    with pytest.raises(ContractViolation, match="source review withdrawn"):
        source_review_guest.rehearsal_permit(route, approval.approval_id, approval.expires_at)
    assert len(closed) == len(set(closed)) == 2
    assert private == ([] if fault == "callback" else [peer.result_text])
    assert (window / "usage.json").exists() == (fault != "callback")
    journal = SqliteJournal(window / "review.sqlite", read_only=True)
    head = journal.run_head(run_id)
    assert head is not None
    status = RunStatus.FAILED if fault == "callback" else RunStatus.SUCCEEDED
    assert head.record.status is status
    meter = journal.executor_metering_snapshot(
        run_id, through_event_seq=journal.max_event_seq(run_id), limit=2,
    )
    assert meter is not None and meter.attempt_count == 0 and not meter.attempts
    intent, dispatch, outcome = meter_events
    assert (intent, dispatch) == ("intend", "check_dispatch")
    if fault == "callback":
        assert isinstance(outcome, ExecutorFailure)
    else:
        assert isinstance(outcome, ExecutorSuccess) and outcome.usage is not None
        assert (outcome.usage.input_tokens, outcome.usage.output_tokens) == (1, 1)

    with pytest.raises(ValueError, match="review_approval_already_spent"):
        await run()
    assert windows == [window]
    assert len(assembled.state.exchanges) == peer.callback_replies == 1
    assert private == ([] if fault == "callback" else [peer.result_text])


@pytest.mark.parametrize(
    "revoke", [False, True], ids=["dispatch-disabled", "revoked-during-assembly"],
)
async def test_source_review_consumer_refuses_before_dispatch(assembled, tmp_path, revoke):
    subject = _subject(tmp_path, AFTER)
    parent = tmp_path / "windows"
    parent.mkdir(mode=0o700)
    approval = OfflineApproval.issue(
        parent, subject, instruction_for(subject),
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    windows = []
    private = []

    def assemble(custody, commit):
        windows.append(custody.directory)
        executor, _ = assemble_source_review(assembled, custody, GitSha(commit), scripted=True)
        if revoke:
            approval.revoke()
        return executor

    if revoke:
        exception, reason = ValueError, "review_approval_revoked"
    else:
        exception, reason = ContractViolation, "qualification run was not admitted"
    with pytest.raises(exception, match=reason):
        await run_source_review(
            subject, parent, approval=approval, assemble=assemble, collect=private.append,
        )
    window, = windows
    if revoke:
        assert not (window / "review.sqlite").exists()
    assert (window / "withdrawn").is_file()
    assert not (window / "attempt.json").exists()
    assert not assembled.state.exchanges and not assembled.state.probes
    assert not assembled.state.workers and not private


_CRASH_EXIT = 79


def _run_source_review_crash_child():
    class CrashSubject:
        def pytest_configure(self, config):
            config.option.source_review_crash_subject = Path(sys.argv[1])

    raise SystemExit(pytest.main(sys.argv[2:], plugins=[CrashSubject()]))


def _expire_crashed_lease(monkeypatch):
    # Keep the lease valid during the scripted exchange and expired when the
    # recovering process opens the journal with its regular clock.
    original_init = SqliteJournal.__init__
    child_now = datetime.now(UTC) - timedelta(minutes=2)

    def init(self, db_path, **kwargs):
        original_init(self, db_path, now_fn=lambda: child_now, **kwargs)

    monkeypatch.setattr(SqliteJournal, "__init__", init)


async def _crash_source_review(
    assembled, monkeypatch, subject, parent, *, between_closures, wheel_site,
):
    _expire_crashed_lease(monkeypatch)
    instruction = instruction_for(subject)
    approval = OfflineApproval.issue(
        parent, subject, instruction, expires_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    peer = assembled.state.peer
    peer.read_path = "review.txt"
    peer.reply_text = _document(BEFORE, AFTER).decode("utf-8")
    assemble = _allow_scripted_source_peer(assembled, monkeypatch)

    _simulate_meter(monkeypatch)

    def die():
        assert len(assembled.state.exchanges) == len(assembled.state.workers) == 1
        assert [user["message"]["content"] for user in peer.users] == [instruction]
        assert peer.callback_replies == 1
        if wheel_site is not None:
            assert_wheel_imports(wheel_site[0])
        os._exit(_CRASH_EXIT)

    if between_closures:
        original_transition = SqliteJournal.transition_capability_lease

        def transition(self, lease, **kwargs):
            original_transition(self, lease, **kwargs)
            assert kwargs["target"] == "closed" and kwargs["disposition"] == "released"
            die()

        monkeypatch.setattr(SqliteJournal, "transition_capability_lease", transition)
    else:
        original_exchange = LinuxLauncher.exchange

        async def exchange(self, command, **kwargs):
            result = await original_exchange(self, command, **kwargs)
            assert result.returncode == 0
            die()

        monkeypatch.setattr(LinuxLauncher, "exchange", exchange)

    def collect(_):
        pytest.fail("collection ran before the crash point")

    await run_source_review(subject, parent, approval=approval, assemble=assemble, collect=collect)
    pytest.fail("source review returned before the crash point")


@pytest.mark.parametrize(
    "between_closures", [False, True], ids=["both-leases-open", "between-closures"],
)
async def test_source_review_recovers_after_process_death(
    assembled, tmp_path, monkeypatch, request, between_closures,
):
    wheel_site = getattr(request.config.option, "source_review_wheel", None)
    world, store = _reserved_store(assembled, tmp_path, monkeypatch)
    if subject_path := getattr(request.config.option, "source_review_crash_subject", None):
        subject = ReviewSubject.model_validate_json(subject_path.read_bytes())
        await _crash_source_review(
            assembled, monkeypatch, subject, subject_path.parent / "windows",
            between_closures=between_closures, wheel_site=wheel_site,
        )
        return

    subject = _subject(tmp_path, AFTER)
    saved = tmp_path / "subject.json"
    saved.write_text(subject.model_dump_json(), encoding="utf-8")
    parent = tmp_path / "windows"
    parent.mkdir(mode=0o700)
    args = ["-q", request.node.nodeid, "--basetemp", str(tmp_path / "crash-child")]
    if wheel_site is not None:
        child = wheel_command(*wheel_site, args, crash_subject=saved)
    else:
        runner = (
            "from tests.substrate.test_claude_provider import _run_source_review_crash_child; "
            "_run_source_review_crash_child()"
        )
        child = [sys.executable, "-c", runner, str(saved), *args]
    # The fresh fixture runs with no async finally or pytest teardown at exit.
    crashed = await asyncio.to_thread(
        subprocess.run,
        child,
        cwd=request.config.rootpath, env=os.environ | {"PYTEST_ADDOPTS": ""},
        capture_output=True, text=True, timeout=120,
    )
    assert crashed.returncode == _CRASH_EXIT, (crashed.stdout, crashed.stderr)

    registration, = parent.glob("*/registration")
    custody = SourceReviewCustody.recover(parent, registration.parent.name)
    withdrawal = custody.directory / "withdrawn"
    assert not withdrawal.exists()
    run_id = source_run_id(instruction_for(subject))
    journal = SqliteJournal(custody.directory / "review.sqlite", read_only=True)
    before = journal.run_head(run_id)
    assert before is not None and before.record.status is RunStatus.RUNNING
    assert before.record.lease_expires_at is not None
    assert before.record.lease_expires_at < datetime.now(UTC)
    leases = journal.capability_leases(run_id)
    assert len(leases) == 2 and {lease.binding_id for lease in leases} == {EXECUTOR, WORKSPACE}
    assert {lease.acquisition_epoch for lease in leases} == {1}
    assert sum(lease.state == "closed" for lease in leases) == int(between_closures)
    assert all(lease.state == "active" or lease.disposition == "released" for lease in leases)
    assert all(
        (journal.checkpoint(run_id, lease.path) is not None) == between_closures for lease in leases
    )
    paths = {
        lease.binding_id: AcquisitionPaths(
            custody.executor_root if lease.binding_id == EXECUTOR else custody.workspace_root,
            acquisition_id_for(lease.lease_id, lease.acquisition_epoch),
        )
        for lease in leases
    }
    provider, _ = assemble_source_review(
        assembled, custody, GitSha(subject.review_commit), scripted=True,
    )
    for lease in leases:
        locator = paths[lease.binding_id]
        assert locator.guard.is_file()
        assert provider.closure.is_closed(locator) == (lease.state == "closed")
        if lease.binding_id == WORKSPACE:
            assert locator.payload.is_dir() == (lease.state == "active")
    attempt = custody.directory / "attempt.json"
    attempt_before = attempt.read_bytes()
    attempt_record = json.loads(attempt_before)
    if between_closures:
        assert attempt_record["phase"] == "outcome"
        assert attempt_record["dispatch"] == "completed"
    else:
        assert attempt_record["phase"] == "intent"
        assert "dispatch" not in attempt_record

    # Rebuild the same sealed fixture identity in the fresh process. Withdrawal
    # blocks new acquisition but must leave both stale leases recoverable.
    store.withdraw()
    with pytest.raises(ContractViolation, match="selection"):
        store.binding.open_candidate()

    def forbid(*args, **kwargs):
        pytest.fail("source review recovery attempted new work")

    monkeypatch.setattr(native.ClaudeOperatorProvider, "acquire", forbid)
    monkeypatch.setattr(contained.ContainedWorkspaceProvider, "acquire", forbid)
    monkeypatch.setattr(SqliteJournal, "executor_meter", forbid)

    def assemble(recovered, commit):
        assert recovered == custody and commit == subject.review_commit
        restarted, _ = assemble_source_review(assembled, recovered, commit, scripted=True)
        return restarted

    def wrong_revision(recovered, commit):
        restarted, _ = assemble_source_review(
            assembled, recovered, commit, scripted=True, workspace_revision="other",
        )
        return restarted

    def assert_untouched():
        assert journal.run_head(run_id) == before
        assert journal.capability_leases(run_id) == leases
        assert attempt.read_bytes() == attempt_before
        assert all(
            provider.closure.is_closed(paths[lease.binding_id]) == (lease.state == "closed")
            for lease in leases
        )

    with pytest.raises(ContractViolation, match="manifest does not bind the expected providers"):
        await recover_source_review(subject, parent, custody.window_id, assemble=wrong_revision)
    assert_untouched()

    held = registration.rename(registration.with_name("registration.held"))
    try:
        with pytest.raises(ContractViolation, match=r"custody|registration"):
            await recover_source_review(subject, parent, custody.window_id, assemble=forbid)
        assert_untouched()
    finally:
        held.rename(registration)

    # Recover through the same installed command decoder as a supervisor,
    # without permitting a new exchange. Check idempotence below via the direct API.
    from constructicon.api import source_review_operator as operator

    if wheel_site:
        boot, installation = _wheel_observations(wheel_site[0], monkeypatch)
    else:
        boot, installation = "boot", "install"
        monkeypatch.setattr(operator, "require_source_review_observation", lambda **kw: None)
    command = json.dumps({
        "phase": "recover", "window_id": custody.window_id,
        "request": {key: getattr(subject, key) for key in SourceReviewInput.model_fields},
    }).encode()
    response = await _source_phase(
        assembled, monkeypatch, parent, boot, installation, command, None,
    )
    assert json.loads(response) == {"status": "cancelled"}
    recovered = journal.run_head(run_id)
    assert recovered is not None and recovered.record.status is RunStatus.CANCELLED
    assert recovered.event_kind == "RunCancelled" and recovered.event_seq > before.event_seq
    assert withdrawal.is_file()
    withdrawn_before = withdrawal.stat()
    expected_leases = [
        lease.model_copy(update={
            "state": "closed", "disposition": "released" if between_closures else "discarded",
        })
        for lease in leases
    ]
    assert journal.capability_leases(run_id) == expected_leases
    for locator in paths.values():
        assert provider.closure.is_closed(locator)
        assert locator.guard.is_file() and not locator.payload.exists()

    assert await recover_source_review(subject, parent, custody.window_id, assemble=assemble) is (
        RunStatus.CANCELLED
    )
    assert journal.run_head(run_id) == recovered
    assert journal.capability_leases(run_id) == expected_leases
    assert attempt.read_bytes() == attempt_before
    assert withdrawal.stat() == withdrawn_before
    assert not (custody.directory / "usage.json").exists()
    assert not assembled.state.probes and not assembled.state.exchanges
    assert not world.credential_opens


@pytest.mark.skipif(sys.platform != "linux", reason="guest paths require POSIX")
@pytest.mark.parametrize("fault", ["none", "lost", "park", "refused", "entry"])
async def test_remote_window_separates_operator_and_guest(assembled, monkeypatch, tmp_path, fault):
    from scripts.ops.source_review_remote import RemoteWindow
    from scripts.ops.source_review_window import selection

    from constructicon.api import source_review_operator as operator
    from constructicon.api import source_review_service as service
    from constructicon.api.source_review_record import issue
    from constructicon.substrate.executors.claude_host import READ_SECONDS, ClaudeHostSession
    from constructicon.substrate.git.review_document import prepare_document

    subject = _subject(tmp_path, AFTER)
    work = tmp_path / "local"
    work.mkdir(mode=0o700)
    parent = tmp_path / "guest"
    parent.mkdir(mode=0o700)
    captures = work / "captures"
    captures.mkdir(mode=0o700)
    world, store = _reserved_store(assembled, tmp_path, monkeypatch)
    peer = assembled.state.peer
    peer.read_path = "review.txt"
    peer.reply_text = _document(BEFORE, AFTER).decode()
    peer.result_text = "Private review"
    selected = selection(
        subject, assembled.grants.model_copy(update={"timeout_s": READ_SECONDS}),
        controller="a" * 40, runtime=str(mark("runtime")), host_key_alias="fixture",
    )
    raw = issue(selected, not_after=datetime.now(UTC) + timedelta(minutes=10))
    approval = hashlib.sha256(raw).hexdigest()
    record = work / "approval"
    record.write_bytes(raw)
    record.chmod(0o600)
    host = ClaudeHostSession(parent, "unused", store.binding.root, store.binding.key,
                             parent, parent, parent)
    boundary = RemoteWindow(
        target="fixture@192.0.2.1", alias="fixture", root="/srv/csr1", host=host,
        identity=world.sealed, generation=1, boot="a" * 8 + "-aaaa" * 3 + "-" + "a" * 12,
        installation=str(mark("install")), captures=captures,
    )
    boundary.parent = parent
    monkeypatch.setattr(boundary, "_inventory", lambda name: None)
    monkeypatch.setattr(operator, "require_source_review_observation", lambda **kw: None)
    monkeypatch.setattr(operator, "_read_authorization_bytes", Path.read_bytes)
    monkeypatch.setattr(native.qualification, "_read_authorization_bytes", Path.read_bytes)
    actions = []

    def permit(action, window, expected, data=None):
        actions.append(action)
        path = parent.parent / ("source-permit-" + window)
        if action == "place":
            path.write_bytes(data)
            if fault == "park":
                (work / "PARK-NOW").touch()
        elif action == "remove":
            assert hashlib.sha256(path.read_bytes()).hexdigest() == expected
            path.unlink()
        else:
            assert not path.exists()

    def invoke(name, action, *extra, data=None, **bounds):
        actions.append(name)
        args = dict(zip(extra[::2], extra[1::2], strict=True))
        if action == "prepare":
            request = SourceReviewInput.model_validate_json(args["--metadata"])
            custody = prepare_document(
                data, parent, size=request.document_bytes, sha256=request.document_sha256,
                window_id=args["--window"],
                commit=request.review_commit,
            )
            return json.dumps({"window_id": custody.window_id}).encode()
        if action == "verify":
            store.verify(args["--metadata"])
            return b"ok"
        if action == "withdraw":
            return json.dumps(asdict(store.withdraw())).encode()
        if action == "command":
            envelope = args["--metadata"].encode()
            assert b'"slot"' not in envelope
            if name == "run" and fault == "refused":
                def refuse(argv, **kw):
                    from concurrent.futures import ThreadPoolExecutor

                    fields = json.loads(envelope)
                    fields["store_pin"] = str(mark("different-store"))

                    def mismatch(options):
                        asyncio.run(_source_phase(
                            assembled, monkeypatch, parent, boundary.boot, boundary.installation,
                            json.dumps(fields).encode(), None,
                        ))

                    with ThreadPoolExecutor(max_workers=1) as pool, monkeypatch.context() as patch:
                        patch.setattr(service, "_execute", mismatch)
                        args = ["service", "--action", "command", "--generation", "1"]
                        keys = ("root", "boot", "installation", "store-root", "key", "identity")
                        for key in keys:
                            args.extend(["--" + key, "fixture"])
                        patch.setattr(sys, "argv", args)
                        with pytest.raises(SystemExit) as exc:
                            pool.submit(service.main).result()
                        kw["stderr"].write((exc.value.code + "\n").encode())
                    return SimpleNamespace(returncode=1)

                boundary.run = refuse
                return boundary._call(name, ["fixture"])
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(max_workers=1) as pool:
                result = pool.submit(asyncio.run, _source_phase(
                    assembled, monkeypatch, parent, boundary.boot, boundary.installation,
                    envelope, None,
                )).result()
            if name == "run" and fault == "lost":
                raise RuntimeError("response lost")
            return result
        assert action in ("collect", "close")
        if action == "collect":
            assert (work / ("withdrawal-" + approval)).is_file()
            monkeypatch.setattr(service, "_receive", lambda fd, size: data)
        return service._service(SimpleNamespace(parent=parent), SimpleNamespace(
            action=action, window=args["--window"], metadata=args.get("--metadata"),
            size=int(args.get("--size", "0")),
        ))

    monkeypatch.setattr(boundary, "_permit", permit)
    monkeypatch.setattr(boundary, "_service", invoke)
    delivered = []

    async def execute():
        return await boundary.execute(
            subject, work, record_path=record, record_sha256=approval, selected=selected,
            controller=selected["controller"], collect=delivered.append,
        )

    if fault == "entry":
        from scripts.ops import source_review_entry as entry

        observed = dict(controller=selected["controller"], runtime=selected["runtime"],
                        grants=EffectiveGrants.model_validate(selected["grants"]),
                        host_key_alias="fixture")
        remote = dict(boot=boundary.boot, generation=1)
        monkeypatch.setattr(entry, "activated", lambda window: (remote, observed))
        monkeypatch.setattr(entry, "RemoteWindow", lambda **kwargs: boundary)
        activation = SimpleNamespace(work=work, evidence=work)
        monkeypatch.setattr(entry.ReadWindow, "load", lambda path: activation)
        args = dict(work=work, repository=tmp_path / "source", record_path=record,
                    record_sha256=approval, captures=captures, root="/srv/csr1",
                    installation=boundary.installation, dispatch_sha256=entry.dispatch_pin(
                        remote, selected["controller"], approval, "/srv/csr1",
                        boundary.installation,
                    ))
        with pytest.raises(ValueError):
            await entry.execute(**{**args, "installation": str(mark("swapped"))})
        with pytest.raises(entry.InputsRefused, match=r"^record-digest\Z"):
            await entry.execute(**{**args, "record_sha256": "0" * 64})
        # A host that differs from the approval is refused while the position is unspent.
        differs = {**observed, "runtime": str(mark("another-runtime"))}
        with monkeypatch.context() as patch:
            patch.setattr(entry, "activated", lambda window: (remote, differs))
            with pytest.raises(ValueError):
                await entry.execute(**args)
        assert not (work / "fixture").exists()
        assert not actions and not list(captures.iterdir())
        assert await entry.execute(**args) == source_run_id(instruction_for(subject))
        # A second start stops before the claim. The claim itself also stays exclusive.
        with pytest.raises(entry.InputsRefused, match=r"^captures-not-empty\Z"):
            await entry.execute(**args)
        with pytest.raises(FileExistsError):
            entry.claim(activation, approval, captures, "/srv/csr1", boundary.installation)
        result = json.loads((captures / "delivery.json").read_bytes())
        assert result["reply"] == peer.result_text and result["cost_usd"] is None
        assert result["approval_id"] == approval and result["window_id"] == boundary.window
        assert len(assembled.state.exchanges) == 1 and actions[-2:] == ["withdraw", "collect"]
        return
    if fault == "refused":
        with pytest.raises(ValueError, match="before-dispatch-provider-store"):
            await execute()
        assert not delivered and not assembled.state.exchanges
        assert actions[-4:] == ["remove", "absent", "close", "withdraw"]
        assert not (work / "active").exists() and (work / ("suspended-" + approval)).exists()
        return
    if fault == "park":
        with pytest.raises(ValueError, match="park-requested"):
            await execute()
        assert not delivered and not assembled.state.exchanges
        assert actions[-4:] == ["remove", "absent", "close", "withdraw"]
        assert "run" not in actions and (work / ("suspended-" + approval)).exists()
        return
    if fault == "lost":
        with pytest.raises(ValueError, match="approval-custody"):
            await execute()
        assert (work / "active").exists() and not delivered
        assert (work / ("suspended-" + approval)).exists()
    else:
        assert await execute() == source_run_id(instruction_for(subject))
        delivery, = delivered
        assert delivery.reply == peer.result_text and delivery.cost_usd is None
        assert delivery.usage.outcome.input_tokens == 1
        assert not (work / "active").exists()
    assert actions == ["prepare", "qualify", "verify", "place", "run", "remove", "absent",
                       "close", "withdraw"] + ([] if fault == "lost" else ["collect"])
    assert len(list(work.glob("selection-*"))) == len(assembled.state.exchanges) == 1
    assert not list(parent.glob("selection-*"))
    assert not list(work.glob("*/review.sqlite"))
    assert (parent / boundary.window / "withdrawn").is_file()
    if fault == "none":
        from constructicon.core.qualification import QualificationAuthorization

        permit = QualificationAuthorization.model_validate_json(next(work.glob(
            "selection-*",
        )).read_bytes())
        directory = parent / boundary.window
        reply = (directory / "reply.json").read_bytes()
        result = {"sha256": hashlib.sha256(reply).hexdigest()}
        usage = directory / "usage.json"
        inode = usage.stat().st_ino
        assert boundary.payload(boundary.window, result, permit) == reply
        assert usage.stat().st_ino == inode and len(assembled.state.exchanges) == 1
        usage.write_bytes(b"{}")
        with pytest.raises(FileExistsError):
            boundary.payload(boundary.window, result, permit)
        assert usage.read_bytes() == b"{}"
