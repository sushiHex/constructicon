"""Acceptance-lane crash worker for the git authority (M3): dies via
``os._exit`` at a named probe mid-merge, or while a check of its gate runs; a
fresh process must recover from durable git + journal state alone."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from pathlib import Path

from constructicon.core.address import RunId
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.gitworld import GOOD_FIX, build_git_system, build_graph

CRASH_EXIT_CODE = 42
GOAL_INPUT = {"goal": {"title": "add double()", "content": GOOD_FIX}}


def main() -> None:
    world_dir = Path(os.environ["CONSTRUCTICON_GIT_WORLD"])
    probe = os.environ["CONSTRUCTICON_CRASH_PROBE"]
    run_id = RunId(os.environ["CONSTRUCTICON_RUN_ID"])
    journal = SqliteJournal(world_dir / "journal.db")
    system, _ = build_git_system(world_dir, journal, owner_id=f"git-crash-{os.getpid()}")

    def die(name: str) -> None:
        if name == probe:
            os._exit(CRASH_EXIT_CODE)  # real, immediate process death

    def die_inside_a_check(started: Path) -> None:
        while not started.exists():
            time.sleep(0.05)
        os._exit(CRASH_EXIT_CODE)

    journal.fault_probe = die
    if check := os.environ.get("CONSTRUCTICON_HELD_CHECK"):
        threading.Thread(target=die_inside_a_check, args=(Path(check),), daemon=True).start()
    result = asyncio.run(system._start_direct(build_graph(), GOAL_INPUT, run_id=run_id))
    print(result.status.value)


if __name__ == "__main__":
    main()
