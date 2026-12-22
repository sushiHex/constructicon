"""Offline source-review registration in an operator-protected, retained parent."""

from __future__ import annotations

import json
import os
import re
import secrets
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from constructicon.core.errors import ContractViolation


def _sync_directory(path: Path) -> None:
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


@dataclass(frozen=True)
class SourceReviewCustody:
    """The trusted parent is supplied independently of either lease reference."""

    parent: Path
    window_id: str

    def __post_init__(self) -> None:
        if not re.fullmatch("[0-9a-f]{32}", self.window_id):
            raise ContractViolation("invalid source review window")
        self._verify_parent()

    def _verify_parent(self) -> None:
        try:
            canonical = self.parent.resolve(strict=True)
            info = self.parent.lstat()
        except (OSError, RuntimeError) as exc:
            raise ContractViolation("source review parent unavailable") from exc
        if not self.parent.is_absolute() or self.parent != canonical:
            raise ContractViolation("source review parent must be canonical")
        if not stat.S_ISDIR(info.st_mode):
            raise ContractViolation("source review parent must be a directory")
        if os.name == "posix" and (info.st_uid != os.geteuid() or info.st_mode & 0o022):
            raise ContractViolation("source review parent must be owned and protected")

    @property
    def directory(self) -> Path:
        return self.parent / self.window_id

    @property
    def authority(self) -> Path:
        return self.directory / "git"

    @property
    def workspace_root(self) -> Path:
        return self.directory / "w"

    @property
    def executor_root(self) -> Path:
        return self.directory / "e"

    @classmethod
    def create(cls, parent: Path, *, window_id: str | None = None) -> Self:
        window = cls(parent, secrets.token_hex(16) if window_id is None else window_id)
        # The exclusive directory is itself the durable preparation inventory.
        window.directory.mkdir(mode=0o700)
        _sync_directory(parent)
        window.workspace_root.mkdir(mode=0o700)
        window.executor_root.mkdir(mode=0o700)
        return window

    def _registration(self) -> bytes:
        roots = []
        for path in (self.directory, self.authority, self.workspace_root, self.executor_root):
            info = path.lstat()
            if (not stat.S_ISDIR(info.st_mode) or path.resolve(strict=True) != path
                    or not info.st_ino):
                raise ContractViolation("invalid source review custody root")
            roots.append((str(path), info.st_dev, info.st_ino))
        return json.dumps(roots, separators=(",", ":")).encode("ascii")

    def bind_authority(self) -> None:
        """Publish once after preparation. Partial records can never authorize recovery."""
        self._verify_parent()
        data = self._registration()
        with (self.directory / "registration").open("xb") as record:
            record.write(data)
            record.flush()
            os.fsync(record.fileno())
        _sync_directory(self.directory)

    @classmethod
    def recover(cls, parent: Path, window_id: str) -> Self:
        window = cls(parent, window_id)
        window.verify(authority=window.authority, workspace_root=window.workspace_root,
                      executor_root=window.executor_root)
        return window

    def verify(
        self, *, authority: Path, workspace_root: Path, executor_root: Path | None,
    ) -> str:
        self._verify_parent()
        if (authority != self.authority or workspace_root != self.workspace_root
                or (executor_root is not None and executor_root != self.executor_root)):
            raise ContractViolation("source review custody mismatch")
        try:
            expected = self._registration()
            record = self.directory / "registration"
            if not stat.S_ISREG(record.lstat().st_mode):
                raise ContractViolation("invalid source review registration")
            with record.open("rb") as stream:
                if stream.read(len(expected) + 1) != expected:
                    raise ContractViolation("source review registration mismatch")
        except OSError as exc:
            raise ContractViolation("source review custody unavailable") from exc
        return self.window_id
