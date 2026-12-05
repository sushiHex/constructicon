"""Exercise the offline entry and durable report in independent processes."""

from __future__ import annotations

import json
import subprocess
import sys


def test_offline_comparison_run_and_read_only_report(tmp_path):
    directory = tmp_path / "comparison with spaces"

    def invoke(operation):
        return subprocess.run(
            [sys.executable, "-I", "-B", "-m", "constructicon.api.m9_offline",
             operation, "--directory", str(directory)],
            cwd=tmp_path, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=30, check=False,
        )

    missing = invoke("report")
    assert missing.returncode == 1, (missing.stdout, missing.stderr)
    assert json.loads(missing.stderr)["code"] == "M9_OFFLINE_STATE_NOT_FOUND"
    assert not directory.exists()

    run = invoke("run")
    assert run.returncode == 0, (run.stdout, run.stderr)
    result = json.loads(run.stdout)
    assert result["stop_reason"] is None
    assert len(result["attempts"]) == 8
    assert [attempt["spec"]["arm"] for attempt in result["attempts"]] == [
        "baseline", "candidate", "candidate", "baseline",
        "baseline", "candidate", "candidate", "baseline",
    ]
    assert all(attempt["completed_at"] for attempt in result["attempts"])
    assert len(result["score"]["pairs"]) == 4
    assert result["score"]["verdict"] == "exploratory improvement"
    assert (result["score"]["baseline_passes"], result["score"]["candidate_passes"]) == (3, 4)

    retained = directory / "comparison.sqlite3"
    original = retained.read_bytes(), retained.stat().st_mtime_ns
    replay = invoke("report")
    assert replay.returncode == 0, (replay.stdout, replay.stderr)
    assert json.loads(replay.stdout) == result

    occupied = invoke("run")
    assert occupied.returncode == 1, (occupied.stdout, occupied.stderr)
    assert json.loads(occupied.stderr)["code"] == "M9_OFFLINE_STATE_OCCUPIED"
    assert (retained.read_bytes(), retained.stat().st_mtime_ns) == original
    assert list(directory.iterdir()) == [retained]


def test_offline_entry_rejects_a_different_delivered_instruction(tmp_path, monkeypatch, capsys):
    from constructicon.api import m9_offline
    from constructicon.api._m9.comparison_protocol import synthetic_comparison_package
    from constructicon.substrate.executors.fake import FakeExecutor

    baseline, candidate = synthetic_comparison_package().attempts()[:2]
    execute = FakeExecutor.execute
    routed = []

    async def substitute(self, task, *, workspace, grants):
        assert task == baseline.task()
        outcome = await execute(self, candidate.task(), workspace=workspace, grants=grants)
        assert outcome.status == "success"
        assert outcome.output["evidence_id"] == "ticket-orange"
        routed.extend(self.calls)
        return outcome

    monkeypatch.setattr(FakeExecutor, "execute", substitute)
    directory = tmp_path / "crossed"
    assert m9_offline.main(["run", "--directory", str(directory)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert routed == [candidate.task()]
    assert report["score"]["verdict"] == "inconclusive"
    assert report["stop_reason"] == "invalid_evidence"
    assert report["score"]["baseline_passes"] == report["score"]["candidate_passes"] == 0
