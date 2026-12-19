"""Single-use approval for the credential-free rehearsal in a trusted local directory."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from constructicon.substrate.git.review_custody import _sync_directory
from examples.change_review_commit import ReviewSubject, subject_digest


def _utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("review_approval_naive_time")
    return value.astimezone(UTC)


def _instruction_digest(instruction: str) -> str:
    return hashlib.sha256(instruction.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class OfflineApproval:
    """Local fixture only. Its checkout-specific digest is unsuitable for ADR 0030 issuance."""

    parent: Path
    approval_id: str
    subject_sha256: str
    instruction_sha256: str
    expires_at: datetime
    _claim_pid: int | None = field(init=False, default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[0-9a-f]{32}", self.approval_id):
            raise ValueError("review_approval_invalid_id")
        if not self.parent.is_dir() or self.parent != self.parent.resolve(strict=True):
            raise ValueError("review_approval_invalid_parent")

    @property
    def directory(self) -> Path:
        return self.parent / f"approval-{self.approval_id}"

    def _record(self) -> bytes:
        return (f"source-review-rehearsal/1\n{self.approval_id}\n{self.subject_sha256}\n"
                f"{self.instruction_sha256}\n{_utc(self.expires_at).isoformat()}\n").encode("ascii")

    @classmethod
    def issue(cls, parent: Path, subject: ReviewSubject, instruction: str, *,
              expires_at: datetime) -> Self:
        approval = cls(parent, secrets.token_hex(16), subject_digest(subject),
                       _instruction_digest(instruction), _utc(expires_at))
        approval.directory.mkdir(mode=0o700)
        _sync_directory(parent)
        approval._write_once("issued", approval._record())
        return approval

    def _write_once(self, name: str, data: bytes = b"") -> None:
        fd = os.open(self.directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        _sync_directory(self.directory)

    def _require_record(self) -> None:
        record = self._record()
        try:
            with (self.directory / "issued").open("rb") as stream:
                if stream.read(len(record) + 1) != record:
                    raise ValueError("review_approval_invalid_record")
        except OSError as exc:
            raise ValueError("review_approval_unavailable") from exc

    def _require_active(self, subject: ReviewSubject, instruction: str, now: datetime) -> None:
        self._require_record()
        self._require_not_revoked()
        if _utc(now) >= self.expires_at:
            raise ValueError("review_approval_expired")
        if subject_digest(subject) != self.subject_sha256:
            raise ValueError("review_approval_subject_mismatch")
        if _instruction_digest(instruction) != self.instruction_sha256:
            raise ValueError("review_approval_instruction_mismatch")

    def _require_not_revoked(self) -> None:
        if (self.directory / "revoked").exists():
            raise ValueError("review_approval_revoked")

    def _spend(self, name: str) -> None:
        try:
            self._write_once(name)
        except FileExistsError as exc:
            raise ValueError("review_approval_already_spent") from exc
        self._require_not_revoked()

    def claim(self, subject: ReviewSubject, instruction: str, now: datetime) -> None:
        """Check and spend the approval before any guest preparation."""
        self._require_active(subject, instruction, now)
        self._spend("claimed")
        object.__setattr__(self, "_claim_pid", os.getpid())

    def require_review(self, subject: ReviewSubject, instruction: str, now: datetime) -> None:
        """Recheck the prepared subject and spend its one review."""
        if self._claim_pid != os.getpid():
            raise ValueError("review_approval_no_local_claim")
        self._require_active(subject, instruction, now)
        self._spend("reviewed")

    def revoke(self) -> None:
        self._require_record()
        try:
            self._write_once("revoked")
        except FileExistsError:
            _sync_directory(self.directory)
