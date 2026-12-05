"""Single-use, credential-free M9 comparison with read-only durable replay."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from constructicon.api._m9.comparison_protocol import (
    AttemptEvidence,
    AttemptSpec,
    ComparisonPackage,
    ComparisonScore,
    parse_diagnosis,
    score_comparison,
    validate_evidence,
)

StopReason = Literal[
    "uncertain", "deadline", "invalid_evidence", "invalid_answer",
    "refused", "partial", "timeout", "failed",
]
_DATABASE = "comparison.sqlite3"


class RecordedAttempt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    spec: AttemptSpec
    claimed_at: datetime
    dispatched_at: datetime | None = None
    completed_at: datetime | None = None
    evidence: AttemptEvidence | None = None
    stop_reason: StopReason | None = None


class ComparisonReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    package: ComparisonPackage
    attempts: tuple[RecordedAttempt, ...]
    stop_reason: StopReason | None
    score: ComparisonScore


def _open(database: Path, mode: Literal["ro", "rw"]) -> sqlite3.Connection:
    return sqlite3.connect(f"{database.resolve().as_uri()}?mode={mode}", uri=True)


def _now() -> datetime:
    return datetime.now(UTC)


def _settle_task(task: asyncio.Task[AttemptEvidence]) -> None:
    # A response arriving after the deadline or cancellation cannot become evidence.
    if not task.cancelled():
        task.exception()


async def _call(
    dispatch: Callable[[AttemptSpec], Awaitable[AttemptEvidence]],
    spec: AttemptSpec,
) -> tuple[datetime | None, AttemptEvidence | None, StopReason | None]:
    dispatched_at = None

    async def invoke() -> AttemptEvidence:
        nonlocal dispatched_at
        dispatched_at = _now()
        return await dispatch(spec)

    loop = asyncio.get_running_loop()
    deadline = loop.time() + spec.deadline_seconds
    task = asyncio.create_task(invoke())
    try:
        done, _ = await asyncio.wait((task,), timeout=spec.deadline_seconds)
        if not done or loop.time() > deadline:
            return dispatched_at, None, "deadline"
        if task.cancelled():
            return dispatched_at, None, "uncertain"
        return dispatched_at, task.result(), None
    except Exception:
        return dispatched_at, None, "uncertain"
    finally:
        if not task.done():
            task.cancel()
        task.add_done_callback(_settle_task)


def _answer_stop(spec: AttemptSpec, evidence: AttemptEvidence) -> StopReason | None:
    if evidence.status != "success":
        return evidence.status
    try:
        parse_diagnosis(evidence.output, spec.max_output_bytes)
    except ValueError:
        return "invalid_answer"
    return None


def _verified_evidence(
    package: ComparisonPackage,
    receipt: RecordedAttempt,
    run_ids: set[str],
) -> AttemptEvidence:
    evidence = receipt.evidence
    if evidence is None or not isinstance(evidence.output, bytes):
        raise ValueError("comparison response has no retained output bytes")
    if len(evidence.output) > receipt.spec.max_output_bytes:
        raise ValueError("comparison response exceeds the retained output bound")
    # Round-trip mutable nested model values through strict serialized validation.
    evidence = AttemptEvidence.model_validate_json(evidence.model_dump_json())
    validate_evidence(package, receipt.spec, evidence)
    if (
        receipt.dispatched_at is None
        or receipt.completed_at is None
        or not receipt.dispatched_at <= evidence.started_at
        <= evidence.finished_at <= receipt.completed_at
    ):
        raise ValueError("comparison evidence falls outside the observed dispatch interval")
    if evidence.run_id in run_ids:
        raise ValueError("comparison run identity is already recorded")
    return evidence


async def run_comparison(
    directory: Path,
    package: ComparisonPackage,
    dispatch: Callable[[AttemptSpec], Awaitable[AttemptEvidence]],
) -> ComparisonReport:
    """Start one offline comparison. Subsequent opens may only read its evidence."""
    package = ComparisonPackage.model_validate_json(package.model_dump_json())
    attempts = package.attempts()
    directory.mkdir(parents=True, exist_ok=True)
    database = directory / _DATABASE
    # Exclusive creation reserves this identity before any dispatch. An interruption
    # before schema commit leaves the reservation occupied as well.
    with database.open("xb"):
        pass
    with closing(_open(database, "rw")) as conn:
        conn.execute("PRAGMA synchronous=FULL")
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("CREATE TABLE package (digest TEXT NOT NULL, value TEXT NOT NULL)")
            conn.execute(
                "INSERT INTO package VALUES (?, ?)", (package.digest, package.model_dump_json())
            )
            conn.execute(
                "CREATE TABLE attempt (position INTEGER PRIMARY KEY, value TEXT NOT NULL)"
            )
        run_ids: set[str] = set()
        for spec in attempts:
            claim = RecordedAttempt(spec=spec, claimed_at=_now())
            with conn:
                conn.execute(
                    "INSERT INTO attempt VALUES (?, ?)", (spec.index, claim.model_dump_json())
                )
            dispatched_at, response, stop_reason = await _call(dispatch, spec)
            receipt = RecordedAttempt(
                spec=spec,
                claimed_at=claim.claimed_at,
                dispatched_at=dispatched_at,
                completed_at=_now(),
            )
            if stop_reason is None:
                try:
                    if not isinstance(response, AttemptEvidence):
                        raise ValueError("comparison response has no typed evidence")
                    evidence = _verified_evidence(
                        package, receipt.model_copy(update={"evidence": response}), run_ids
                    )
                except ValueError:
                    stop_reason = "invalid_evidence"
                else:
                    run_ids.add(evidence.run_id)
                    stop_reason = _answer_stop(spec, evidence)
                    receipt = receipt.model_copy(update={"evidence": evidence})
            receipt = receipt.model_copy(update={"stop_reason": stop_reason})
            with conn:
                conn.execute(
                    "UPDATE attempt SET value = ? WHERE position = ?",
                    (receipt.model_dump_json(), spec.index),
                )
            if stop_reason is not None:
                break
    return read_comparison(directory)


def _read_rows(
    database: Path, mode: Literal["ro", "rw"],
) -> tuple[ComparisonPackage, list[tuple[int, str]]]:
    with closing(_open(database, mode)) as conn:
        if mode == "rw":
            # SQLite can roll back an abandoned transaction in query-only mode.
            # The connection cannot issue application writes.
            conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")
        package_rows = conn.execute("SELECT digest, value FROM package LIMIT 2").fetchall()
        if len(package_rows) != 1:
            raise ValueError("comparison package record is missing or duplicated")
        package_digest, package_value = package_rows[0]
        package = ComparisonPackage.model_validate_json(package_value)
        if package.digest != package_digest:
            raise ValueError("comparison package differs from its retained digest")
        rows = conn.execute(
            "SELECT position, value FROM attempt ORDER BY position LIMIT ?",
            (package.max_dispatches + 1,),
        ).fetchall()
        return package, rows


def read_comparison(directory: Path, *, recover: bool = True) -> ComparisonReport:
    """Replay committed evidence. Recover an abandoned SQLite write if needed."""
    database = directory / _DATABASE
    if not database.is_file():
        raise FileNotFoundError(database)
    try:
        package, rows = _read_rows(database, "ro")
    except sqlite3.OperationalError as exc:
        if not recover or exc.sqlite_errorcode != sqlite3.SQLITE_READONLY_ROLLBACK:
            raise
        package, rows = _read_rows(database, "rw")

    attempts: list[RecordedAttempt] = []
    evidence: list[AttemptEvidence] = []
    run_ids: set[str] = set()
    stop_reason: StopReason | None = None
    for expected, (position, value) in zip(package.attempts(), rows, strict=False):
        attempt = RecordedAttempt.model_validate_json(value)
        if stop_reason is not None or position != expected.index or attempt.spec != expected:
            raise ValueError("comparison attempt order or package binding changed")
        if attempt.dispatched_at is None and attempt.completed_at is None:
            if attempt.evidence is not None or attempt.stop_reason is not None:
                raise ValueError("comparison claim carries unexpected terminal evidence")
            stop_reason = "uncertain"
        else:
            if attempt.completed_at is None or not (
                attempt.claimed_at <= (attempt.dispatched_at or attempt.completed_at)
                <= attempt.completed_at
            ):
                raise ValueError("comparison attempt timing changed")
            stop_reason = attempt.stop_reason
            if attempt.evidence is None:
                if stop_reason not in ("uncertain", "deadline", "invalid_evidence"):
                    raise ValueError("comparison terminal evidence is missing")
            else:
                retained = _verified_evidence(package, attempt, run_ids)
                if stop_reason != _answer_stop(expected, retained):
                    raise ValueError("comparison stop reason differs from retained evidence")
                evidence.append(retained)
                run_ids.add(retained.run_id)
        if attempts:
            previous_completion = attempts[-1].completed_at
            if previous_completion is None or previous_completion > attempt.claimed_at:
                raise ValueError("comparison attempts overlap")
        attempts.append(attempt)
    if len(attempts) != len(rows):
        raise ValueError("comparison record exceeds the dispatch limit")
    if len(attempts) != package.max_dispatches and stop_reason is None:
        # Interruption between two attempts, or immediately after reservation.
        stop_reason = "uncertain"
    return ComparisonReport(
        package=package,
        attempts=tuple(attempts),
        stop_reason=stop_reason,
        score=score_comparison(package, tuple(evidence)),
    )
