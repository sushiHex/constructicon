"""Run or read an offline M9 comparison using fixed synthetic evidence."""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
from pathlib import Path

from constructicon.api._m9.comparison_protocol import (
    AttemptEvidence,
    AttemptSpec,
    synthetic_attempt_evidence,
    synthetic_comparison_package,
)
from constructicon.api._m9.comparison_run import read_comparison, run_comparison


async def _dispatch_synthetic(spec: AttemptSpec) -> AttemptEvidence:
    return synthetic_attempt_evidence(spec)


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
            report = asyncio.run(run_comparison(
                options.directory, synthetic_comparison_package(), _dispatch_synthetic,
            ))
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
