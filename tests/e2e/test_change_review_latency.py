"""The committed latency harness runs end to end from this checkout."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ops" / "change_review_latency.py"


def test_bench_with_history_records_steps_and_journal(tmp_path):
    out, work = tmp_path / "r.json", tmp_path / "w"
    # Five review commands at 50 seconds each end inside the outer deadline,
    # so a stuck command is refused by the harness and its cleanup still runs.
    process = subprocess.run(
        [sys.executable, "-B", str(SCRIPT), "bench", "--files", "1", "--replies", "1",
         "--history", "1", "--step-timeout", "50", "--out", str(out), "--work", str(work)],
        cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
        timeout=300, check=False,
    )
    assert process.returncode == 0, process.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    (run,) = report["runs"]
    steps = {s["step"]: s for s in run["steps"]}
    assert list(steps) == ["submit", "reply1", "status"]
    assert all(s["seconds"] > 0 for s in steps.values())
    assert steps["reply1"]["answered"] == steps["status"]["answered"] == 1
    # The measured batch plus one history batch, each its own run, and the
    # history batch's reply was observed answered.
    assert run["journal"]["runs"] == 2
    assert run["history_answered"] == 1
    assert not work.exists()


def test_bench_with_an_answered_two_file_history(tmp_path):
    out = tmp_path / "r.json"
    process = subprocess.run(
        [sys.executable, "-B", str(SCRIPT), "bench", "--files", "1", "--replies", "1",
         "--history", "1", "--history-files", "2", "--history-replies", "2",
         "--step-timeout", "50", "--out", str(out), "--work", str(tmp_path / "w")],
        cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
        timeout=300, check=False,
    )
    assert process.returncode == 0, process.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["arguments"]["history_files"] == 2
    assert report["arguments"]["history_replies"] == 2
    (run,) = report["runs"]
    assert run["history_answered"] == 2
    assert run["journal"]["runs"] == 2
    assert run["journal"]["attestations"] == 3


def test_import_guard_accepts_only_this_checkouts_sources():
    spec = importlib.util.spec_from_file_location("change_review_latency", SCRIPT)
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    package, example = (str(source) for source in harness.SOURCES)
    assert harness.outside_root([package, example]) == []
    # A copy installed beneath the root, such as in a virtual environment,
    # is still not the source the subprocesses run.
    installed = str(ROOT / ".venv" / "site-packages" / "constructicon" / "__init__.py")
    assert harness.outside_root([installed, example]) == [installed]
