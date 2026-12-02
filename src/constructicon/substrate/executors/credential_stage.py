"""Opaque Codex credential publication after native process teardown (ADR 0028).

The caller owns the pinned directories and retains custody through this call.
No credential contents, paths or exception text cross the public result.
"""

from __future__ import annotations

import os
import secrets
import stat
import sys
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from constructicon.core.errors import ContractViolation

MAX_CREDENTIAL_BYTES = 1_048_576
CREDENTIAL_FILE = "auth.json"
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_O_CLOEXEC = getattr(os, "O_CLOEXEC", 0)


class CredentialFailureStage(StrEnum):
    """Closed path-free diagnostics; never derived from an exception message."""

    CUSTODY = "custody"
    SOURCE_OPEN = "source-open"
    SOURCE_CHECK = "source-check"
    COPY = "copy"
    CANONICAL_OPEN = "canonical-open"
    CANONICAL_CHECK = "canonical-check"
    COMPARE = "compare"
    FILE_SYNC = "file-sync"
    REPLACE = "replace"
    DIRECTORY_SYNC = "directory-sync"
    CLEANUP = "cleanup"


@dataclass(frozen=True)
class CredentialPublication:
    """Publication facts, independent of the native process's success."""

    replaced: bool
    durable: bool
    changed: bool | None
    failure_stage: CredentialFailureStage | None = None


class CredentialPublicationError(ContractViolation):
    """A failed publication; replacement may already have happened before sync."""

    def __init__(
        self, *, replaced: bool, stage: CredentialFailureStage,
        durable: bool = False, changed: bool | None = None,
    ) -> None:
        super().__init__(f"the staged credential publication failed at {stage.value}")
        self.replaced = replaced
        self.durable = durable
        self.changed = changed
        self.stage = stage


def _checked(info: os.stat_result, owner_uid: int) -> None:
    if not (
        stat.S_ISREG(info.st_mode)
        and stat.S_IMODE(info.st_mode) == 0o600
        and info.st_uid == owner_uid
        and info.st_nlink == 1
        and 0 < info.st_size <= MAX_CREDENTIAL_BYTES
    ):
        raise ContractViolation("the staged credential has invalid metadata")


