"""Disposable, descriptor-pinned Codex homes on Linux tmpfs."""

from __future__ import annotations

import os
import secrets
import shutil
import sys
from contextlib import suppress
from pathlib import Path

from constructicon.core.errors import ContractViolation
from constructicon.substrate.executors.credential_stage import MAX_CREDENTIAL_BYTES


class CredentialStage:
    """A tmpfs home, locked until the supervisor and controller release it.

    Startup discards abandoned stages; locked stages belong to concurrent runs
    or surviving supervisors and are never recovered or published.
    """

    fd: int
    guard_fd: int
    root_fd: int
    name: str

    def __init__(self, credential_fd: int) -> None:
        if sys.platform != "linux":
            raise ContractViolation("Codex credential stages require Linux")
        import fcntl

        root = Path(f"/dev/shm/constructicon-codex-{os.getuid()}")
        if not any(line.split(" - ", 1)[-1].startswith("tmpfs ")
                   and line.split()[4] == "/dev/shm"
                   for line in Path("/proc/self/mountinfo").read_text().splitlines()):
            raise ContractViolation("the Codex stage requires /dev/shm on tmpfs")
        root.mkdir(mode=0o700, exist_ok=True)
        self.root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        self.fd = self.guard_fd = -1
        self.name = ""
        try:
            fcntl.flock(self.root_fd, fcntl.LOCK_EX)
            info = os.fstat(self.root_fd)
            if info.st_uid != os.getuid() or info.st_mode & 0o7777 != 0o700:
                raise ContractViolation("the Codex stage root is not private")
            for name in os.listdir(self.root_fd):
                if not name.startswith("stage-"):
                    raise ContractViolation("the Codex stage root contains an unknown object")
                stale = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                dir_fd=self.root_fd)
                try:
                    try:
                        fcntl.flock(stale, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                    shutil.rmtree(name, dir_fd=self.root_fd)
                finally:
                    os.close(stale)
            candidate = "stage-" + secrets.token_hex(16)
            os.mkdir(candidate, mode=0o700, dir_fd=self.root_fd)
            self.name = candidate
            self.fd = os.open(self.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                              dir_fd=self.root_fd)
            os.fchmod(self.fd, 0o700)
            fcntl.flock(self.fd, fcntl.LOCK_EX)
            self.guard_fd = os.dup(self.fd)
            source = os.open(f"/proc/self/fd/{credential_fd}", os.O_RDONLY | os.O_CLOEXEC
                             | getattr(os, "O_NOATIME", 0))
            try:
                target = os.open("auth.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                                 0o600, dir_fd=self.fd)
                try:
                    total = 0
                    while chunk := os.read(source, min(65536, MAX_CREDENTIAL_BYTES + 1 - total)):
                        total += len(chunk)
                        if total > MAX_CREDENTIAL_BYTES:
                            raise ContractViolation("the credential exceeds the stage bound")
                        remaining = memoryview(chunk)
                        while remaining:
                            written = os.write(target, remaining)
                            if written <= 0:
                                raise ContractViolation("the credential stage copy stopped")
                            remaining = remaining[written:]
                    os.fchmod(target, 0o600)
                finally:
                    os.close(target)
            finally:
                os.close(source)
        except BaseException:
            self.close()
            raise
        finally:
            if self.root_fd >= 0:
                fcntl.flock(self.root_fd, fcntl.LOCK_UN)

    def close(self, *, remove: bool = True) -> None:
        if sys.platform != "linux":
            raise ContractViolation("Codex credential stages require Linux")
        import fcntl

        try:
            if self.root_fd >= 0:
                fcntl.flock(self.root_fd, fcntl.LOCK_EX)
            if self.name and remove:
                shutil.rmtree(self.name, dir_fd=self.root_fd)
                self.name = ""
        finally:
            for name in ("guard_fd", "fd", "root_fd"):
                fd = getattr(self, name)
                if fd >= 0:
                    with suppress(OSError):
                        os.close(fd)
                    setattr(self, name, -1)
