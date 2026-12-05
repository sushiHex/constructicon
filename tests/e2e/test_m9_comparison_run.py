"""Credential-free evidence through the single-use comparison entry."""

from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from constructicon.api._m9 import comparison_run
from constructicon.api._m9.comparison_protocol import (
    AttemptEvidence,
    AttemptSpec,
    synthetic_attempt_evidence,
    synthetic_comparison_package,
)
from constructicon.api._m9.comparison_run import read_comparison, run_comparison


@dataclass
class Dispatch:
    calls: list[AttemptSpec] = field(default_factory=list)

    async def __call__(self, spec: AttemptSpec) -> AttemptEvidence:
        self.calls.append(spec)
        return synthetic_attempt_evidence(spec)


@pytest.mark.asyncio
async def test_all_eight_attempts_and_single_use_readback(tmp_path: Path) -> None:
    package = synthetic_comparison_package()
    dispatch = Dispatch()
    report = await run_comparison(tmp_path, package, dispatch)
    assert dispatch.calls == list(package.attempts())
    assert [spec.arm for spec in dispatch.calls] == [
        "baseline", "candidate", "candidate", "baseline",
        "baseline", "candidate", "candidate", "baseline",
    ]
    assert report.stop_reason is None
    assert report.score.verdict == "exploratory improvement"
    assert all(
        row.dispatched_at is not None and row.completed_at is not None
        and row.claimed_at <= row.dispatched_at <= row.completed_at
        and row.evidence is not None
        for row in report.attempts
    )
    database = tmp_path / "comparison.sqlite3"
    before = database.read_bytes()
    assert read_comparison(tmp_path) == report
    with pytest.raises(FileExistsError):
        await run_comparison(tmp_path, package, dispatch)
    assert len(dispatch.calls) == 8
    assert database.read_bytes() == before


@pytest.mark.asyncio
async def test_concurrent_start_never_invokes_second_dispatch(tmp_path: Path) -> None:
    package = synthetic_comparison_package()
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    dispatch = Dispatch()
    other_dispatch = Dispatch()

    async def block_first(spec: AttemptSpec) -> AttemptEvidence:
        if spec.index == 1:
            first_started.set()
            await release_first.wait()
        return await dispatch(spec)

    first = asyncio.create_task(run_comparison(tmp_path, package, block_first))
    try:
        await asyncio.wait_for(first_started.wait(), timeout=2)
        in_progress = read_comparison(tmp_path)
        assert in_progress.stop_reason == "uncertain"
        assert len(in_progress.attempts) == 1
        assert in_progress.attempts[0].dispatched_at is None
        with pytest.raises(FileExistsError):
            await run_comparison(tmp_path, package, other_dispatch)
    finally:
        release_first.set()
        report = await first
    assert len(report.attempts) == 8
    assert other_dispatch.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault",
    ("wrong_task", "wrong_generation", "altered_output", "crossed_arm", "partial", "over_limit"),
)
async def test_invalid_or_partial_response_stops_before_next_dispatch(
    tmp_path: Path, fault: str,
) -> None:
    package = synthetic_comparison_package()
    dispatch = Dispatch()

    async def faulty(spec: AttemptSpec) -> AttemptEvidence:
        response = await dispatch(spec)
        updates: dict[str, Any]
        match fault:
            case "wrong_task":
                updates = {"spec": spec.model_copy(update={"instruction": "wrong task"})}
            case "wrong_generation":
                updates = {"spec": spec.model_copy(update={"generation": "wrong generation"})}
            case "altered_output":
                return response.model_copy(update={"output": b"altered"})
            case "crossed_arm":
                updates = {"spec": package.attempts()[1]}
            case "partial":
                updates = {"status": "partial"}
            case "over_limit":
                updates = {"output": b"x" * (spec.max_output_bytes + 1)}
            case _:
                pytest.fail(f"unexpected fault {fault}")
        return AttemptEvidence.capture(**({
            "spec": spec,
            "run_id": response.run_id,
            "checkpoint": response.checkpoint,
            "status": response.status,
            "output": response.output,
            "started_at": response.started_at,
            "finished_at": response.finished_at,
        } | updates))

    report = await run_comparison(tmp_path, package, faulty)
    assert len(dispatch.calls) == len(report.attempts) == 1
    assert report.stop_reason == ("partial" if fault == "partial" else "invalid_evidence")
    assert (report.attempts[0].evidence is not None) == (fault == "partial")


class Interrupted(BaseException):
    pass


@pytest.mark.asyncio
@pytest.mark.parametrize("commit_number, claimed, completed", [(1, 0, 0), (2, 1, 0), (3, 1, 1)])
async def test_each_committed_boundary_remains_single_use_after_restore(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    commit_number: int,
    claimed: int,
    completed: int,
) -> None:
    package = synthetic_comparison_package()
    dispatch = Dispatch()
    original_open = comparison_run._open

    class InterruptingConnection(sqlite3.Connection):
        commits = 0

        def __exit__(self, *exc: Any) -> bool:
            result = super().__exit__(*exc)
            if exc[0] is None:
                self.commits += 1
                if self.commits == commit_number:
                    raise Interrupted
            return result

    def interrupt_after_commit(database: Path, mode: str) -> sqlite3.Connection:
        assert mode == "rw"
        return sqlite3.connect(database, factory=InterruptingConnection)

    with monkeypatch.context() as patch:
        patch.setattr(comparison_run, "_open", interrupt_after_commit)
        with pytest.raises(Interrupted):
            await run_comparison(tmp_path, package, dispatch)
    assert comparison_run._open is original_open
    assert len(dispatch.calls) == completed

    restored = tmp_path / "restored"
    restored.mkdir()
    shutil.copyfile(tmp_path / "comparison.sqlite3", restored / "comparison.sqlite3")
    report = read_comparison(restored)
    assert len(report.attempts) == claimed
    assert sum(row.evidence is not None for row in report.attempts) == completed
    assert report.stop_reason == "uncertain"
    with pytest.raises(FileExistsError):
        await run_comparison(restored, package, dispatch)
    assert len(dispatch.calls) == completed


