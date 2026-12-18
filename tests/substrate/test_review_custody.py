"""Retained offline preparation and restart boundaries."""

import pytest

from constructicon.core.errors import ContractViolation
from constructicon.substrate.git.review_custody import SourceReviewCustody


def test_interrupted_preparation_is_visible_and_cannot_be_recovered(tmp_path):
    window = SourceReviewCustody.create(tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == [window.window_id]
    assert not window.authority.exists()
    window.authority.mkdir()
    with pytest.raises(ContractViolation, match="unavailable"):
        SourceReviewCustody.recover(tmp_path, window.window_id)
    (window.directory / "registration").write_bytes(b"[")
    with pytest.raises(ContractViolation, match="mismatch"):
        SourceReviewCustody.recover(tmp_path, window.window_id)
    with pytest.raises(FileExistsError):
        window.bind_authority()
    fresh = SourceReviewCustody.create(tmp_path)
    assert fresh.directory != window.directory and window.authority.exists()


@pytest.mark.parametrize("name", ["authority", "workspace_root", "executor_root"])
def test_recovery_rejects_root_replacement_at_the_same_path(tmp_path, name):
    window = SourceReviewCustody.create(tmp_path)
    window.authority.mkdir()
    window.bind_authority()
    assert SourceReviewCustody.recover(tmp_path, window.window_id) == window
    root = getattr(window, name)
    root.rename(window.directory / "old")
    root.mkdir()
    with pytest.raises(ContractViolation, match="mismatch"):
        SourceReviewCustody.recover(tmp_path, window.window_id)
