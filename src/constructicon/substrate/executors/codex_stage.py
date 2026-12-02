"""Disposable, descriptor-pinned Codex homes on Linux tmpfs."""

from __future__ import annotations

import os
import secrets
import stat
import sys
from contextlib import suppress
from pathlib import Path

from constructicon.core.errors import ContractViolation
from constructicon.substrate.executors.credential_stage import MAX_CREDENTIAL_BYTES


def _writable_directory(parent_fd: int, name: str) -> int:
    """Repair only a pinned directory, never a symlink's target."""

    if sys.platform != "linux":
        raise ContractViolation("Codex stage disposal requires Linux")
    pinned = os.open(name, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    try:
        if os.fstat(pinned).st_uid != os.getuid():
            raise ContractViolation("the Codex stage directory has a different owner")
        locator = f"/proc/self/fd/{pinned}"
        os.chmod(locator, 0o700)
        return os.open(locator, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    finally:
        os.close(pinned)


def _remove_directory(parent_fd: int, name: str, directory_fd: int | None = None) -> None:
    """Remove a quiescent owned tree with constant fd depth and no link traversal."""

    if sys.platform != "linux":
        raise ContractViolation("Codex stage disposal requires Linux")
    current = (os.dup(directory_fd) if directory_fd is not None
               else _writable_directory(parent_fd, name))
    original = os.fstat(current)
    stack: list[tuple[str, tuple[int, int], list[str]]] = []
    try:
        os.fchmod(current, 0o700)
        pending = os.listdir(current)
        while True:
            if pending:
                entry = pending.pop()
                info = os.stat(entry, dir_fd=current, follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    child = _writable_directory(current, entry)
                    parent = os.fstat(current)
                    stack.append((entry, (parent.st_dev, parent.st_ino), pending))
                    os.close(current)
                    current = child
                    pending = os.listdir(current)
                else:
                    os.unlink(entry, dir_fd=current)
            elif stack:
                entry, expected_parent, pending = stack.pop()
                parent_fd_opened = os.open(
                    "..", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current,
                )
                parent = os.fstat(parent_fd_opened)
                if (parent.st_dev, parent.st_ino) != expected_parent:
                    os.close(parent_fd_opened)
                    raise ContractViolation("the Codex stage moved during disposal")
                os.close(current)
                current = parent_fd_opened
                os.rmdir(entry, dir_fd=current)
            else:
                break
        selected = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        if (selected.st_dev, selected.st_ino) != (original.st_dev, original.st_ino):
            raise ContractViolation("the Codex stage moved during disposal")
        os.rmdir(name, dir_fd=parent_fd)
    finally:
        os.close(current)


class CredentialStage:
    """A tmpfs home, locked until the supervisor and controller release it.

    Startup discards abandoned stages; locked stages belong to concurrent runs
    or surviving supervisors and are never recovered or published.
    """

    fd: int
    guard_fd: int
    root_fd: int
    container_fd: int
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
        self.fd = self.guard_fd = self.container_fd = -1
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
                    _remove_directory(self.root_fd, name, stale)
                finally:
                    os.close(stale)
            candidate = "stage-" + secrets.token_hex(16)
            os.mkdir(candidate, mode=0o700, dir_fd=self.root_fd)
            self.name = candidate
            self.container_fd = os.open(
                self.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=self.root_fd,
            )
            os.fchmod(self.container_fd, 0o700)
            fcntl.flock(self.container_fd, fcntl.LOCK_EX)
            self.guard_fd = os.dup(self.container_fd)
            os.mkdir("home", mode=0o700, dir_fd=self.container_fd)
            self.fd = os.open("home", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                              dir_fd=self.container_fd)
            os.fchmod(self.fd, 0o700)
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
                _remove_directory(
                    self.root_fd, self.name,
                    self.container_fd if self.container_fd >= 0 else None,
                )
                self.name = ""
        finally:
            for name in ("guard_fd", "fd", "container_fd", "root_fd"):
                fd = getattr(self, name)
                if fd >= 0:
                    with suppress(OSError):
                        os.close(fd)
                    setattr(self, name, -1)
