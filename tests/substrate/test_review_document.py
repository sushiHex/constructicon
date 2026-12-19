"""Offline acceptance and refusal at the installed review-document boundary."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from constructicon.core.errors import ContractViolation
from constructicon.substrate.git import review_document
from constructicon.substrate.git.review_custody import SourceReviewCustody
from constructicon.substrate.git.review_process import git

DOCUMENT = b"review document/2\nbefore-bytes 2\nafter-bytes 2\na\n\n--- AFTER ---\nb\n"


def test_preparation_registers_only_the_verified_review_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = DOCUMENT.ljust(review_document.DOCUMENT_MAX_BYTES, b" ")
    _, commit = review_document.expected_review_objects(document)
    # The authority owns its objects independently of the caller's Git environment.
    monkeypatch.setenv("GIT_OBJECT_DIRECTORY", str(tmp_path / "ambient"))
    custody = review_document.prepare_document(
        document, tmp_path, size=len(document), sha256=hashlib.sha256(document).hexdigest(),
        commit=commit,
    )

    assert SourceReviewCustody.recover(tmp_path, custody.window_id) == custody
    assert git(
        custody.authority, "for-each-ref", "--format=%(refname) %(objectname)", max_stdout=128,
    ) == (
        f"refs/heads/review {commit}\n".encode("ascii")
    )
    assert review_document.read_review_document(custody.authority, commit) == document
    assert not (tmp_path / "ambient").exists()


@pytest.mark.parametrize("mismatch", ["size", "sha256", "commit"])
def test_preparation_refuses_unapproved_bytes_before_creating_custody(
    tmp_path: Path, mismatch: str,
) -> None:
    _, commit = review_document.expected_review_objects(DOCUMENT)
    with pytest.raises(ValueError, match="review_subject_mismatch"):
        review_document.prepare_document(
            DOCUMENT, tmp_path, size=len(DOCUMENT) + (mismatch == "size"),
            sha256="0" * 64 if mismatch == "sha256" else hashlib.sha256(DOCUMENT).hexdigest(),
            commit="0" * 40 if mismatch == "commit" else commit,
        )
    assert list(tmp_path.iterdir()) == []


def test_unequal_readback_has_no_target_ref_or_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, commit = review_document.expected_review_objects(DOCUMENT)
    read = review_document.read_review_document

    def unequal_readback(scratch: Path, revision: str) -> bytes:
        observed = read(scratch, revision)
        assert observed == DOCUMENT
        return b"x" + observed[1:]

    monkeypatch.setattr(review_document, "read_review_document", unequal_readback)
    with pytest.raises(ValueError, match="blob differs"):
        review_document.prepare_document(
            DOCUMENT, tmp_path, size=len(DOCUMENT), sha256=hashlib.sha256(DOCUMENT).hexdigest(),
            commit=commit,
        )

    [partial] = tmp_path.iterdir()
    assert git(partial / "git", "for-each-ref", max_stdout=0) == b""
    with pytest.raises(ContractViolation, match="source review custody unavailable"):
        SourceReviewCustody.recover(tmp_path, partial.name)
