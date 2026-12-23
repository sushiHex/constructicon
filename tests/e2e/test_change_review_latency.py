"""The committed latency harness runs end to end from this checkout."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from examples import change_review_batch as batch

from constructicon.core.address import RunId
from constructicon.core.errors import JournalDamaged
from tests.e2e.test_change_review_batch_example import (
    entry,
    output,
    source_commits,
    submit_arguments,
)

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
    # The kept work folder does not exist yet, and the report may still go there.
    out = tmp_path / "w" / "r.json"
    process = subprocess.run(
        [sys.executable, "-B", str(SCRIPT), "bench", "--files", "1", "--replies", "1",
         "--history", "1", "--history-files", "2", "--history-replies", "2",
         "--step-timeout", "50", "--out", str(out), "--work", str(tmp_path / "w"), "--keep"],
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


def load_harness():
    spec = importlib.util.spec_from_file_location("change_review_latency", SCRIPT)
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    return harness


@pytest.mark.parametrize(("options", "refusal"), [
    (["--out", "missing/r.json"], "--out needs an existing folder"),
    (["--out", "."], "--out names a folder, not a file"),
    (["--out", "w/r.json", "--work", "w"], "--out inside --work needs --keep"),
    (["--step-timeout", "nan"], "0 < --step-timeout <= 86400"),
    (["--step-timeout", "inf"], "0 < --step-timeout <= 86400"),
    (["--step-timeout", "1e10"], "0 < --step-timeout <= 86400"),
    (["--step-timeout", "86401"], "0 < --step-timeout <= 86400"),
    # Exactly one day passes, so the next check is the one that refuses.
    (["--step-timeout", "86400", "--replies", "2"], "need 0 <= --replies <= --files"),
])
def test_bench_refuses_bad_input_before_any_child_runs(tmp_path, monkeypatch, options, refusal):
    harness = load_harness()
    monkeypatch.setattr(harness, "run", lambda *_: pytest.fail("a child ran before the refusal"))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match=refusal):
        harness.main(["bench", "--files", "1", "--replies", "0", *options])


def test_import_guard_accepts_only_this_checkouts_sources():
    harness = load_harness()
    package, example = (str(source) for source in harness.SOURCES)
    assert harness.outside_root([package, example]) == []
    # A copy installed beneath the root, such as in a virtual environment,
    # is still not the source the subprocesses run.
    installed = str(ROOT / ".venv" / "site-packages" / "constructicon" / "__init__.py")
    assert harness.outside_root([installed, example]) == [installed]


def test_batch_observation_holds_its_view_and_rechecks_later_commits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, before, after = source_commits(
        tmp_path, {"one.py": b""}, {"one.py": b"x = 1\n"},
    )
    state = tmp_path / "state"
    submitted = output(entry(state, *submit_arguments(repository, before, after, ("one.py",))))
    assert submitted["result"]["status"] == "parked" and not submitted["partial"]
    assert submitted["files"][0]["request"] is not None
    run_id = RunId(submitted["run_id"])
    db = state / "review.db"
    system, control, journal = batch.assemble_batch(db)
    try:
        expected = batch.observe(system, control, run_id)
        read_events = batch.events_for

        def commit_damage_after_event_page(control, run_id):
            events = read_events(control, run_id)
            with closing(sqlite3.connect(db)) as writer, writer:
                cursor = writer.execute("DELETE FROM channel_messages")
                assert cursor.rowcount == 1
            return events

        def unexpected_connection():
            pytest.fail("the observation opened a second connection")

        with journal.observation(), monkeypatch.context() as patch:
            patch.setattr(journal, "_connect", unexpected_connection)
            patch.setattr(batch, "events_for", commit_damage_after_event_page)
            assert batch.observe(system, control, run_id) == expected

        with (
            pytest.raises(JournalDamaged, match="channel message append-only history"),
            journal.observation(),
        ):
            batch.observe(system, control, run_id)
    finally:
        asyncio.run(control.shutdown())
