"""Run the installed boundary without weakening the provider's dispatch guard."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from constructicon.api import source_review_guest as guest
from constructicon.api import source_review_operator as operator
from constructicon.core.errors import ContractViolation
from constructicon.substrate.git.review_custody import SourceReviewCustody
from tests.api.test_source_review_guest import DOCUMENT, REQUEST, staged
from tests.substrate.source_review_fixture import assemble_source_review
from tests.substrate.test_claude_provider import (
    _allow_scripted_source_peer,
    _reserved_store,
    _simulate_meter,
)
from tests.substrate.test_claude_provider import assembled as assembled
from tests.substrate.test_claude_provider import provider as provider


async def test_source_review_operator_refuses_ambiguous_or_unbounded_commands():
    request = REQUEST.model_dump(mode="json")
    allowed = json.dumps({"phase": "prepare", "request": request}).encode()
    for raw in (
        allowed.replace(b"{", b'{"phase":"prepare",', 1),
        json.dumps({"phase": "prepare", "request": request, "parent": "/secret"}).encode(),
        allowed + b" " * (operator.COMMAND_LIMIT + 1 - len(allowed)),
    ):
        with pytest.raises(ContractViolation, match=r"^invalid source review command( size)?$"):
            await operator.source_command(None, raw)


@pytest.mark.parametrize("fault", ["boot", "revision", "store", "fence", "scripted"])
async def test_source_review_operator(assembled, tmp_path, monkeypatch, fault):
    _reserved_store(assembled, tmp_path, monkeypatch)
    checks = []
    providers = []

    def check(*, expected_boot, expected_installation):
        assert (expected_boot, expected_installation) == ("boot", "install")
        checks.append(True)
        if fault == "boot" and len(checks) == 3:
            raise ValueError("changed boot")

    def assemble(host, custody, commit):
        assert host is assembled
        if providers and fault == "scripted":
            executor = _allow_scripted_source_peer(host, monkeypatch)(custody, commit)
        else:
            executor = assemble_source_review(host, custody, commit, scripted=True)[0]
        providers.append(executor)
        return executor

    monkeypatch.setattr(operator, "require_source_review_observation", check)
    monkeypatch.setattr(operator, "assemble_source_review", assemble)
    phases = operator.SourceReviewOperator(assembled, tmp_path, "boot", "install")
    window = phases.prepare(staged(tmp_path)[0], REQUEST)
    pins = phases.qualify(window, REQUEST)
    revision = pins["provider_revision"]
    assert pins["document_sha256"] == REQUEST.document_sha256
    assert pins["runtime"] == str(providers[0].launcher.expected_runtime)
    custody = SourceReviewCustody.recover(tmp_path, window)
    expires = datetime.now(UTC) + timedelta(minutes=10)
    permit = guest.rehearsal_permit(
        guest.SourceQualification(custody, REQUEST, providers[0]), "offline", expires,
    )
    run = phases.run(
        window, REQUEST, permit, approval_id="offline", expires_at=expires,
        revision="other" if fault == "revision" else revision,
        expected_store="other" if fault == "store" else pins["store_pin"],
    )
    if fault == "scripted":
        _simulate_meter(monkeypatch)
        peer = assembled.state.peer
        peer.read_path = "review.txt"
        peer.reply_text = DOCUMENT.decode()
        peer.result_text = "Changed the value from one to two."
        reply = await run
        assert reply.reply == peer.result_text
        assert reply.usage and reply.usage.output_tokens == 1
        assert assembled.state.native_joined and assembled.state.guards == 0
    else:
        with pytest.raises((ValueError, ContractViolation), match={
            "boot": "changed boot", "revision": "revision changed",
            "store": "store mismatch", "fence": "executor_unavailable",
        }[fault]):
            await run
        assert not assembled.state.probes and not assembled.state.exchanges
    assert len(checks) == 3
    if fault != "boot":
        assert len(providers) == 2 and providers[0] is not providers[1]
    assert (custody.directory / "withdrawn").is_file()
    assert (custody.directory / "intent.json").exists() == (fault in ("fence", "scripted"))
