"""No process before admission. No slot before observed qualification."""

import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from scripts.ops import m9_owner_approval
from scripts.ops import source_review_window as window

from constructicon.api.source_review_record import SourceReviewRecord, issue
from constructicon.core.grants import EffectiveGrants
from tests.api.test_source_review_record import selected_record
from tests.e2e.test_source_review_rehearsal import AFTER, _subject


@dataclass
class Store:
    withdrawn: bool = False
    fail: bool = False

    def withdraw(self):
        self.withdrawn = True
        if self.fail:
            raise RuntimeError("withdrawal uncertain")
        return self


@pytest.mark.parametrize("fault", [
    "revoked", "expired", "selection", "busy", "subject", "derivation", "withdrawal",
    "controller", "boot", "installation",
])
async def test_source_window_stops_before_transfer(tmp_path, monkeypatch, fault):
    if os.name == "nt":
        monkeypatch.setattr(m9_owner_approval, "_check_windows_acl", lambda *a, **kw: None)
    parent = tmp_path / "private"
    parent.mkdir(mode=0o700)
    subject = _subject(tmp_path, AFTER)
    selected = window.selection(
        subject, EffectiveGrants.model_validate(selected_record()["grants"]),
        controller="a" * 40, runtime="sha256:" + "b" * 64, host_key_alias="fixture",
    )
    if fault == "subject":
        selected["path"] = "another.py"
    expiry = datetime.now(UTC) + timedelta(hours=-1 if fault == "expired" else 1)
    record = SourceReviewRecord.from_bytes(issue(selected, not_after=expiry))
    path = parent / "record"
    path.write_bytes(record.raw)
    if fault == "revoked":
        (parent / ("revoked-" + record.sha256)).touch()
    if fault == "selection":
        selected["controller"] = "b" * 40
    if fault == "busy":
        (parent / "active").write_bytes(b"another")
    derived = []

    def derive(value):
        assert (parent / ("suspended-" + record.sha256)).exists()
        derived.append(value)
        if fault in {"controller", "boot", "installation"}:
            return b"document"
        raise ValueError("derivation")

    def observe(*, expected_boot, expected_installation):
        assert (expected_boot, expected_installation) == ("boot", "install")
        assert fault in {"boot", "installation"}
        raise ValueError("source-review-observation-" + fault)

    def unexpected(*args):
        pytest.fail("crossed the transport boundary")

    monkeypatch.setattr(window, "_verified_document", derive)
    monkeypatch.setattr(window, "require_source_review_host", observe)
    store = Store(fail=fault == "withdrawal")
    error = {"busy": FileExistsError, "withdrawal": RuntimeError}.get(fault, ValueError)
    with pytest.raises(error, match={
        "busy": "active", "withdrawal": "withdrawal uncertain", "derivation": "derivation",
        "boot": "source-review-observation-boot",
        "installation": "source-review-observation-installation",
    }.get(fault, "approval-" + fault)):
        await window.run_window(
            subject, parent, record_path=path, record_sha256=record.sha256, selected=selected,
            store=store, transfer=unexpected, command=unexpected, collect=unexpected,
            controller=("b" if fault == "controller" else "a") * 40,
            boot="boot", installation="install",
        )
    admitted = fault not in {"revoked", "expired", "selection", "busy"}
    assert store.withdrawn == admitted
    assert derived == ([subject] if admitted and fault != "subject" else [])
    assert (parent / ("suspended-" + record.sha256)).exists() == admitted
    assert not list(parent.glob("selection-*"))
    assert (parent / "active").exists() == (fault in {"busy", "withdrawal"})
    if fault == "busy":
        assert (parent / "active").read_bytes() == b"another"
