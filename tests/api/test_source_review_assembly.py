"""Exercise the installed source assembly through the real host and provider."""

import hashlib
from dataclasses import replace
from types import SimpleNamespace

import pytest

from constructicon.api import source_review_assembly as assembly
from constructicon.api._claude_read_fixture import MATERIALIZATION_LIMITS
from constructicon.api.claude_qualification import WORKSPACE_CAPABILITY, fixed_grants
from constructicon.core.address import GitSha
from constructicon.core.errors import ContractViolation
from constructicon.core.grants import Posture
from constructicon.substrate.executors import claude_host, claude_provider
from constructicon.substrate.executors.claude_native import ClaudeNativeRecipe
from constructicon.substrate.executors.claude_read_worker import READ_WORKER_LIMITS
from constructicon.substrate.executors.linux import LinuxLaunchProfile
from constructicon.substrate.git.review_document import expected_review_objects, prepare_document
from tests.substrate.test_claude_host import case as case
from tests.substrate.test_claude_host import seal


@pytest.fixture
def prepared(tmp_path, case):
    config, record, evidence = case
    store = seal(record, evidence)
    host = claude_host.ClaudeHostSession(
        configuration=tmp_path / "launch-config.json",
        configuration_sha256=config.configuration_sha256,
        store_root=tmp_path / "store",
        store_key="test-store",
        sealed=tmp_path / "sealed.json",
        qualification=evidence,
        acquisition_root=tmp_path / "other-acquisitions",
    )
    document = b"fixture"
    commit = GitSha(expected_review_objects(document)[1])
    custody = prepare_document(
        document, tmp_path, size=len(document),
        sha256=hashlib.sha256(document).hexdigest(), commit=commit,
    )
    return host, config, store, custody, commit


async def test_assemble_uses_sealed_read_host_and_registered_workspace(prepared, monkeypatch):
    host, config, store, custody, commit = prepared
    monkeypatch.setattr(assembly, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(claude_host, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(claude_host, "os", SimpleNamespace(getuid=lambda: 1001))
    # Unit-test custody uses a synthetic sealed identity and a pytest-managed
    # long directory. Startup evidence and both launch recipes are real.
    monkeypatch.setattr(claude_provider, "MAX_SOCKET_PATH_BYTES", 4096)

    def sealed_file(path, uid):
        assert (path, uid) == (host.sealed, 1001)
        return store

    monkeypatch.setattr(claude_host, "_sealed_file", sealed_file)
    config.vendor_tree.mkdir()
    (config.vendor_tree / "claude").write_bytes(b"offline fixture")
    provider = assembly.assemble_source_review(host, custody, commit)
    rebuilt = assembly.assemble_source_review(host, custody, commit)
    assert rebuilt.identity.revision == provider.identity.revision
    handle = claude_provider.ClaudeOperatorHandle(rebuilt, None, None, None)
    with pytest.raises(ContractViolation, match="source review dispatch requires"):
        await handle.materialize()
    assert not handle.entered
    workspace = provider.workspace_provider

    assert provider.qualification is None
    assert provider.identity.adapter_revision == claude_provider.SOURCE_REVIEW_ADAPTER_REVISION
    assert not provider.authorizes_admission(
        source_graph_hash=provider.identity.revision, capability_id="claude-operator",
    )
    assert provider.recipe is ClaudeNativeRecipe.STREAM_JSON
    assert provider.worker_launcher.effective_profile is LinuxLaunchProfile.CLAUDE_BOOTSTRAP
    assert provider.worker_launcher.limits == READ_WORKER_LIMITS
    assert workspace.launcher == replace(provider.worker_launcher, limits=MATERIALIZATION_LIMITS)
    assert provider.workspace_capability_id == workspace.provider_id == WORKSPACE_CAPABILITY
    assert provider.expected_base == workspace.authority.resolve_ref(workspace.target_ref) == commit
    assert provider.acquisition_root == custody.executor_root
    assert workspace.verify_source_review_window(executor_root=provider.acquisition_root) == (
        custody.window_id
    )
    assert provider.binding_store.root == host.store_root
    assert fixed_grants(provider).posture is Posture.READ


def test_assemble_refuses_unreviewed_configuration_before_git_authority(prepared, monkeypatch):
    host, _, _, custody, commit = prepared
    monkeypatch.setattr(assembly, "sys", SimpleNamespace(platform="linux"))
    with pytest.raises(ValueError, match="differs from reviewed bytes"):
        unreviewed_host = replace(host, configuration_sha256="0" * 64)
        assembly.assemble_source_review(unreviewed_host, custody, commit)
    assert not (custody.directory / "legacy").exists()


def test_assemble_refuses_unregistered_workspace_before_git_authority(prepared, monkeypatch):
    host, _, _, custody, commit = prepared
    monkeypatch.setattr(assembly, "sys", SimpleNamespace(platform="linux"))
    custody.workspace_root.rename(custody.directory / "moved")
    custody.workspace_root.mkdir()
    with pytest.raises(ContractViolation):
        assembly.assemble_source_review(host, custody, commit)
    assert not (custody.directory / "legacy").exists()
