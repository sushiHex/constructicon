"""Rehearse the operator comparison route with an actual scripted native byte peer."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from constructicon.api._m9 import comparison_supervisor as supervisor
from constructicon.api._m9.comparison_protocol import (
    synthetic_comparison_package,
    synthetic_replies,
)
from constructicon.api._m9.comparison_read import bound_read_attempt
from constructicon.core.identity import canonical_json
from constructicon.substrate.executors.codex import CodexOperatorProvider, configuration_digest
from constructicon.substrate.executors.codex_host import READ_PROFILE, HostSession
from constructicon.substrate.executors.codex_lane import production_configuration
from tests.substrate import test_codex_adapter as adapter
from tests.substrate.test_codex_protocol import completed

portable_binding = adapter.portable_binding
substituted_guard = adapter.substituted_guard

_WINDOW = "credential-free"


@pytest.fixture
def topology(tmp_path, portable_binding, substituted_guard, monkeypatch):
    _, binding, closure = portable_binding
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    launch_root = tmp_path / "launch"
    launch_root.mkdir(mode=0o700)
    host = HostSession(
        session=tmp_path / "session",
        store_key="fixture",
        sealed=tmp_path / "sealed.json",
        qualification=tmp_path / "qualification.json",
        state=state,
        launch_root=launch_root,
    )
    configuration = production_configuration()
    launchers = {}

    def operator_provider(requested_host, qualification=None):
        assert requested_host == host
        launcher = launchers.get(qualification.authorization_id if qualification else None)
        if launcher is None:
            launcher = adapter.bare_launcher()
        identity = adapter.identity_for(launcher, READ_PROFILE, binding.sealed).model_copy(
            update={"configuration_digest": configuration_digest(configuration)},
        )
        return CodexOperatorProvider(
            launcher=launcher, profile=READ_PROFILE, identity=identity,
            expected_account=adapter.EXPECTED, binary=adapter.BINARY,
            configuration=configuration, catalog=(), acquisition_root=state / "acquisitions",
            binding_store=binding, closure=closure, qualification=qualification,
        )

    monkeypatch.setattr(supervisor, "operator_provider", operator_provider)
    monkeypatch.setattr(supervisor, "_read_protected", lambda path, limit: path.read_bytes())
    monkeypatch.setattr(supervisor, "_boot_id", lambda: "00000000-0000-4000-8000-000000000001")
    if sys.platform == "win32":
        monkeypatch.setattr(supervisor, "state_path", lambda session: (
            session.state / "paired-diagnostic"
        ))

    def arrange_peer(selection, permits, *, timeout_index=None):
        for spec, permit in zip(selection.package.attempts(), permits, strict=True):
            reply = synthetic_replies(selection.package)[spec.instruction]
            output = json.dumps(reply, ensure_ascii=False)
            native = adapter.clean_native(records=[completed(answer=output)])
            result = replace(adapter.FINISHED, timed_out=spec.index == timeout_index)
            launchers[permit.authorization_id] = adapter.bare_launcher(native, result)
        return tuple(launchers.values())

    return host, arrange_peer


def _fresh_read(custody, selection_digest):
    return subprocess.run(
        [sys.executable, "-m", "constructicon.api.m9_offline", "verify",
         "--custody", str(custody), "--selection-digest", selection_digest],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )


def _place_selection(host):
    directory = host.state / "paired-diagnostic"
    directory.mkdir(mode=0o700)
    selection, permits = supervisor.prepare_selection(
        synthetic_comparison_package().exam, host, _WINDOW,
        datetime.now(UTC) + timedelta(minutes=45), supervisor.EXPOSURE,
    )
    custody = host.launch_root / "qualification" / f"m9-comparison-{_WINDOW}"
    custody.mkdir(mode=0o700, parents=True)
    (custody / "selection.json").write_bytes(selection.canonical_bytes)
    for index, permit in enumerate(permits, 1):
        (custody / f"permit-{index:02}.json").write_bytes(canonical_json(permit).encode())
    return selection, permits, custody, directory


@pytest.mark.parametrize("timeout_index", (None, 8), ids=("all-complete", "terminal-timeout"))
async def test_supervised_comparison_delivers_exactly_eight_and_reconstructs_in_new_process(
    topology, timeout_index,
):
    host, arrange_peer = topology
    selection, permits, custody, _ = _place_selection(host)
    launchers = arrange_peer(selection, permits, timeout_index=timeout_index)
    assert len(set(selection.manifests)) == 8
    assert not any(launcher.calls for launcher in launchers)
    report = await supervisor.run_supervised(host, custody, selection.digest)
    assert len(report.attempts) == 8
    assert report.stop_reason == ("timeout" if timeout_index else None)
    assert report.score.verdict == (
        "inconclusive" if timeout_index else "exploratory improvement"
    )
    assert report.score.observed_order == tuple(range(1, 9))
    assert [row.spec.arm for row in report.attempts] == [
        "baseline", "candidate", "candidate", "baseline",
        "baseline", "candidate", "candidate", "baseline",
    ]
    assert [len(launcher.calls) for launcher in launchers] == [1] * 8
    for row, launcher, manifest in zip(
        report.attempts, launchers, selection.manifests, strict=True,
    ):
        (turn,) = [request for request in launcher.native.received
                   if request.get("method") == "turn/start"]
        assert turn["params"]["input"] == [{"type": "text", "text": row.spec.instruction}]
        assert row.evidence.run_id == bound_read_attempt(selection.package, row.spec).run_id
        assert row.evidence.execution_manifest == manifest
    reader = _fresh_read(custody, selection.digest)
    assert reader.returncode == 0 and not reader.stderr, reader
    public = json.loads(reader.stdout)
    assert public["status"] == "verified"
    assert public["selection_digest"] == selection.digest
    assert public["verdict"] == report.score.verdict
    assert public["baseline_passes"] == report.score.baseline_passes
    assert public["candidate_passes"] == report.score.candidate_passes
    assert public["backend_requests"] is None and public["cost"] is None
    assert len(public["usage"]) == 8
    assert not any(case.observation in reader.stdout for case in selection.package.exam.cases)
    assert not any(case.evidence_id in reader.stdout for case in selection.package.exam.cases)

    # Damage native journal evidence while leaving the operator report intact.
    with closing(sqlite3.connect(permits[-1].journal)) as connection, connection:
        (run_id,) = connection.execute("SELECT run_id FROM checkpoints").fetchone()
        assert run_id == report.attempts[-1].evidence.run_id
        connection.execute("DELETE FROM checkpoints WHERE run_id = ?", (run_id,))
    reader = _fresh_read(custody, selection.digest)
    assert reader.returncode == 1 and not reader.stderr, reader
    assert json.loads(reader.stdout) == {"status": "inconclusive", "verdict": "inconclusive"}
    assert [len(launcher.calls) for launcher in launchers] == [1] * 8

    with pytest.raises(FileExistsError):
        await supervisor.run_supervised(host, custody, selection.digest)
    assert [len(launcher.calls) for launcher in launchers] == [1] * 8


async def test_supervised_timeout_stops_before_any_later_turn(topology):
    host, arrange_peer = topology
    selection, permits, custody, directory = _place_selection(host)
    launchers = arrange_peer(selection, permits, timeout_index=1)
    report = await supervisor.run_supervised(host, custody, selection.digest)
    assert report.stop_reason == "timeout"
    (attempt,) = report.attempts
    assert attempt.evidence.status == "timeout"
    assert [len(launcher.calls) for launcher in launchers] == [1] + [0] * 7
    assert [path.name for path in directory.glob("run-*.sqlite")] == ["run-01.sqlite"]
    before = {path.name: hashlib.sha256(path.read_bytes()).digest()
              for path in directory.iterdir() if path.is_file()}
    reader = _fresh_read(custody, selection.digest)
    assert reader.returncode == 1 and not reader.stderr, reader
    assert json.loads(reader.stdout) == {"status": "inconclusive", "verdict": "inconclusive"}
    assert {path.name: hashlib.sha256(path.read_bytes()).digest()
            for path in directory.iterdir() if path.is_file()} == before


def test_verifier_refuses_nonregular_selection(tmp_path):
    selection = tmp_path / "selection.json"
    if sys.platform == "win32":
        selection.mkdir()
    else:
        os.mkfifo(selection)
    reader = _fresh_read(tmp_path, "sha256:" + "0" * 64)
    assert reader.returncode == 1 and not reader.stderr, reader
    assert json.loads(reader.stdout) == {"status": "inconclusive", "verdict": "inconclusive"}


async def test_supervised_selection_drift_fences_next_turn(topology, monkeypatch):
    host, arrange_peer = topology
    selection, permits, custody, _ = _place_selection(host)
    launchers = arrange_peer(selection, permits)
    exchange = adapter.ScriptedLauncher.exchange

    async def change_boot_after_native_exchange(launcher, *args, **kwargs):
        result = await exchange(launcher, *args, **kwargs)
        assert launcher is launchers[0]
        monkeypatch.setattr(
            supervisor, "_boot_id", lambda: "00000000-0000-4000-8000-000000000042",
        )
        return result

    monkeypatch.setattr(adapter.ScriptedLauncher, "exchange", change_boot_after_native_exchange)
    report = await supervisor.run_supervised(host, custody, selection.digest)
    assert report.stop_reason == "uncertain"
    first, fenced = report.attempts
    assert first.evidence is not None and first.evidence.status == "success"
    assert fenced.evidence is None
    assert not Path(permits[1].journal).exists()
    assert [len(launcher.calls) for launcher in launchers] == [1] + [0] * 7


@pytest.mark.parametrize(
    "change", ("reorder", "substitute", "spent", "wrong-digest", "wrong-manifests"),
)
async def test_supervised_comparison_checks_every_permit_before_dispatch(topology, change):
    host, arrange_peer = topology
    selection, permits, custody, directory = _place_selection(host)
    launchers = arrange_peer(selection, permits)
    last = custody / "permit-08.json"
    claimed_digest = selection.digest
    if change == "reorder":
        first = custody / "permit-01.json"
        original = last.read_bytes()
        last.write_bytes(first.read_bytes())
        first.write_bytes(original)
    elif change == "substitute":
        replacement = permits[-1].model_copy(update={"authorization_id": "different-permit"})
        last.write_bytes(canonical_json(replacement).encode())
    elif change == "spent":
        Path(permits[-1].attempt_record).write_bytes(b'{"fixture":"already reserved"}')
    elif change == "wrong-manifests":
        replacement = selection.model_copy(update={"manifests": selection.manifests[::-1]})
        (custody / "selection.json").write_bytes(replacement.canonical_bytes)
        claimed_digest = replacement.digest
    else:
        claimed_digest = "sha256:" + "0" * 64
    with pytest.raises((ValueError, FileExistsError)):
        await supervisor.run_supervised(host, custody, claimed_digest)
    assert not any(launcher.calls for launcher in launchers)
    assert not (directory / "comparison.sqlite3").exists()
