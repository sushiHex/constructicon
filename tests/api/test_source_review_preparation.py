"""Prepare and withdraw an offline source review without starting a host."""

import stat
from pathlib import Path

import pytest

from constructicon.api import source_review_guest as guest
from constructicon.api import source_review_preparation as preparation
from constructicon.core.errors import ContractViolation
from constructicon.substrate.git.review_custody import SourceReviewCustody
from constructicon.substrate.git.review_document import DOCUMENT_NAME, read_review_document
from tests.api.test_source_review_guest import DOCUMENT, REQUEST, staged


@pytest.fixture
def transfer(tmp_path):
    parent = tmp_path / "custody"
    parent.mkdir(mode=0o700)
    directory, _ = staged(tmp_path)
    return parent, directory


def _assert_withdrawn(parent: Path, directory: Path, window_id: str) -> Path:
    custody = SourceReviewCustody.recover(parent, window_id)
    assert list(parent.iterdir()) == [custody.directory]
    assert not list(directory.iterdir())
    assert {path.name for path in custody.directory.iterdir()} == {
        "git", "w", "e", "registration", "withdrawn",
    }
    assert not list(custody.workspace_root.iterdir())
    assert not list(custody.executor_root.iterdir())
    assert read_review_document(custody.authority, REQUEST.review_commit) == DOCUMENT
    marker = custody.directory / "withdrawn"
    assert stat.S_ISREG(marker.lstat().st_mode)
    assert marker.read_bytes() == b""
    return marker


def test_prepare_and_withdraw_returns_the_registered_window(transfer):
    parent, directory = transfer
    window_id = preparation.prepare_and_withdraw(parent, directory, REQUEST)
    _assert_withdrawn(parent, directory, window_id)


def test_interrupted_before_registration_preserves_custody_and_input(transfer, monkeypatch):
    parent, directory = transfer

    def stop(_custody):
        raise InterruptedError("before registration")

    with monkeypatch.context() as patch:
        patch.setattr(SourceReviewCustody, "bind_authority", stop)
        with pytest.raises(InterruptedError, match="before registration"):
            preparation.prepare_and_withdraw(parent, directory, REQUEST)

    window, = parent.iterdir()
    with pytest.raises(ContractViolation, match="custody unavailable"):
        preparation.recover_and_withdraw(parent, window.name, directory, REQUEST)
    with pytest.raises(ContractViolation, match="already exists"):
        preparation.prepare_and_withdraw(parent, directory, REQUEST)
    assert list(parent.iterdir()) == [window]
    assert not (window / "withdrawn").exists()
    assert (directory / DOCUMENT_NAME).read_bytes() == DOCUMENT


def test_recover_and_withdraw_after_interrupted_preparation(transfer, monkeypatch):
    parent, directory = transfer

    def interrupt(recovery_parent, window_id, recovery_stage, request):
        assert recovery_parent == parent
        assert recovery_stage == directory and request == REQUEST
        assert list(parent.iterdir()) == [parent / window_id]
        raise InterruptedError("stopped before withdrawal")

    with monkeypatch.context() as patch:
        patch.setattr(preparation, "recover_and_withdraw", interrupt)
        with pytest.raises(InterruptedError, match="stopped before withdrawal"):
            preparation.prepare_and_withdraw(parent, directory, REQUEST)

    [window] = parent.iterdir()
    assert not list(directory.iterdir())
    assert not (window / "withdrawn").exists()
    registration = (window / "registration").read_bytes()

    retry_parent = directory.parent / "retry"
    retry_parent.mkdir()
    retry_directory, retry_leaf = staged(retry_parent)
    with pytest.raises(ContractViolation, match="source preparation already exists"):
        preparation.prepare_and_withdraw(parent, retry_directory, REQUEST)
    assert retry_leaf.read_bytes() == DOCUMENT
    assert list(parent.iterdir()) == [window]

    preparation.recover_and_withdraw(parent, window.name, directory, REQUEST)
    marker = _assert_withdrawn(parent, directory, window.name)
    original = marker.stat()
    preparation.recover_and_withdraw(parent, window.name, directory, REQUEST)
    replayed = _assert_withdrawn(parent, directory, window.name).stat()
    assert (replayed.st_ino, replayed.st_mtime_ns) == (original.st_ino, original.st_mtime_ns)
    assert (window / "registration").read_bytes() == registration


def test_recovery_withdraws_and_retains_changed_staged_bytes(transfer, monkeypatch):
    parent, directory = transfer

    def interrupt(_directory):
        raise InterruptedError("stopped before staged unlink")

    with monkeypatch.context() as patch:
        patch.setattr(guest, "consume_staged", interrupt)
        with pytest.raises(InterruptedError, match="stopped before staged unlink"):
            preparation.prepare_and_withdraw(parent, directory, REQUEST)

    [window] = parent.iterdir()
    leaf = directory / DOCUMENT_NAME
    assert leaf.read_bytes() == DOCUMENT
    changed = DOCUMENT[:-1] + b"3"
    leaf.write_bytes(changed)

    with pytest.raises(ContractViolation, match="source staging changed during recovery"):
        preparation.recover_and_withdraw(parent, window.name, directory, REQUEST)

    assert leaf.read_bytes() == changed
    assert (window / "withdrawn").read_bytes() == b""


@pytest.mark.parametrize("name", ["review.sqlite", "intent.json", "attempt.json", "reply.json"])
def test_preparation_cannot_close_a_run(transfer, name):
    parent, directory = transfer
    custody = guest.prepare_staged(directory, REQUEST, parent)
    (custody.directory / name).touch()
    with pytest.raises(ContractViolation, match="unexpected source preparation state"):
        preparation.recover_and_withdraw(parent, custody.window_id, directory, REQUEST)
    assert not (custody.directory / "withdrawn").exists()


@pytest.mark.parametrize(("fault", "error"), [
    ("wrong_id", "custody unavailable"),
    ("missing_registration", "custody unavailable"),
    ("invalid_registration", "registration mismatch"),
])
def test_withdraw_requires_the_exact_registered_window(transfer, fault, error):
    parent, directory = transfer
    custody = guest.prepare_staged(directory, REQUEST, parent)
    window_id = custody.window_id
    registration = custody.directory / "registration"
    if fault == "wrong_id":
        window_id = ("1" if window_id.startswith("0") else "0") + window_id[1:]
    elif fault == "missing_registration":
        registration.unlink()
    else:
        registration.write_bytes(b"[")
    expected = {path.name for path in custody.directory.iterdir()}

    with pytest.raises(ContractViolation, match=error):
        preparation.recover_and_withdraw(parent, window_id, directory, REQUEST)

    assert list(parent.iterdir()) == [custody.directory]
    assert {path.name for path in custody.directory.iterdir()} == expected
    assert not (custody.directory / "withdrawn").exists()