def _read_exact(fd: int, length: int) -> bytes:
    chunks: list[bytes] = []
    remaining = length
    while remaining:
        chunk = os.read(fd, remaining)
        if not chunk:
            raise ContractViolation("the credential changed during comparison")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def publish_credential(
    stage_fd: int, store_fd: int, *, owner_uid: int,
    check_custody: Callable[[], object],
) -> CredentialPublication:
    """Validate and atomically publish only ``auth.json`` from a pinned stage.

    Call only after *all* native processes have been reaped, under the retained
    store lock. Both custody observations are synchronous; no await separates
    validation from replacement. A directory-sync failure is an explicit
    replaced-but-not-durable failure, never a claim that old bytes survived.
    """

    source = target = -1
    temporary: str | None = None
    replaced = False
    durable = False
    changed: bool | None = None
    stage = CredentialFailureStage.CUSTODY
    try:
        if sys.platform != "linux":
            raise ContractViolation("credential publication requires Linux")
        if type(owner_uid) is not int or owner_uid < 0:
            raise ContractViolation("the credential owner is invalid")
        for directory in (stage_fd, store_fd):
            if not stat.S_ISDIR(os.fstat(directory).st_mode):
                raise ContractViolation("credential publication requires pinned directories")
        check_custody()
        stage = CredentialFailureStage.SOURCE_OPEN
        source = os.open(
            CREDENTIAL_FILE,
            os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK | _O_CLOEXEC,
            dir_fd=stage_fd,
        )
        stage = CredentialFailureStage.SOURCE_CHECK
        initial = os.fstat(source)
        _checked(initial, owner_uid)
        # The temporary is host-created and never selected by zone input.
        stage = CredentialFailureStage.COPY
        candidate = f".auth.{secrets.token_hex(16)}.pending"
        target = os.open(
            candidate, os.O_RDWR | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_CLOEXEC,
            0o600, dir_fd=store_fd,
        )
        temporary = candidate
        chmod = getattr(os, "fchmod", None)
        if chmod is None:
            raise ContractViolation("credential publication requires descriptor chmod")
        chmod(target, 0o600)
        if os.fstat(target).st_uid != owner_uid:
            raise ContractViolation("the publication process does not own the store")
        copied = 0
        while chunk := os.read(source, min(65536, MAX_CREDENTIAL_BYTES + 1 - copied)):
            copied += len(chunk)
            if copied > MAX_CREDENTIAL_BYTES:
                raise ContractViolation("the staged credential exceeds its bound")
            remaining = memoryview(chunk)
            while remaining:
                written = os.write(target, remaining)
                if written <= 0:
                    raise ContractViolation("the staged credential copy stopped")
                remaining = remaining[written:]
        stage = CredentialFailureStage.SOURCE_CHECK
        final = os.fstat(source)
        _checked(final, owner_uid)
        selected = os.stat(CREDENTIAL_FILE, dir_fd=stage_fd, follow_symlinks=False)
        unchanged_fields = ("st_dev", "st_ino", "st_mode", "st_uid", "st_gid", "st_nlink",
                            "st_size", "st_mtime_ns", "st_ctime_ns")
        if (copied != initial.st_size
                or any(getattr(final, name) != getattr(initial, name) for name in unchanged_fields)
                or (selected.st_dev, selected.st_ino) != (initial.st_dev, initial.st_ino)):
            raise ContractViolation("the staged credential changed during publication")
        stage = CredentialFailureStage.CANONICAL_OPEN
        old = os.open(CREDENTIAL_FILE, os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK | _O_CLOEXEC
                      | getattr(os, "O_NOATIME", 0), dir_fd=store_fd)
        try:
            stage = CredentialFailureStage.CANONICAL_CHECK
            old_info = os.fstat(old)
            if not (stat.S_ISREG(old_info.st_mode) and old_info.st_nlink == 1
                    and stat.S_IMODE(old_info.st_mode) == 0o600
                    and old_info.st_uid == owner_uid
                    and 0 <= old_info.st_size <= MAX_CREDENTIAL_BYTES):
                raise ContractViolation("the canonical credential has invalid metadata")
            stage = CredentialFailureStage.COMPARE
            os.lseek(target, 0, os.SEEK_SET)
            same = old_info.st_size == copied
            if same:
                remaining_bytes = copied
                while remaining_bytes:
                    length = min(65536, remaining_bytes)
                    if _read_exact(target, length) != _read_exact(old, length):
                        same = False
                        break
                    remaining_bytes -= length
            stage = CredentialFailureStage.CANONICAL_CHECK
            old_final = os.fstat(old)
            old_selected = os.stat(CREDENTIAL_FILE, dir_fd=store_fd, follow_symlinks=False)
            if (any(getattr(old_final, name) != getattr(old_info, name)
                    for name in unchanged_fields)
                    or (old_selected.st_dev, old_selected.st_ino)
                    != (old_info.st_dev, old_info.st_ino)):
                raise ContractViolation("the canonical credential changed during publication")
            if same:
                changed = False
                stage = CredentialFailureStage.CUSTODY
                check_custody()
                stage = CredentialFailureStage.FILE_SYNC
                os.fsync(old)
                stage = CredentialFailureStage.DIRECTORY_SYNC
                os.fsync(store_fd)
                durable = True
                return CredentialPublication(replaced=False, durable=True, changed=False)
        finally:
            prior_stage = stage
            stage = CredentialFailureStage.CLEANUP
            os.close(old)
            stage = prior_stage
        stage = CredentialFailureStage.FILE_SYNC
        os.fsync(target)
        stage = CredentialFailureStage.CLEANUP
        os.close(target)
        target = -1
        stage = CredentialFailureStage.CUSTODY
        check_custody()
        stage = CredentialFailureStage.REPLACE
        os.replace(temporary, CREDENTIAL_FILE, src_dir_fd=store_fd, dst_dir_fd=store_fd)
        replaced = True
        changed = True
        temporary = None
        stage = CredentialFailureStage.DIRECTORY_SYNC
        os.fsync(store_fd)
        durable = True
        return CredentialPublication(replaced=True, durable=True, changed=True)
    except Exception:
        # The underlying exception may contain a private path or vendor text.
        raise CredentialPublicationError(
            replaced=replaced, stage=stage, durable=durable, changed=changed,
        ) from None
    finally:
        cleanup_error: OSError | None = None
        for fd in (source, target):
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError as exc:
                    cleanup_error = cleanup_error or exc
        if temporary is not None:
            try:
                os.unlink(temporary, dir_fd=store_fd)
            except FileNotFoundError:
                pass
            except OSError as exc:
                cleanup_error = cleanup_error or exc
        if cleanup_error is not None:
            raise CredentialPublicationError(
                replaced=replaced, stage=CredentialFailureStage.CLEANUP,
                durable=durable, changed=changed,
            ) from None
