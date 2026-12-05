"""Credential-free evidence through the single-use comparison entry."""

from __future__ import annotations

import asyncio
import shutil
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from constructicon.api._m9 import comparison_run
from constructicon.api._m9.comparison_protocol import (
    AttemptEvidence,
    AttemptSpec,
    output_sha256,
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
                updates = {"output": b"altered"}
            case "crossed_arm":
                updates = {"spec": package.attempts()[1]}
            case "partial":
                updates = {"status": "partial"}
            case "over_limit":
                output = b"x" * (spec.max_output_bytes + 1)
                updates = {"output": output, "output_digest": output_sha256(output)}
            case _:
                pytest.fail(f"unexpected fault {fault}")
        return response.model_copy(update=updates)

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
