"""Offline approval serialization and refusal tests."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any

import pytest

from constructicon.api.change_review_source import ACTOR_ID, SCOPE
from constructicon.api.claude_qualification import CAPABILITY
from constructicon.api.source_review_record import (
    RECORD_LIMIT,
    SourceReviewRecord,
    issue,
)
from constructicon.substrate.executors.claude_host import READ_SECONDS
from constructicon.substrate.executors.claude_provider import READ_CATALOG
from constructicon.substrate.git.review_document import DOCUMENT_MAX_BYTES

EXPIRY = datetime(2030, 1, 1, tzinfo=UTC)


def selected_record() -> dict[str, Any]:
    return {
        "controller": "1" * 40,
        "runtime": "sha256:" + "2" * 64,
        "source_graph": "sha256:" + "3" * 64,
        "component": "sha256:" + "4" * 64,
        "guard": "sha256:" + "5" * 64,
        "capability": CAPABILITY,
        "actor": ACTOR_ID,
        "scope": SCOPE.render(),
        "grants": {
            "posture": "read",
            "model_selection": {"kind": "explicit", "model": "scripted-claude"},
            "effort": None,
            "allowed_tools": list(READ_CATALOG),
            "env_allowlist": [],
            "network": "allow",
            "timeout_s": READ_SECONDS,
        },
        "host_key_alias": "test-guest",
        "review_commit": "6" * 40,
        "document_sha256": "7" * 64,
        "document_bytes": DOCUMENT_MAX_BYTES,
        "instruction_sha256": "8" * 64,
        "before": "9" * 40,
        "after": "a" * 40,
        "path": "src/caf\u00e9.py",
    }


def test_exact_record_round_trip() -> None:
    selection = selected_record()
    raw = issue(selection, not_after=EXPIRY)
    checked = SourceReviewRecord.from_bytes(raw)
    assert checked.sha256 == sha256(raw).hexdigest()
    assert checked.not_after == EXPIRY
    assert selection == {key: checked.record[key] for key in selection}
    assert issue(dict(reversed(list(selection.items()))), not_after=EXPIRY) == raw
    # A different source subject can have identical document and instruction.
    assert issue({**selection, "path": "src/other.py"}, not_after=EXPIRY) != raw


@pytest.mark.parametrize(("field", "value"), [
    ("schema_version", True),
    ("consumer", "change-review-advice"),
    ("capability", "codex-operator"),
    ("actor", "static:another-actor"),
    ("scope", "another/scope"),
    ("grants", {}),
    ("document_bytes", DOCUMENT_MAX_BYTES + 1),
    ("document_bytes", True),
    ("before", "HEAD"),
    ("after", "A" * 40),
    ("review_commit", "short"),
    ("document_sha256", "z" * 64),
    ("instruction_sha256", "sha256:" + "8" * 64),
    ("max_runs", 2),
    ("path", "../escape.py"),
    ("path", "C:\\absolute.py"),
    ("eligibility", "public"),
    ("exposure", "one transmission"),
    ("not_after", "2030-01-01T00:00:00Z"),
    ("not_after", "2030-01-01T01:00:00+01:00"),
])
def test_field_refusal(field: str, value: object) -> None:
    record = SourceReviewRecord.from_bytes(issue(selected_record(), not_after=EXPIRY)).record
    with pytest.raises(ValueError, match=f"source-review-approval-{field}$"):
        SourceReviewRecord.from_mapping({**record, field: value})


def test_closed_selection_and_records() -> None:
    selection = selected_record()
    raw = issue(selection, not_after=EXPIRY)
    with pytest.raises(ValueError, match=r"missing-after$"):
        issue({key: val for key, val in selection.items() if key != "after"}, not_after=EXPIRY)
    with pytest.raises(ValueError, match=r"forbidden-provider_revision$"):
        issue({**selection, "provider_revision": "ephemeral"}, not_after=EXPIRY)
    with pytest.raises(ValueError, match=r"not_after$"):
        issue(selection, not_after=EXPIRY.replace(tzinfo=None))
    with pytest.raises(ValueError, match=r"unknown-key$"):
        SourceReviewRecord.from_mapping({**SourceReviewRecord.from_bytes(raw).record,
                                        "instruction_max_bytes": 8192})
    with pytest.raises(ValueError, match=r"canonical$"):
        SourceReviewRecord.from_bytes(b'{"actor":"duplicate", ' + raw[1:])
    with pytest.raises(ValueError, match=r"canonical$"):
        SourceReviewRecord.from_bytes(raw.rstrip())
    with pytest.raises(ValueError, match=r"size$"):
        SourceReviewRecord.from_bytes(b" " * (RECORD_LIMIT + 1))
    assert issue(selection, not_after=EXPIRY + timedelta(seconds=1)) != raw


def test_grants_must_be_exact_json_read_shape() -> None:
    selection = selected_record()
    for key, value in [("network", "none"), ("timeout_s", str(READ_SECONDS)),
                       ("allowed_tools", ["read_file", "write_file"]), ("implicit", True)]:
        grants = {**selection["grants"], key: value}
        with pytest.raises(ValueError, match=r"grants$"):
            issue({**selection, "grants": grants}, not_after=EXPIRY)
