"""Run or read an offline M9 comparison using fixed synthetic evidence."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import stat
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from constructicon.api._m9.comparison_protocol import (
    AttemptEvidence,
    AttemptSpec,
    Exam,
    ordered_tasks,
    output_sha256,
    synthetic_comparison_package,
    synthetic_grants,
    synthetic_replies,
)
from constructicon.api._m9.comparison_run import read_comparison, run_comparison
from constructicon.core.identity import Digest, digest
from constructicon.substrate.executors.fake import FakeExecutor


async def _dispatch_synthetic(spec: AttemptSpec) -> AttemptEvidence:
    package = synthetic_comparison_package()
    if package.attempts()[spec.index - 1] != spec:
        raise ValueError("offline dispatch does not match the frozen fixture")
    executor = FakeExecutor(synthetic_replies(package), name=package.provider)
    started_at = datetime.now(UTC)
    with closing(executor.ledger):
        outcome = await executor.execute(spec.task(), workspace=None, grants=synthetic_grants())
        (delivered,) = executor.calls
    if delivered.context != spec.context or delivered.response_schema != spec.response_schema:
        raise ValueError("offline executor received a different task shape")
    actual = spec.model_copy(update={"instruction": delivered.instruction})
    return AttemptEvidence.capture(
        spec=actual,
        run_id=f"synthetic-run-{spec.index}",
        checkpoint=f"terminal-{spec.index}",
        status="failed" if outcome.status == "failure" else outcome.status,
        output=outcome.raw_reply.encode("utf-8") if outcome.raw_reply is not None else b"",
        started_at=started_at,
        finished_at=datetime.now(UTC),
    )


def _verify(custody: Path, expected_digest: str) -> dict[str, object]:
    from constructicon.api._m9.comparison_journal import reconstruct_comparison
    from constructicon.api._m9.comparison_supervisor import LIMIT, parse_selection
    from constructicon.substrate.executors.qualification import MAX_AUTHORIZATION_BYTES

    def retained(name: str, limit: int) -> bytes:
        path = custody / name
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("retained selection requires a regular file")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(path, flags | getattr(os, "O_BINARY", 0))
        with os.fdopen(fd, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(before, opened):
                raise ValueError("retained selection file identity changed")
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("retained selection exceeds limit")
        return raw

    selection, permits = parse_selection(
        retained("selection.json", LIMIT),
        tuple(retained(f"permit-{i:02}.json", MAX_AUTHORIZATION_BYTES) for i in range(1, 9)),
        expected_digest,
    )
    report = read_comparison(Path(permits[0].journal).parent, recover=False)
    verified = reconstruct_comparison(
        report, selection.package, expected_package_digest=selection.package.digest,
        expected_manifests=tuple(Digest(pin) for pin in selection.manifests),
        authorizations=permits,
    )
    score = verified.score
    return {
        "usage": [row.model_dump() if row is not None else None for row in verified.usage],
        "cost": None, "backend_requests": None,
        "status": "verified", "selection_digest": expected_digest,
        "verdict": score.verdict, "baseline_passes": score.baseline_passes,
        "candidate_passes": score.candidate_passes,
        "observed_order": score.observed_order,
        "pairs": [
            {
                attempt.arm: attempt.model_dump(
                    mode="json", include={"index", "passed", "started_at", "finished_at"}
                )
                for attempt in (pair.baseline, pair.candidate)
            }
            for pair in score.pairs
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="operation", required=True)
    for name in ("run", "report"):
        cmd = commands.add_parser(name, allow_abbrev=False)
        cmd.add_argument("--directory", required=True, type=Path)
    prepare = commands.add_parser("preflight", allow_abbrev=False)
    prepare.add_argument("--exam", required=True, type=Path)
    prepare.add_argument("--exam-digest", required=True)
    verify = commands.add_parser("verify", allow_abbrev=False)
    verify.add_argument("--custody", required=True, type=Path)
    verify.add_argument("--selection-digest", required=True)
    options = parser.parse_args(argv)

    def refuse(code: str) -> None:
        body = {"status": "refused", "operation": options.operation, "code": code}
        parser.exit(1, json.dumps(body, sort_keys=True) + "\n")

    if options.operation == "verify":
        try:
            result = _verify(options.custody, options.selection_digest)
        except (ValueError, OSError, sqlite3.DatabaseError):
            print(json.dumps({"status": "inconclusive", "verdict": "inconclusive"}))
            return 1
        print(json.dumps(result, sort_keys=True))
        return 0

    try:
        if options.operation == "preflight":
            # The largest valid canonical Exam fits comfortably below this bound.
            with options.exam.open("rb") as stream:
                raw = stream.read(131073)
            if len(raw) > 131072 or output_sha256(raw) != options.exam_digest:
                raise ValueError("exam bytes differ from frozen input")
            exam = Exam.model_validate_json(raw)
            if exam.canonical_bytes != raw:
                raise ValueError("noncanonical exam")
            from constructicon.api._m9.comparison_read import (
                read_assembly_digest,
                read_grants_digest,
                read_graph,
            )
            from constructicon.core.manifest import source_graph_hash_for

            print(json.dumps({
                "assembly_digest": str(read_assembly_digest()),
                "grants_digest": str(read_grants_digest()),
                "arm_graphs": {
                    "baseline": str(source_graph_hash_for(read_graph("baseline"))),
                    "candidate": str(source_graph_hash_for(read_graph("candidate"))),
                },
                "exam_digest": exam.digest,
                "live_decision": "no-go",
                "reason": (
                    "current host pins and a separate spending selection required"
                ),
                "tasks": [
                    {"position": i, "arm": arm,
                     "task_digest": str(digest("m9-comparison-task", 1, task))}
                    for i, (_, arm, task) in enumerate(ordered_tasks(exam), 1)
                ],
            }, sort_keys=True))
            return 0
        if options.operation == "run":
            report = asyncio.run(
                run_comparison(
                    options.directory,
                    synthetic_comparison_package(),
                    _dispatch_synthetic,
                )
            )
        else:
            report = read_comparison(options.directory)
            if report.package != synthetic_comparison_package():
                raise ValueError("only public synthetic reports may be rendered")
    except FileExistsError:
        refuse("M9_OFFLINE_STATE_OCCUPIED")
    except FileNotFoundError:
        refuse("M9_OFFLINE_STATE_NOT_FOUND")
    except (ValueError, sqlite3.DatabaseError):
        refuse("M9_OFFLINE_STATE_INVALID")
    except OSError:
        refuse("M9_OFFLINE_LOCAL_IO_UNAVAILABLE")
    else:
        print(json.dumps(report.model_dump(mode="json"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
