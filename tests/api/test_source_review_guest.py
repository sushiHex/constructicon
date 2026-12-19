"""Check the offline guest boundary independently of the scripted exchange."""

import hashlib
import os
from datetime import UTC, datetime, timedelta

import pytest

from constructicon.api import source_review_guest as guest
from constructicon.api.change_review_source import SourceReviewInput
from constructicon.core.address import RunId
from constructicon.core.errors import ContractViolation
from constructicon.substrate.git.review_document import expected_review_objects
from tests.substrate.source_review_fixture import assemble_source_review
from tests.substrate.test_claude_provider import assembled as assembled
from tests.substrate.test_claude_provider import provider as provider

DOCUMENT = b"review document/2\nbefore-bytes 1\nafter-bytes 1\n1\n--- AFTER ---\n2"
REQUEST = SourceReviewInput(
    review_commit=expected_review_objects(DOCUMENT)[1],
    document_bytes=len(DOCUMENT), document_sha256=hashlib.sha256(DOCUMENT).hexdigest(),
)


def staged(parent):
    directory = parent / "transfer"
    directory.mkdir(mode=0o700)
    leaf = directory / "review.txt"
    leaf.write_bytes(DOCUMENT)
    leaf.chmod(0o600)
    return directory, leaf


@pytest.mark.parametrize("fault", ["extra", "link", "truncated", "altered", "mode"])
def test_receiver_refuses_before_creating_custody(tmp_path, fault):
    directory, leaf = staged(tmp_path)
    if fault == "extra":
        (directory / "other").touch()
    elif fault == "link":
        os.link(leaf, tmp_path / "alias")
    elif fault == "mode":
        if os.name != "posix":
            pytest.skip("POSIX permissions")
        leaf.chmod(0o644)
    else:
        leaf.write_bytes(DOCUMENT[:-1] + (b"3" if fault == "altered" else b""))
    with pytest.raises((ContractViolation, ValueError), match=r"stag|mismatch"):
        guest.prepare_staged(directory, REQUEST, tmp_path)
    assert not list(tmp_path.glob("*/git")) and leaf.exists()


@pytest.mark.parametrize("fault", [
    "authorization_id", "revision", "not_after", "journal", "attempt_record", "withdrawn",
])
async def test_source_review_guest_pins_and_withdrawal(assembled, tmp_path, fault):
    directory, leaf = staged(tmp_path)
    custody = guest.prepare_staged(directory, REQUEST, tmp_path)
    assert not leaf.exists()

    def assemble(window, commit):
        return assemble_source_review(assembled, window, commit, scripted=True)[0]

    route = guest.qualify_source(custody, REQUEST, assemble)
    assert route.request == REQUEST and route.request is not REQUEST
    expires = datetime.now(UTC) + timedelta(minutes=10)
    bound = {"approval_id": "offline", "expires_at": expires}
    permit = guest.rehearsal_permit(route, **bound)
    assert permit.revision == route.provider.identity.revision
    assert permit.not_after == expires - timedelta(seconds=permit.grants.timeout_s)
    if fault != "withdrawn":
        altered = permit.model_copy(update={fault: expires if fault == "not_after" else "other"})
        with pytest.raises(ContractViolation, match="incoherent"):
            await guest.run_qualified(route, altered, **bound)
        assert (custody.directory / "withdrawn").is_file()
    guest.withdraw_source(custody)
    guest.withdraw_source(custody)
    with pytest.raises(ContractViolation, match="withdrawn"):
        await guest.run_qualified(route, permit, **bound)
    assert not (custody.directory / "review.sqlite").exists()
    assert not (custody.directory / "intent.json").exists()
    assert not assembled.state.probes and not assembled.state.exchanges


async def test_cleanup_requires_durable_cancellation(system):
    with pytest.raises(ContractViolation, match="cancellation was not recorded"):
        await system._recover_cancelled_attempt(RunId("run-absent"), expected_event_seq=1)
