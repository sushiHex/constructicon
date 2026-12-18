"""Exercise the offline entry and durable report in independent processes."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def test_offline_comparison_run_and_read_only_report(tmp_path):
    directory = tmp_path / "comparison with spaces"
    source = Path(__file__).resolve().parents[2] / "src"
    # Isolated mode ignores PYTHONPATH but still sees editable installs.
    entry = (
        "import runpy, sys; "
        "sys.path.insert(0, sys.argv.pop(1)); "
        "runpy.run_module('constructicon.api.m9_offline', run_name='__main__', alter_sys=True)"
    )

    def invoke(operation):
        return subprocess.run(
            [sys.executable, "-I", "-B", "-c", entry, str(source),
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

def test_preflight_binds_exact_exam_and_exposes_only_task_pins(tmp_path, capsys):
    import pytest

    from constructicon.api._m9.comparison_protocol import (
        output_sha256,
        synthetic_comparison_package,
    )
    from constructicon.api.m9_offline import main
    from constructicon.core.identity import digest

    package = synthetic_comparison_package()
    path = tmp_path / "exam.json"
    path.write_bytes(package.exam.canonical_bytes)
    args = ["preflight", "--exam", str(path), "--exam-digest"]
    assert main([*args, package.exam.digest]) == 0
    result = json.loads(capsys.readouterr().out)
    assert set(result) == {"exam_digest", "live_decision", "reason", "tasks",
                           "assembly_digest", "grants_digest", "arm_graphs"}
    assert result["live_decision"] == "no-go"
    assert result["exam_digest"] == package.exam.digest
    assert result["tasks"] == [
        {"position": a.index, "arm": a.arm,
         "task_digest": str(digest("m9-comparison-task", 1, a.task()))}
        for a in package.attempts()
    ]
    path.write_bytes(package.exam.canonical_bytes + b"\n")
    for pin in (package.exam.digest, output_sha256(path.read_bytes())):
        with pytest.raises(SystemExit) as failure:
            main([*args, pin])
        assert failure.value.code == 1
        captured = capsys.readouterr()
        assert not captured.out
        assert json.loads(captured.err)["code"] == "M9_OFFLINE_STATE_INVALID"


def test_report_refuses_private_package_before_rendering(tmp_path, capsys):
    import asyncio

    import pytest

    from constructicon.api._m9.comparison_protocol import synthetic_comparison_package
    from constructicon.api._m9.comparison_run import run_comparison
    from constructicon.api.m9_offline import main

    package = synthetic_comparison_package()
    private = package.model_copy(update={"exam": package.exam.model_copy(
        update={"case_source": "private provenance marker"}
    )})

    async def interrupted(spec):
        raise RuntimeError("fixture interruption")

    asyncio.run(run_comparison(tmp_path, private, interrupted))
    with pytest.raises(SystemExit) as failure:
        main(["report", "--directory", str(tmp_path)])
    assert failure.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err) == {
        "status": "refused", "operation": "report", "code": "M9_OFFLINE_STATE_INVALID",
    }
