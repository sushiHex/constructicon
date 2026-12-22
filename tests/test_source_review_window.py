"""No process before admission. No slot before observed qualification."""

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from scripts.ops import m9_owner_approval
from scripts.ops import source_review_window as window

from constructicon.api import source_review_assembly, source_review_operator
from constructicon.api.source_review_record import SourceReviewRecord, issue
from constructicon.api.source_review_store import DedicatedSourceStore
from constructicon.core.errors import ContractViolation
from constructicon.core.grants import EffectiveGrants
from constructicon.substrate.executors import claude_host, operator_store
from tests.api.test_source_review_record import selected_record
from tests.e2e.test_source_review_rehearsal import AFTER, _subject
from tests.operator_store_world import StoreWorld
from tests.substrate.test_claude_host import case as case
from tests.substrate.test_claude_host import seal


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
            placement=unexpected,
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


async def test_provisioned_only_window_withdraws_before_any_permit(tmp_path, monkeypatch, case):
    """Exercise the planned custody stop with synthetic host and store observations."""
    config, evidence, path = case
    seal(evidence, path)  # Valid startup evidence, but not sealed by generation one.
    world = StoreWorld(tmp_path)
    world.exclusive = True
    world.credential = None
    world.mode = world.conformance = operator_store.UNQUALIFIED_REVISION
    world.write_descriptor(1)
    del world.metadata["active.json"]
    world.install(monkeypatch)

    def forbidden(*args, **kwargs):
        pytest.fail("crossed the credential, permit or delivery boundary")

    monkeypatch.setattr(operator_store, "_open_credential_fd", forbidden)
    monkeypatch.setattr(operator_store, "_create_credential_fd", forbidden)
    monkeypatch.setattr(window, "_claim_slot", forbidden)
    binding = world.binding(world.sealed_for(1))
    parent = tmp_path / "private"
    parent.mkdir(mode=0o700)
    host = claude_host.ClaudeHostSession(
        tmp_path / "launch-config.json", config.configuration_sha256, world.root, world.key,
        tmp_path / "sealed", path, tmp_path / "unused",
    )
    operator = source_review_operator.SourceReviewOperator(host, parent, "boot", "install")
    if os.name == "nt":
        monkeypatch.setattr(m9_owner_approval, "_check_windows_acl", lambda *a, **kw: None)
    for module in (source_review_assembly, claude_host):
        monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(claude_host, "os", SimpleNamespace(getuid=lambda: 1001))
    monkeypatch.setattr(claude_host, "_sealed_file", lambda *_: binding.sealed)
    monkeypatch.setattr(window, "require_source_review_host", lambda **kw: None)
    monkeypatch.setattr(
        source_review_operator, "require_source_review_observation", lambda **kw: None,
    )
    subject = _subject(tmp_path, AFTER)
    selected = window.selection(
        subject, EffectiveGrants.model_validate(selected_record()["grants"]),
        controller="a" * 40, runtime=str(config.runtime_digest), host_key_alias="fixture",
    )
    expiry = datetime.now(UTC) + timedelta(hours=1)
    record = SourceReviewRecord.from_bytes(issue(selected, not_after=expiry))
    record_path = parent / "record"
    record_path.write_bytes(record.raw)
    phases = []

    def transfer(document, request, alias):
        stage = tmp_path / "stage"
        stage.mkdir(mode=0o700)
        leaf = stage / "review.txt"
        leaf.write_bytes(document)
        leaf.chmod(0o600)
        return stage

    async def command(raw, *, staged):
        phases.append(json.loads(raw)["phase"])
        assert phases in (["prepare"], ["prepare", "qualify"])
        return await source_review_operator.source_command(operator, raw, staged=staged)

    refusal = "Claude startup evidence is not sealed by this generation"
    with pytest.raises(ContractViolation, match=refusal):
        await window.run_window(
            subject, parent, record_path=record_path, record_sha256=record.sha256,
            store=DedicatedSourceStore(binding, 1), transfer=transfer, command=command,
            collect=forbidden, placement=forbidden, selected=selected,
            controller=selected["controller"],
            boot=operator.boot, installation=operator.installation,
        )
    assert phases == ["prepare", "qualify"]
    custody, = parent.glob("*/withdrawn")
    assert not list((tmp_path / "stage").iterdir())
    assert not any((custody.parent / name).exists() for name in (
        "review.sqlite", "intent.json", "attempt.json", "reply.json",
    ))
    assert not list(parent.glob("selection-*")) and not (parent / "active").exists()
    assert (parent / ("suspended-" + record.sha256)).is_file()
    receipt = json.loads((parent / ("withdrawal-" + record.sha256)).read_bytes())
    assert receipt["generation_floor"] == 1
    assert world.events.count("lock") == 2 and world.holder is None
    assert not world.credential_opens


def test_source_entry_refuses_crlf_before_activation(tmp_path, monkeypatch):
    from scripts.ops import source_review_entry as entry

    monkeypatch.setattr(entry.commands, "ROOT", tmp_path)
    for name in ("api/change_review_source", "core/control", "core/identity"):
        path = tmp_path / "src" / "constructicon" / (name + ".py")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x = 1\n")
    entry.check_sources()
    path.write_bytes(b"x = 1\r\n")
    with pytest.raises(ValueError, match="requires-lf"):
        entry.check_sources()


def test_source_entry_isolated_help():
    import subprocess
    import sys

    from scripts.ops import source_review_entry as entry

    result = subprocess.run(
        [sys.executable, "-I", "-B", entry.__file__, "--help"],
        check=True, capture_output=True, timeout=30,
    )
    assert b"--dispatch-sha256" in result.stdout and not result.stderr
