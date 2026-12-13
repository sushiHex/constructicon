"""Real durable batch -> prepared input -> scripted native window -> checked reply.

The native fixture runs the actual producer, adapter, supervisor, guest shell,
closure and collector. Only external transport/platform primitives are fake.
Private operator custody is trusted; this is no attestation against an operator
rewriting every private record, and it proves no model quality or live host.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from examples import change_review as source
from examples import change_review_batch as batch
from scripts.ops import change_review_batch_prepare as preparation
from scripts.ops import change_review_batch_reply as bridge
from scripts.ops import change_review_input as producer
from scripts.ops import change_review_reply as collector

from constructicon.api import change_review_advice as route
from constructicon.api.control import ControlPlane
from constructicon.core.address import RunId
from constructicon.core.control import ControlCode, ControlRejected, command_id_for
from tests import test_change_review_read as chain
from tests.e2e.test_change_review_batch_example import (
    by_path,
    entry,
    output,
    source_commits,
    submit_arguments,
)
from tests.substrate import test_codex_adapter as adapter
from tests.substrate.test_codex_adapter import portable_binding as portable_binding
from tests.substrate.test_codex_adapter import substituted_guard as substituted_guard
from tests.substrate.test_codex_protocol import completed, usage_update
from tests.test_change_review_input import source_world as source_world


def local(state: Path, operation):
    """Use the ordinary durable assembly, and shut down its real workers."""
    async def run():
        system, control = source.assemble(state / "review.db")
        try:
            return await operation(system, control)
        finally:
            await control.shutdown()

    return asyncio.run(run())


@pytest.fixture
def native_world(tmp_path, monkeypatch, portable_binding, substituted_guard, source_world):
    controller_repository, controller, _, _ = source_world
    # On Windows pytest's temp root lacks private-custody ACLs. Replace only
    # that platform primitive, as test_change_review_reply.checked does.
    real_private = collector.private_directory

    def private(path):
        if os.name == "posix":
            real_private(path)

    monkeypatch.setattr(collector, "private_directory", private)
    monkeypatch.setattr(batch, "POLL_SECONDS", 0.01)
    worlds = []

    def create(
        answer="Opaque advice: test the empty input.", *, emits_usage=True,
        identical_summaries=False,
    ):
        root = tmp_path / f"world-{len(worlds)}"
        root.mkdir()
        before_calc = b"def calc(values): return 1\n"
        after_calc = b"def calc(values): return 2\n"
        repository, before, after = source_commits(
            root,
            {"calc.py": before_calc,
             "sibling.py": before_calc if identical_summaries else b"def sibling(): pass\n"},
            {"calc.py": after_calc,
             "sibling.py": after_calc if identical_summaries else b"def sibling(): return 3\n"},
        )
        state = root / "state"
        submitted = output(entry(state, *submit_arguments(
            repository, before, after, ("calc.py", "sibling.py"),
        )))
        assert submitted["result"]["status"] == "parked"
        selected = by_path(submitted)["calc.py"]
        packet = root / "packet"

        async def prepare(system, control):
            return preparation.prepare_batch_input(
                system, control, run_id=RunId(submitted["run_id"]),
                file_id=selected["file_id"], controller=controller,
                controller_repository=controller_repository, out=packet,
            )

        binding = local(state, prepare)
        raw = (packet / "summary.json").read_bytes()
        monkeypatch.setattr(chain, "DEMO", route.ChangeSummaryV2.model_validate_json(raw))
        monkeypatch.setattr(chain, "SUMMARY", raw)
        native_root = root / "native"
        native_root.mkdir()
        platform = chain.Platform(native_root, monkeypatch, portable_binding, answer=answer)
        records = [usage_update(input_tokens=37, output_tokens=11)] if emits_usage else []
        platform.native = adapter.clean_native(records=[*records, completed(answer=answer)])
        selection, selection_digest = chain.selection(native_root, summary=raw)
        host, result = platform.window(selection, selection_digest)
        collected = collector.collect(platform.custody, result.record, packet)
        world = SimpleNamespace(
            root=root, state=state, submitted=submitted, selected=selected,
            packet=packet, binding=binding,
            binding_sha256=hashlib.sha256((packet / "binding.json").read_bytes()).hexdigest(),
            platform=platform, host=host, result=result, collected=collected,
            counts=platform.counts.copy(), answer=answer,
        )
        worlds.append(world)
        return world

    return create


def handback(world, *, key="native-handback", **changes):
    async def apply(system, control):
        return await bridge.handback(
            system, control, **{
                "binding_file": world.packet / "binding.json",
                "binding_sha256": world.binding_sha256,
                "work": world.platform.custody, "record": world.result.record,
                "key": key, **changes,
            },
        )

    return local(world.state, apply)


def retained(world):
    system, control = source.assemble(world.state / "review.db")
    run_id = RunId(world.submitted["run_id"])
    return system, control, batch.observe(system, control, run_id)


def status_with_report(world, report, *, format="json"):
    path = world.root / "captured-handback.json"
    raw = producer._wire(report)
    path.write_bytes(raw)
    return entry(
        world.state, "--format", format, "status", "--run-id", world.submitted["run_id"],
        "--handback", str(path), "--handback-sha256", hashlib.sha256(raw).hexdigest(),
    )


def test_status_keeps_missing_native_observations_unknown(native_world):
    world = native_world(emits_usage=False)
    first = handback(world)
    status = output(status_with_report(world, first))
    native_status = status["native_handback"]
    assert native_status["metering"]["attempt_count"] == 1
    (group,) = native_status["metering"]["groups"]
    assert group["known_input_tokens"] is None
    assert group["known_output_tokens"] is None
    report = status_with_report(world, first, format="text")
    assert report.returncode == 0 and not report.stderr
    native = report.stdout.split("native_handback:\n", 1)[1]
    assert '"known_input_tokens":null' in native
    assert '"known_output_tokens":null' in native
    assert "Null native tokens, charge and backend request count mean unknown." in native
    assert "confirmed_charge: null" in native and "backend_request_count: null" in native


def test_actual_collector_advice_at_batch_bound_replies_once_and_keeps_usage_separate(
    native_world, monkeypatch, capsys,
):
    answer = "\N{SNOWMAN}" * 1365 + "x"
    assert len(answer.encode("utf-8")) == batch.MAX_ADVICE_BYTES
    world = native_world(answer)
    assert (world.result.reason, world.result.cleanup) == ("read-settled", "clean")
    assert world.result.accepted_read_sha256 is not None
    assert world.collected["status"] == "delivered"
    assert world.collected["advice"]["advice"] == answer
    assert world.platform.turns() == 1
    assert world.counts["guest-dispatch"] == 1
    assert world.counts["guest-replay"] == 1
    # The entry's one-run native journal is never the batch journal.
    assert Path(world.platform.local(chain.JOURNAL)) != world.state / "review.db"
    calls = []
    real = collector.collect

    def collect(*args):
        calls.append(args)
        return real(*args)

    monkeypatch.setattr(collector, "collect", collect)
    first = handback(world)
    replay = handback(world)
    assert calls == [(world.platform.custody, world.result.record, world.packet)] * 2
    assert first["reply_command"]["command"]["replayed"] is False
    assert replay["reply_command"]["command"]["replayed"] is True
    assert replay["reply_command"]["message_id"] == first["reply_command"]["message_id"]
    assert first["file_id"] == world.selected["file_id"]
    assert first["request_id"] == world.selected["request"]["message_id"]
    assert first["binding_sha256"] == world.binding_sha256
    assert first["wait_status"] == "settled" and first["partial"] is False
    assert first["usage_relation"] == "separate_not_attributed"
    assert first["native_window"] == {
        name: world.collected[name] for name in (
            "run_id", "window", "accepted_read_sha256", "approval_sha256", "approval_slot",
            "summary_sha256", "instruction_digest", "metering",
        )
    }
    (group,) = first["native_window"]["metering"]["groups"]
    assert (group["known_input_tokens"], group["known_output_tokens"]) == (37, 11)
    assert first["native_window"]["metering"]["confirmed_charge"] is None
    assert first["native_window"]["metering"]["estimate"] is None
    assert "advice" not in first and answer not in json.dumps(first, ensure_ascii=False)
    system, control, observed = retained(world)
    files = by_path(observed)
    assert files["calc.py"]["advice"]["advice"] == answer
    assert files["calc.py"]["advice"]["actor_id"] == source.OPERATOR.actor_id
    assert files["sibling.py"]["request"] == by_path(world.submitted)["sibling.py"]["request"]
    assert files["sibling.py"]["reply"] is None and files["sibling.py"]["status"] == "parked"
    result = source.checked(control.runs_result(source.OPERATOR, RunId(observed["run_id"])))
    assert observed["result"] == result.model_dump(mode="json")
    assert first["batch_root"] == {
        "run_id": observed["run_id"], "status": observed["result"]["status"],
        "metering": observed["result"]["metering"],
    }
    assert replay["batch_root"] == first["batch_root"]
    assert source.checked(control.runs_list(source.OPERATOR)).page.count == 1
    reply = system._journal.channel_reply_for(
        channel_id=source.CHANNEL_ID, request_id=first["request_id"],
    )
    assert reply is not None and str(reply.message_id) == first["reply_command"]["message_id"]
    command_id = command_id_for(source.OPERATOR.actor_id, "channels_reply", "native-handback")
    writer = system._journal.channel_message_writer(message_id=reply.message_id)
    assert writer is not None and writer.command_id == command_id
    assert world.platform.counts == world.counts and world.platform.turns() == 1
    # The ordinary status entry is read-only and accepts one explicit receipt.
    plain = output(entry(world.state, "status", "--run-id", observed["run_id"]))
    assert plain["native_handback"] is None
    first_status = output(status_with_report(world, first))
    replay_status = output(status_with_report(world, replay))
    for response in (first_status, replay_status):
        assert response["result"] == plain["result"]
        assert response["files"] == plain["files"]
        native_status = response["native_handback"]
        assert native_status["source"] == "pinned_operator_handback"
        assert native_status["reply_message_id"] == str(reply.message_id)
        assert native_status["reply_command_id"] == command_id
        assert native_status["metering"]["attempt_count"] == 1
        assert native_status["metering"]["groups"] == [group]
        assert native_status["metering"]["confirmed_charge"] is None
        assert native_status["backend_request_count"] is None
        assert observed["files"] == response["files"]
    assert first_status["native_handback"]["report_sha256"] != (
        replay_status["native_handback"]["report_sha256"]
    )
    mismatched = {**first, "file_id": next(
        item["file_id"] for item in observed["files"] if item["path"] == "sibling.py"
    )}
    refused = status_with_report(world, mismatched)
    assert refused.returncode == 1 and not refused.stdout
    assert json.loads(refused.stderr)["error"] == "batch_handback_reply_mismatch"
    unknown_command = json.loads(producer._wire(first))
    unknown_command["reply_command"]["command"]["command_id"] = "cmd-" + "0" * 64
    refused = status_with_report(world, unknown_command)
    assert refused.returncode == 1 and not refused.stdout
    assert json.loads(refused.stderr)["error"] == "batch_handback_command_mismatch"
    refused = entry(
        world.state, "status", "--run-id", observed["run_id"],
        "--handback", str(world.root / "captured-handback.json"),
        "--handback-sha256", "0" * 64,
    )
    assert refused.returncode == 1 and not refused.stdout
    assert json.loads(refused.stderr)["error"] == "batch_handback_pin_mismatch"

    # The actual CLI writes binary UTF-8 JSON, including on Windows. Reuse
    # the original key and real retained evidence, so this spends no turn.
    argv = ["--state", str(world.state), "--binding", str(world.packet / "binding.json"),
            "--binding-sha256", world.binding_sha256,
            "--work", str(world.platform.custody), "--record", str(world.result.record),
            "--key", "native-handback"]
    capsys.readouterr()
    assert bridge.main(argv) == 0
    emitted = capsys.readouterr()
    assert emitted.err == "" and json.loads(emitted.out) == replay
    assert len(emitted.out.encode("utf-8")) <= bridge.MAX_REPLY_BYTES

    # The same retained reply can be captured and opened by another operator
    # without a checkout-relative cwd, shell redirection, or rehashing.
    reports = world.root / "reports"
    reports.mkdir(mode=0o700)
    capture = reports / "my report's $& \u2018\u2019\u201a\u201b evidence.json"
    unrelated = world.root / "elsewhere"
    unrelated.mkdir()
    monkeypatch.chdir(world.root)
    assert bridge.main([*argv, "--report-out", str(capture.relative_to(world.root))]) == 0
    captured = capsys.readouterr()
    receipt_json, command = captured.err.splitlines()
    receipt = json.loads(receipt_json)
    raw = capture.read_bytes()
    assert raw == producer._wire(replay) == captured.out.encode("utf-8")
    assert Path(receipt["report_path"]) == capture.resolve()
    assert receipt["report_sha256"] == hashlib.sha256(raw).hexdigest()
    invocation = [
        "powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command,
    ] if os.name == "nt" else ["/bin/sh", "-c", command]
    for actual_argv in (receipt["status_argv"], invocation):
        status = subprocess.run(
            actual_argv, cwd=unrelated, stdin=subprocess.DEVNULL, capture_output=True,
            timeout=90, check=False,
        )
        assert status.returncode == 0, status.stderr
        assert status.stderr == b""
        assert b"native_handback:" in status.stdout
        assert receipt["report_sha256"].encode() in status.stdout
        assert b'"known_input_tokens":37' in status.stdout
    argv[argv.index(world.binding_sha256)] = "0" * 64
    assert bridge.main(argv) == 1
    emitted = capsys.readouterr()
    assert emitted.err == ""
    assert json.loads(emitted.out) == {
        "status": "refused", "reason": "batch_binding_pin_mismatch", "partial": False,
    }
    argv[argv.index("0" * 64)] = world.binding_sha256
    # Bind the serialization ceiling against this actual response. The check
    # is after Core's durable replay, so report retained effects as unverified.
    completed_replays = []
    real_reply = ControlPlane.channels_reply
    before_command = system._journal.command(command_id)
    before_events = system._journal.events(RunId(observed["run_id"]))

    async def counted_reply(self, *args, **kwargs):
        result = source.checked(await real_reply(self, *args, **kwargs))
        completed_replays.append(result.model_dump(mode="json"))
        return result

    with monkeypatch.context() as patch:
        patch.setattr(bridge, "MAX_REPLY_BYTES", len(producer._wire(replay)) - 1)
        patch.setattr(ControlPlane, "channels_reply", counted_reply)
        with pytest.raises(bridge.HandbackUnverified,
                           match=r"^batch_bridge_response_unbounded$") as unverified:
            handback(world)
        expected_unverified = {
            "status": "unverified", "reason": "batch_bridge_response_unbounded",
            "partial": True, "root_run_id": world.submitted["run_id"],
            "file_id": first["file_id"], "request_id": first["request_id"],
            "reply_command": replay["reply_command"],
            "next_action": (
                "Inspect retained batch state; replay only the original key and inputs."
            ),
        }
        assert unverified.value.response == expected_unverified
        assert bridge.main(argv) == 1
        emitted = capsys.readouterr()
        assert emitted.err == "" and json.loads(emitted.out) == expected_unverified
    assert completed_replays == [replay["reply_command"]] * 2
    # A lost return after a real committed/replayed command preserves uncertainty
    # about the reply result; the exact original key remains the repair route.
    lost_returns = []

    async def lose_reply(self, *args, **kwargs):
        result = source.checked(await real_reply(self, *args, **kwargs))
        lost_returns.append(result.model_dump(mode="json"))
        raise OSError("fixture lost command return")

    with monkeypatch.context() as patch:
        patch.setattr(ControlPlane, "channels_reply", lose_reply)
        with pytest.raises(bridge.HandbackUnverified,
                           match=r"^batch_reply_outcome_unverified$") as unverified:
            handback(world)
    assert lost_returns == [replay["reply_command"]]
    assert unverified.value.response == {
        **expected_unverified, "reason": "batch_reply_outcome_unverified",
        "reply_command": None,
    }
    assert system._journal.command(command_id) == before_command
    assert system._journal.events(RunId(observed["run_id"])) == before_events
    assert system._journal.channel_reply_for(
        channel_id=source.CHANNEL_ID, request_id=first["request_id"],
    ) == reply
    assert world.platform.counts == world.counts and world.platform.turns() == 1


def test_report_capture_never_overwrites_or_replies_twice(native_world, monkeypatch, capsys):
    world = native_world()
    reports = world.root / "reports"
    reports.mkdir(mode=0o700)
    occupied = reports / "occupied.json"
    occupied.write_bytes(b"previous operator capture")
    argv = ["--state", str(world.state), "--binding", str(world.packet / "binding.json"),
            "--binding-sha256", world.binding_sha256,
            "--work", str(world.platform.custody), "--record", str(world.result.record),
            "--key", "native-handback", "--report-out"]
    command_id = command_id_for(source.OPERATOR.actor_id, "channels_reply", "native-handback")
    capsys.readouterr()
    assert bridge.main([*argv, str(occupied)]) == 1
    refused = capsys.readouterr()
    assert refused.err == ""
    assert json.loads(refused.out) == {
        "status": "refused", "reason": "batch_report_destination_exists", "partial": False,
    }
    assert occupied.read_bytes() == b"previous operator capture"
    system, _, _ = retained(world)
    assert system._journal.command(command_id) is None

    def fail_fsync(_fd):
        raise OSError("fixture capture durability failure")

    with monkeypatch.context() as patch:
        patch.setattr(bridge.os, "fsync", fail_fsync)
        assert bridge.main([*argv, str(reports / "uncertain.json")]) == 1
    unverified = capsys.readouterr()
    assert unverified.err == ""
    failure = json.loads(unverified.out)
    assert failure["status"] == "unverified" and failure["partial"] is True
    assert failure["reason"] == "batch_report_capture_unverified"
    assert failure["reply_command"]["command"]["replayed"] is False
    reply_id = failure["reply_command"]["message_id"]
    system, _, _ = retained(world)
    retained_command = system._journal.command(command_id)
    assert retained_command is not None

    assert bridge.main([*argv, str(reports / "recovered.json")]) == 0
    recovered = capsys.readouterr()
    assert json.loads(recovered.err.splitlines()[0])["report_sha256"]
    reply = json.loads(recovered.out)["reply_command"]
    assert reply["command"]["replayed"] is True
    assert reply["message_id"] == reply_id
    assert system._journal.command(command_id) == retained_command
    assert world.platform.counts == world.counts and world.platform.turns() == 1


def test_accepted_native_advice_over_batch_utf8_bound_refuses_without_truncation(
    native_world, monkeypatch,
):
    world = native_world("\N{SNOWMAN}" * 1365 + "xx")
    assert world.collected["status"] == "delivered"
    assert world.collected["advice"]["reply_bytes"] == batch.MAX_ADVICE_BYTES + 1
    refuse_before_command(world, monkeypatch, lambda: handback(world))
    assert world.collected["advice"]["advice"] == world.answer


def refuse_before_command(world, monkeypatch, operation, *, match=None):
    """Static refusal: no command claim, channel mutation, or worker recovery."""
    system, _, before = retained(world)
    events = system._journal.events(RunId(before["run_id"]))
    calls = []

    async def forbidden(*args, **kwargs):
        calls.append(kwargs)
        pytest.fail("refused bridge reached channels_reply")

    with monkeypatch.context() as patch:
        patch.setattr(ControlPlane, "channels_reply", forbidden)
        with pytest.raises((ValueError, RuntimeError), match=match):
            operation()
    assert calls == []
    after_system, _, after = retained(world)
    assert after == before
    assert after_system._journal.events(RunId(before["run_id"])) == events
    command_id = command_id_for(source.OPERATOR.actor_id, "channels_reply", "native-handback")
    assert after_system._journal.command(command_id) is None
    assert world.platform.counts == world.counts and world.platform.turns() <= 1


def test_identical_summary_sibling_requires_human_reply(native_world, source_world, monkeypatch):
    # Produce the exact legacy packets and run the real window with only the
    # new ambiguity check disabled.
    with monkeypatch.context() as legacy:
        legacy.setattr(preparation, "_require_unique_source", lambda *_: None)
        world = native_world(identical_summaries=True)
    assert world.collected["status"] == "delivered"
    controller_repository, controller, _, _ = source_world
    sibling = by_path(world.submitted)["sibling.py"]
    packet = world.root / "sibling-packet"

    async def prepare(system, control):
        return preparation.prepare_batch_input(
            system, control, run_id=RunId(world.submitted["run_id"]),
            file_id=sibling["file_id"], controller=controller,
            controller_repository=controller_repository, out=packet,
        )

    reason = "batch_native_ambiguous_source"
    with pytest.raises(ValueError, match=reason):
        local(world.state, prepare)
    assert not packet.exists()

    with monkeypatch.context() as legacy:
        legacy.setattr(preparation, "_require_unique_source", lambda *_: None)
        binding = local(world.state, prepare)
    assert binding["request_id"] != world.binding["request_id"]
    assert (packet / "packet.json").read_bytes() != (world.packet / "packet.json").read_bytes()
    for name in ("summary.json", "instruction.txt"):
        assert (packet / name).read_bytes() == (world.packet / name).read_bytes()

    sibling_binding = {
        "binding_file": packet / "binding.json",
        "binding_sha256": hashlib.sha256((packet / "binding.json").read_bytes()).hexdigest(),
    }
    refuse_before_command(
        world, monkeypatch, lambda: handback(world, **sibling_binding), match=reason,
    )
    refuse_before_command(world, monkeypatch, lambda: handback(world), match=reason)

    # Simulate one already-committed legacy command for the original member.
    with monkeypatch.context() as legacy:
        legacy.setattr(preparation, "_require_unique_source", lambda *_: None)
        first = handback(world)
    replay = handback(world)
    assert replay["reply_command"]["command"]["replayed"] is True
    assert replay["reply_command"]["message_id"] == first["reply_command"]["message_id"]
    with pytest.raises(ValueError, match=reason):
        handback(world, key="sibling-native-answer", **sibling_binding)

    output(entry(
        world.state, "reply", "--run-id", world.submitted["run_id"],
        "--file-id", sibling["file_id"], "--advice", "Per-file human reply.",
        "--key", "sibling-human-answer",
    ))
    _, _, observed = retained(world)
    files = by_path(observed)
    assert files["calc.py"]["advice"]["advice"] == world.answer
    assert files["sibling.py"]["advice"]["advice"] == "Per-file human reply."
    assert world.platform.counts == world.counts and world.platform.turns() == 1


def test_differing_siblings_window_is_refused_for_another_member(
    native_world, source_world, monkeypatch,
):
    # Refs #585. The positive control, calc.py's own handback in this default
    # world, is test_actual_collector_advice_at_batch_bound_replies_once_...
    world = native_world()
    assert world.collected["status"] == "delivered"
    controller_repository, controller, _, _ = source_world
    sibling = by_path(world.submitted)["sibling.py"]
    packet = world.root / "sibling-packet"

    async def prepare(system, control):
        return preparation.prepare_batch_input(
            system, control, run_id=RunId(world.submitted["run_id"]),
            file_id=sibling["file_id"], controller=controller,
            controller_repository=controller_repository, out=packet,
        )

    binding = local(world.state, prepare)
    assert binding["request_id"] != world.binding["request_id"]
    assert (packet / "summary.json").read_bytes() != (world.packet / "summary.json").read_bytes()

    sibling_binding = {
        "binding_file": packet / "binding.json",
        "binding_sha256": hashlib.sha256((packet / "binding.json").read_bytes()).hexdigest(),
    }
    raised = []

    def attempt():
        try:
            handback(world, **sibling_binding)
        except BaseException as error:
            raised.append(error)
            raise

    # The collector, bound to sibling.py's packet, rejects calc.py's printed
    # run_id and instruction_digest before the bridge reaches any command.
    refuse_before_command(world, monkeypatch, attempt, match=r"\AREPLY_ADVICE_INVALID\Z")
    assert [type(error) for error in raised] == [collector.ReplyRefused]
    assert str(raised[0]) == collector.ADVICE_INVALID
    _, _, observed = retained(world)
    assert by_path(observed)["sibling.py"]["reply"] is None


def test_real_not_delivered_window_refuses_before_batch_mutation(native_world, monkeypatch):
    world = native_world("")
    assert world.collected["status"] == "not-delivered"
    assert world.result.accepted_read_sha256 is None
    assert "advice" not in world.collected
    refuse_before_command(world, monkeypatch, lambda: handback(world))


def test_binding_packet_and_window_tamper_refuse_then_stale_request_uses_core_conflict_rules(
    native_world, monkeypatch, capsys,
):
    world = native_world()
    assert world.collected["status"] == "delivered"
    refuse_before_command(
        world, monkeypatch, lambda: handback(world, binding_sha256="0" * 64),
    )
    instruction = world.packet / "instruction.txt"
    original = instruction.read_bytes()
    instruction.write_bytes(original + b" ")
    refuse_before_command(world, monkeypatch, lambda: handback(world))
    instruction.write_bytes(original)
    # A new caller pin cannot turn another request into the selected member.
    wrong_packet = world.root / "wrong-selection"
    shutil.copytree(world.packet, wrong_packet)
    wrong_binding = {**world.binding, "request_id":
                     by_path(world.submitted)["sibling.py"]["request"]["message_id"]}
    wrong_raw = json.dumps(wrong_binding, sort_keys=True).encode("utf-8")
    (wrong_packet / "binding.json").write_bytes(wrong_raw)
    refuse_before_command(world, monkeypatch, lambda: handback(
        world, binding_file=wrong_packet / "binding.json",
        binding_sha256=hashlib.sha256(wrong_raw).hexdigest(),
    ))
    # Change one retained evidence file in a copy of an actually accepted
    # producer tree; the collector, rather than caller JSON, rejects it.
    copied = world.root / "tampered-custody"
    shutil.copytree(world.platform.custody, copied)
    evidence = next(copied.glob("native-*/captures/read-projection.stdout"))
    evidence.write_bytes(evidence.read_bytes() + b" ")
    refuse_before_command(world, monkeypatch, lambda: handback(
        world, work=copied, record=copied / world.result.record.name,
    ))
    # Answer the exact request through the standard public command first.
    output(entry(
        world.state, "reply", "--run-id", world.submitted["run_id"],
        "--file-id", world.selected["file_id"], "--advice", "Earlier operator reply.",
        "--key", "prior-answer",
    ))
    refuse_before_command(world, monkeypatch, lambda: handback(world))
    # A known caller key must reach Core so its payload comparison, rather
    # than a bridge replay cache, decides the conflict.
    calls = []
    real = ControlPlane.channels_reply

    async def counted(self, *args, **kwargs):
        calls.append(kwargs)
        return await real(self, *args, **kwargs)

    monkeypatch.setattr(ControlPlane, "channels_reply", counted)
    with pytest.raises(bridge.HandbackRefused,
                       match=r"control\.idempotency\.conflict") as refused:
        handback(world, key="prior-answer")
    assert len(calls) == 1
    expected = {
        "status": "refused", "reason": "batch_reply_rejected", "partial": False,
        "fault_codes": ["control.idempotency.conflict"],
    }
    assert refused.value.response == expected
    capsys.readouterr()
    assert bridge.main([
        "--state", str(world.state), "--binding", str(world.packet / "binding.json"),
        "--binding-sha256", world.binding_sha256, "--work", str(world.platform.custody),
        "--record", str(world.result.record), "--key", "prior-answer",
    ]) == 1
    emitted = capsys.readouterr()
    assert emitted.err == "" and json.loads(emitted.out) == expected
    assert world.answer not in emitted.out and "Earlier operator reply." not in emitted.out
    assert str(world.root) not in emitted.out
    assert len(calls) == 2
    _, _, observed = retained(world)
    assert by_path(observed)["calc.py"]["advice"]["advice"] == "Earlier operator reply."
    assert by_path(observed)["sibling.py"]["reply"] is None
    assert world.platform.counts == world.counts and world.platform.turns() == 1


def test_typed_core_refusal_cli_retains_codes_without_private_fault_details(
    tmp_path, monkeypatch, capsys,
):
    outcome = ControlRejected.one_fault(
        ControlCode.IDEMPOTENCY_CONFLICT, "fixture private message", "fixture private repair",
        {"payload": "fixture private details"},
    )
    refused = bridge.HandbackRefused(outcome)
    expected = {
        "status": "refused", "reason": "batch_reply_rejected", "partial": False,
        "fault_codes": ["control.idempotency.conflict"],
    }
    assert refused.response == expected

    async def execute(_args):
        raise refused

    monkeypatch.setattr(bridge, "execute", execute)
    assert bridge.main([
        "--state", str(tmp_path / "state"), "--binding", str(tmp_path / "binding.json"),
        "--binding-sha256", "0" * 64, "--work", str(tmp_path / "work"),
        "--record", str(tmp_path / "record"), "--key", "typed-refusal",
    ]) == 1
    emitted = capsys.readouterr()
    assert emitted.err == "" and json.loads(emitted.out) == expected
    assert "fixture private" not in emitted.out and "fixture private" not in str(refused)
    assert not (tmp_path / "state").exists()
