"""Approval interleavings for credential-free source review."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from examples import source_review_approval
from examples.change_review_commit import COMPACT_DERIVATION, ReviewSubject
from examples.source_review_approval import OfflineApproval

from constructicon.core.envelope import GitRef

NOW = datetime(2026, 1, 1, tzinfo=UTC)
EXPIRY = NOW + timedelta(minutes=1)
INSTRUCTION = "Read review.txt once."


@pytest.fixture
def subject(tmp_path):
    repository = str(tmp_path / "source")
    return ReviewSubject(
        derivation=COMPACT_DERIVATION,
        before_ref=GitRef(repository=repository, commit="1" * 40, paths=("fixture.py",)),
        after_ref=GitRef(repository=repository, commit="2" * 40, paths=("fixture.py",)),
        before_blob="3" * 40,
        after_blob="4" * 40,
        before_mode="100644",
        after_mode="100644",
        document_bytes=123,
        document_sha256="5" * 64,
        review_commit="6" * 40,
        review_tree="7" * 40,
    )


def test_exact_subject_and_instruction_required_at_both_checkpoints(tmp_path, subject):
    approval = OfflineApproval.issue(tmp_path, subject, INSTRUCTION, expires_at=EXPIRY)
    sibling = subject.model_copy(update={
        "before_ref": subject.before_ref.model_copy(update={"paths": ("sibling.py",)}),
        "after_ref": subject.after_ref.model_copy(update={"paths": ("sibling.py",)}),
    })
    assert sibling.document_sha256 == subject.document_sha256
    assert sibling.review_commit == subject.review_commit
    for checkpoint in (approval.claim, approval.require_review):
        with pytest.raises(ValueError, match="review_approval_subject_mismatch"):
            checkpoint(sibling, INSTRUCTION, NOW)
        with pytest.raises(ValueError, match="review_approval_instruction_mismatch"):
            checkpoint(subject, INSTRUCTION + " ", NOW)
        checkpoint(subject, INSTRUCTION, NOW)
        with pytest.raises(ValueError, match="review_approval_already_spent"):
            checkpoint(subject, INSTRUCTION, NOW)


@pytest.mark.parametrize("checkpoint", ["claim", "require_review"])
@pytest.mark.parametrize("reason", ["expired", "revoked"])
def test_expiry_and_revocation_checked_at_each_checkpoint(tmp_path, subject, checkpoint, reason):
    approval = OfflineApproval.issue(tmp_path, subject, INSTRUCTION, expires_at=EXPIRY)
    if checkpoint == "require_review":
        approval.claim(subject, INSTRUCTION, NOW)
    if reason == "revoked":
        replace(approval).revoke()
        approval.revoke()
    now = EXPIRY if reason == "expired" else NOW
    with pytest.raises(ValueError, match=f"review_approval_{reason}"):
        getattr(approval, checkpoint)(subject, INSTRUCTION, now)
    marker = "claimed" if checkpoint == "claim" else "reviewed"
    assert not (approval.directory / marker).exists()


@pytest.mark.parametrize("checkpoint", ["claim", "require_review"])
def test_interruption_after_spending_checkpoint_fails_closed(
    tmp_path, subject, monkeypatch, checkpoint,
):
    approval = OfflineApproval.issue(tmp_path, subject, INSTRUCTION, expires_at=EXPIRY)
    if checkpoint == "require_review":
        approval.claim(subject, INSTRUCTION, NOW)

    def interrupt(path):
        assert path == approval.directory
        raise RuntimeError("simulated interruption before checkpoint return")

    with monkeypatch.context() as patch:
        patch.setattr(source_review_approval, "_sync_directory", interrupt)
        with pytest.raises(RuntimeError, match="simulated interruption"):
            getattr(approval, checkpoint)(subject, INSTRUCTION, NOW)
    reopened = replace(approval)
    marker = "claimed" if checkpoint == "claim" else "reviewed"
    assert (reopened.directory / marker).is_file()
    with pytest.raises(ValueError, match="review_approval_already_spent"):
        reopened.claim(subject, INSTRUCTION, NOW)
    with pytest.raises(ValueError, match="review_approval_no_local_claim"):
        reopened.require_review(subject, INSTRUCTION, NOW)
    refusal = "no_local_claim" if checkpoint == "claim" else "already_spent"
    with pytest.raises(ValueError, match=f"review_approval_{refusal}"):
        approval.require_review(subject, INSTRUCTION, NOW)


def test_only_one_claim_can_pass_concurrently(tmp_path, subject):
    approval = OfflineApproval.issue(tmp_path, subject, INSTRUCTION, expires_at=EXPIRY)
    contenders = Barrier(2)

    def claim(candidate):
        contenders.wait(timeout=5)
        try:
            candidate.claim(subject, INSTRUCTION, NOW)
        except ValueError as exc:
            return str(exc)
        return "accepted"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(claim, [approval, replace(approval)]))
    assert sorted(results) == ["accepted", "review_approval_already_spent"]
