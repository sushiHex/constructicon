"""Scripted SSH that executes the emitted guest command locally."""

from __future__ import annotations

import subprocess
from pathlib import Path

from scripts.ops.claude_read_session import SSH


class ScriptedSsh:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kwargs):
        assert argv[0] == SSH
        self.calls.append(argv)
        return subprocess.run(
            ["/bin/sh", "-c", argv[-1]], env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"},
            **kwargs,
        )
