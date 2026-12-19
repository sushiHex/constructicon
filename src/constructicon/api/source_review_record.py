"""Canonical ADR 0030 §5 issuance records for offline source review."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from pydantic import ValidationError

from constructicon.api.change_review_source import ACTOR_ID, GRAPH, SCOPE
from constructicon.api.claude_qualification import CAPABILITY
from constructicon.core.grants import EffectiveGrants, Posture
from constructicon.substrate.executors.claude_host import READ_SECONDS
from constructicon.substrate.executors.claude_provider import READ_CATALOG
from constructicon.substrate.git.review_document import DOCUMENT_MAX_BYTES

SOURCE_REVIEW_ELIGIBILITY = (
    "this repository; intentionally published revisions; confirmed by the owner"
)
SOURCE_REVIEW_EXPOSURE = (
    "subscription; backend requests unknown; no enforced monetary ceiling; "
    "named file revisions, up to 65,536 bytes, are transferred into protected guest custody "
    "before the second check and can remain there when no dispatch follows; "
    "the revisions are sent to the vendor and may be sent more than once; "
    "the operator's login store is bound; the receiving vendor account is not verified "
    "by this system"
)
RECORD_LIMIT = 8192
SELECTION_FIELDS = frozenset({
    "controller", "runtime", "source_graph", "component", "guard", "capability",
    "actor", "scope", "grants", "host_key_alias", "review_commit", "document_sha256",
    "document_bytes", "instruction_sha256", "before", "after", "path",
})
_FIXED = {
    "schema_version": 1, "consumer": GRAPH, "capability": CAPABILITY,
    "actor": ACTOR_ID, "scope": SCOPE.render(), "max_runs": 1,
    "eligibility": SOURCE_REVIEW_ELIGIBILITY, "exposure": SOURCE_REVIEW_EXPOSURE,
}
_FIELDS = SELECTION_FIELDS | _FIXED.keys() | {"not_after"}
_FORBIDDEN = ("boot", "candidate", "generation", "operator_binding_digest", "provider_revision",
              "target")
_PATTERNS = {
    **dict.fromkeys(("controller", "review_commit", "before", "after"), r"[0-9a-f]{40}"),
    **dict.fromkeys(("runtime", "source_graph", "component", "guard"), r"sha256:[0-9a-f]{64}"),
    **dict.fromkeys(("document_sha256", "instruction_sha256"), r"[0-9a-f]{64}"),
    "host_key_alias": r"[A-Za-z0-9][A-Za-z0-9_.-]{0,252}",
}


def _refuse(name: str) -> ValueError:
    return ValueError("source-review-approval-" + name)


def _canonical(record: dict[str, Any]) -> bytes:
    try:
        return (json.dumps(record, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    except (ValueError, TypeError, RecursionError):
        raise _refuse("shape") from None


def _fields(record: dict[str, Any], expected: set[str] | frozenset[str]) -> None:
    for key in _FORBIDDEN:
        if key in record:
            raise _refuse("forbidden-" + key)
    if record.keys() - expected:
        raise _refuse("unknown-key")
    if missing := sorted(expected - record.keys()):
        raise _refuse("missing-" + missing[0])


def _grants(value: Any) -> None:
    try:
        grants = EffectiveGrants.model_validate(value)
    except ValidationError:
        raise _refuse("grants") from None
    if (
        _canonical(grants.model_dump(mode="json")) != _canonical(value)
        or grants.posture is not Posture.READ
        or grants.model_selection.kind != "explicit"
        or not grants.model_selection.model
        or grants.allowed_tools != READ_CATALOG
        or grants.env_allowlist != ()
        or grants.network != "allow"
        or grants.timeout_s != READ_SECONDS
    ):
        raise _refuse("grants")


def _expiry(record: dict[str, Any]) -> datetime:
    value = record["not_after"]
    if type(value) is not str:
        raise _refuse("not_after")
    try:
        expiry = datetime.fromisoformat(value)
    except ValueError:
        raise _refuse("not_after") from None
    if expiry.utcoffset() != timedelta(0) or expiry.isoformat() != value:
        raise _refuse("not_after")
    return expiry


@dataclass(frozen=True)
class SourceReviewRecord:
    """Checked bytes and their content identity. Owner issuance is external."""

    raw: bytes = field(repr=False)
    sha256: str
    not_after: datetime

    @property
    def record(self) -> dict[str, Any]:
        record: dict[str, Any] = json.loads(self.raw)
        return record

    @classmethod
    def from_mapping(cls, record: dict[str, Any]) -> SourceReviewRecord:
        return cls.from_bytes(_canonical(record))

    @classmethod
    def from_bytes(cls, raw: bytes) -> SourceReviewRecord:
        if type(raw) is not bytes or not 0 < len(raw) <= RECORD_LIMIT:
            raise _refuse("size")
        try:
            record = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            raise _refuse("shape") from None
        if type(record) is not dict:
            raise _refuse("shape")
        _fields(record, _FIELDS)
        if raw != _canonical(record):
            raise _refuse("canonical")
        for key, expected in _FIXED.items():
            if type(record[key]) is not type(expected) or record[key] != expected:
                raise _refuse(key)
        for key, pattern in _PATTERNS.items():
            if type(record[key]) is not str or re.fullmatch(pattern, record[key]) is None:
                raise _refuse(key)
        size = record["document_bytes"]
        if type(size) is not int or not 0 < size <= DOCUMENT_MAX_BYTES:
            raise _refuse("document_bytes")
        # Same relative path format as the derivation in examples/change_review.py.
        path = record["path"]
        if (type(path) is not str or len(path) > 200 or ":" in path or "\\" in path
                or "\0" in path or any(part in {"", ".", ".."} for part in path.split("/"))
                or any(0xD800 <= ord(char) <= 0xDFFF for char in path)):
            raise _refuse("path")
        _grants(record["grants"])
        expiry = _expiry(record)

        return cls(raw, hashlib.sha256(raw).hexdigest(), expiry)


def issue(selected: dict[str, Any], *, not_after: datetime) -> bytes:
    """Build canonical record bytes from the entire reviewed selection."""
    _fields(selected, SELECTION_FIELDS)
    if type(not_after) is not datetime or not_after.utcoffset() != timedelta(0):
        raise _refuse("not_after")
    # Validate selection-provided pins before returning any bytes.
    record = {**_FIXED, **selected, "not_after": not_after.isoformat()}
    return SourceReviewRecord.from_mapping(record).raw
