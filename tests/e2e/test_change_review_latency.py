"""The committed latency harness runs end to end from this checkout."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
SCRIPT = ROOT / "scripts" / "ops" / "change_review_latency.py"


def test_bench_with_history_records_steps_and_journal(tmp_path):
    out, work = tmp_path / "r.json", tmp_path / "w"
    process = subprocess.run(
        [sys.executable, "-B", str(SCRIPT), "bench", "--files", "1", "--replies", "1",
         "--history", "1", "--out", str(out), "--work", str(work)],
        cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
        timeout=300, check=False,
    )
    assert process.returncode == 0, process.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    (run,) = report["runs"]
    assert [s["step"] for s in run["steps"]] == ["submit", "reply1", "status"]
    assert all(s["seconds"] > 0 for s in run["steps"])
    # The measured batch plus one history batch, each its own run.
    assert run["journal"]["runs"] == 2
    assert not work.exists()
