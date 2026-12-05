"""Run or read an offline M9 comparison using fixed synthetic evidence."""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from constructicon.api._m9.comparison_protocol import (
    AttemptEvidence,
    AttemptSpec,
    synthetic_comparison_package,
    synthetic_grants,
    synthetic_replies,
)
from constructicon.api._m9.comparison_run import read_comparison, run_comparison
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("operation", choices=("run", "report"))
    parser.add_argument("--directory", required=True, type=Path)
    options = parser.parse_args(argv)

    def refuse(code: str) -> None:
        body = {"status": "refused", "operation": options.operation, "code": code}
        parser.exit(1, json.dumps(body, sort_keys=True) + "\n")

    try:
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