@pytest.mark.asyncio
async def test_lost_reply_halts_without_substitute(tmp_path: Path) -> None:
    dispatch = Dispatch()

    async def lost_reply(spec: AttemptSpec) -> AttemptEvidence:
        await dispatch(spec)
        raise RuntimeError("reply lost")

    package = synthetic_comparison_package()
    report = await run_comparison(tmp_path, package, lost_reply)
    assert len(dispatch.calls) == 1
    assert report.stop_reason == "uncertain"
    assert report.attempts[0].evidence is None
    with pytest.raises(FileExistsError):
        await run_comparison(tmp_path, package, dispatch)
    assert len(dispatch.calls) == 1


@pytest.mark.asyncio
async def test_deadline_prohibits_later_dispatch_and_late_receipt(tmp_path: Path) -> None:
    package = synthetic_comparison_package().model_copy(update={"deadline_seconds": 1})
    calls: list[AttemptSpec] = []
    canceled = asyncio.Event()

    async def over_deadline(spec: AttemptSpec) -> AttemptEvidence:
        calls.append(spec)
        started = datetime.now(UTC)
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            canceled.set()
        return AttemptEvidence.capture(
            spec=spec,
            run_id="late-run",
            checkpoint="late-terminal",
            status="success",
            output=b'{"classification":"network","evidence_id":null}',
            started_at=started,
            finished_at=datetime.now(UTC),
        )

    report = await run_comparison(tmp_path, package, over_deadline)
    await asyncio.wait_for(canceled.wait(), timeout=2)
    assert len(calls) == len(report.attempts) == 1
    assert report.attempts[0].dispatched_at is not None
    assert report.attempts[0].evidence is None
    assert report.stop_reason == "deadline"
    assert read_comparison(tmp_path) == report


@pytest.mark.parametrize("hot_journal", (False, True))
def test_process_death_after_dispatch_reopens_without_redispatch(
    tmp_path: Path, hot_journal: bool,
) -> None:
    child = """
import asyncio
import os
import sqlite3
import sys
from pathlib import Path

from constructicon.api._m9.comparison_protocol import (
    synthetic_attempt_evidence, synthetic_comparison_package,
)
from constructicon.api._m9.comparison_run import read_comparison, run_comparison

directory = Path(sys.argv[2])
package = synthetic_comparison_package()

async def dispatch(spec):
    answer = synthetic_attempt_evidence(spec)
    print(answer.run_id, flush=True)
    if sys.argv[3] == 'True':
        conn = sqlite3.connect(directory / 'comparison.sqlite3')
        conn.execute('PRAGMA cache_size=1')
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('UPDATE attempt SET value = zeroblob(1000000) WHERE position = 1')
    os._exit(27)

if sys.argv[1] == 'run':
    asyncio.run(run_comparison(directory, package, dispatch))
else:
    print(read_comparison(directory).model_dump_json())
    try:
        asyncio.run(run_comparison(directory, package, dispatch))
    except FileExistsError:
        pass
    else:
        sys.exit(2)
"""
    interrupted = subprocess.run(
        [sys.executable, "-c", child, "run", str(tmp_path), str(hot_journal)],
        capture_output=True, text=True, timeout=10, check=False,
    )
    assert interrupted.returncode == 27, interrupted.stderr
    assert len(interrupted.stdout.strip().splitlines()) == 1
    assert interrupted.stdout.strip()
    database = tmp_path / "comparison.sqlite3"
    journal = tmp_path / "comparison.sqlite3-journal"
    if hot_journal:
        assert journal.is_file()
        with (
            closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as conn,
            pytest.raises(sqlite3.OperationalError) as failed_read,
        ):
            conn.execute("SELECT value FROM attempt").fetchall()
        assert failed_read.value.sqlite_errorcode == sqlite3.SQLITE_READONLY_ROLLBACK
    replayed = subprocess.run(
        [sys.executable, "-c", child, "replay", str(tmp_path), str(hot_journal)],
        capture_output=True, text=True, timeout=10, check=False,
    )
    assert replayed.returncode == 0, replayed.stderr
    report = json.loads(replayed.stdout)
    assert report["stop_reason"] == "uncertain"
    assert report["score"]["verdict"] == "inconclusive"
    assert len(report["attempts"]) == 1
    assert report["attempts"][0]["evidence"] is None
    assert report["attempts"][0]["dispatched_at"] is None
    assert not journal.exists()


@pytest.mark.asyncio
async def test_interruption_after_response_before_receipt_keeps_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    dispatch = Dispatch()

    def interrupt(*args: Any, **kwargs: Any) -> AttemptEvidence:
        raise Interrupted

    package = synthetic_comparison_package()
    with monkeypatch.context() as patch:
        patch.setattr(comparison_run, "_verified_evidence", interrupt)
        with pytest.raises(Interrupted):
            await run_comparison(tmp_path, package, dispatch)
    report = read_comparison(tmp_path)
    assert report.stop_reason == "uncertain"
    assert len(report.attempts) == len(dispatch.calls) == 1
    assert report.attempts[0].completed_at is None
    assert report.attempts[0].evidence is None
    with pytest.raises(FileExistsError):
        await run_comparison(tmp_path, package, dispatch)
