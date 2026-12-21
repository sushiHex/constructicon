"""Qualification can share startup evidence but must bind the derived review commit."""

from argparse import Namespace
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest
from examples.change_review_commit import _derive
from examples.source_review_consumer import _request

from constructicon.api import _claude_read_fixture as fixture
from constructicon.api import change_review_source as source
from constructicon.api import claude_qualification as fixed
from constructicon.api import source_review_assembly, source_review_guest
from constructicon.core.errors import ContractViolation
from constructicon.core.manifest import source_graph_hash_for
from constructicon.substrate.executors import claude_host, claude_provider
from constructicon.substrate.executors.linux import LinuxLauncher
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.api.test_source_review_assembly import prepared as prepared
from tests.e2e.test_change_review_commit import _repo
from tests.substrate.test_claude_host import case as case


async def test_fixed_and_source_qualification_share_startup_but_bind_different_commits(
    prepared, tmp_path, monkeypatch,
):
    host, config, store, _, _ = prepared
    # Use synthetic startup evidence and substitute portable custody metadata.
    # The real host factory checks the seal, recipe, configuration and Git base.
    monkeypatch.setattr(claude_host, "_sealed_file", lambda path, uid: store)
    monkeypatch.setattr(claude_host, "os", SimpleNamespace(getuid=lambda: 1001))
    monkeypatch.setattr(claude_host, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(source_review_assembly, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(claude_provider, "MAX_SOCKET_PATH_BYTES", 4096)
    config.vendor_tree.mkdir()
    (config.vendor_tree / "claude").write_bytes(b"offline fixture")

    async def unexpected_launch(*args, **kwargs):
        pytest.fail("offline qualification reached Linux launch")

    monkeypatch.setattr(LinuxLauncher, "probe", unexpected_launch)
    monkeypatch.setattr(LinuxLauncher, "_launch_owned", unexpected_launch)
    monkeypatch.setattr(fixture, "_service_owner", lambda info: None)
    monkeypatch.setattr(fixture, "_ancestor_owner", lambda info: None)
    root = tmp_path / "fixed-fixture"
    fixture.prepare_fixture(root)
    options = Namespace(
        **asdict(host), launch_config=host.configuration,
        launch_config_sha256=host.configuration_sha256, fixture=root,
        authorization_id="fixed-fixture", actor="static:test", key="fixed-fixture",
        journal=tmp_path / "fixed.sqlite", attempt_record=tmp_path / "fixed-attempt.json", hours=1,
    )
    authorization = fixed.mint(options)
    fixed_provider = fixed.assemble(options, authorization)
    assert fixed.require_coherent(fixed_provider) == authorization

    path = "change.py"
    repository, (before, *afters) = _repo(tmp_path / "subjects", *(
        {path: ("100644", f"value = {value}\n".encode())} for value in range(3)
    ))
    assemble = partial(source_review_assembly.assemble_source_review, host)
    staging = tmp_path / "staging"
    staging.mkdir(mode=0o700)
    routes = []
    for after in afters:
        subject, document = _derive(repository, before, after, path, framing="v2")
        request = _request(subject)
        leaf = staging / "review.txt"
        leaf.write_bytes(document)
        leaf.chmod(0o600)
        custody = source_review_guest.prepare_staged(staging, request, tmp_path)
        route = source_review_guest.qualify_source(custody, request, assemble)
        assert route.request == request and route.request is not request
        assert route.provider.expected_base == request.review_commit != fixture.BASE
        routes.append(route)
    first, second = routes

    provider = first.provider
    assert provider.identity.store == fixed_provider.identity.store
    assert fixed.fixed_grants(provider) == fixed.fixed_grants(fixed_provider)
    assert provider.identity.revision != authorization.revision

    # Match the actual source provider's revision so coherence reaches its
    # fixture checks even when given the routine's fixed graph and scope.
    rebound = authorization.model_copy(update={"revision": provider.identity.revision})
    candidate = claude_host.operator_provider(
        replace(host, acquisition_root=first.custody.executor_root),
        workspace=provider.workspace_provider,
        workspace_capability_id=provider.workspace_capability_id,
        workspace_revision=provider.workspace_revision, expected_base=provider.expected_base,
        worker_launcher=provider.worker_launcher, authorization=rebound,
    )
    with pytest.raises(ContractViolation, match="does not name this exact Claude READ"):
        await fixed.qualify(candidate)
    assert not options.journal.exists() and not options.attempt_record.exists()

    assert first.request.document_bytes == second.request.document_bytes
    assert first.request.review_commit != second.request.review_commit
    assert fixed.fixed_grants(first.provider) == fixed.fixed_grants(second.provider)
    wrong_digest = first.request.model_copy(update={
        "document_sha256": second.request.document_sha256,
    })
    with pytest.raises(ContractViolation, match="source review observation mismatch"):
        source_review_guest.qualify_source(first.custody, wrong_digest, assemble)

    expires_at = datetime.now(UTC) + timedelta(minutes=10)
    approval = {"approval_id": "offline-fixture", "expires_at": expires_at}
    permit = source_review_guest.rehearsal_permit(first, **approval)
    other = source_review_guest.rehearsal_permit(second, **approval)
    assert permit.scope == other.scope == source.SCOPE
    assert permit.revision == first.provider.identity.revision != other.revision
    assert other.revision == second.provider.identity.revision
    assert permit.run_id != other.run_id
    assert permit.grants is not None
    assert permit.source_graph_hash == other.source_graph_hash == source_graph_hash_for(
        source.source_graph(permit.grants),
    )
    graph_binding = {
        "source_graph_hash": other.source_graph_hash, "capability_id": other.capability_id,
    }
    assert permit.admits(**graph_binding, revision=permit.revision)
    assert not permit.admits(**graph_binding, revision=other.revision)
    assert permit.not_after == expires_at - timedelta(seconds=permit.grants.timeout_s)

    with pytest.raises(ContractViolation, match="incoherent source review permit"):
        await source_review_guest.run_qualified(second, permit, **approval)
    assert not Path(other.journal).exists()
    assert not (second.custody.directory / "intent.json").exists()

    with pytest.raises(ContractViolation, match="executor_unavailable"):
        await source_review_guest.run_qualified(first, permit, **approval)
    assert (first.custody.directory / "intent.json").is_file()
    assert (first.custody.directory / "withdrawn").is_file()
    assert permit.attempt_record is not None and not Path(permit.attempt_record).exists()
    assert SqliteJournal(Path(permit.journal)).run_record(permit.run_id) is None
    assert not list(first.custody.executor_root.iterdir())
    assert not list(first.custody.workspace_root.iterdir())
