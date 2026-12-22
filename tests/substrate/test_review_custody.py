"""Retained offline preparation and restart boundaries."""

import asyncio
import hashlib
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from examples.change_review_commit import expected_review_objects
from examples.source_review_rehearsal import _prepare, leased_window

from constructicon.core.errors import ContractViolation
from constructicon.core.grants import Posture
from constructicon.core.manifest import CapabilityLease
from constructicon.core.workspace import StaleAcquisition, acquisition_id_for
from constructicon.substrate.executors import claude_provider as native
from constructicon.substrate.executors.linux import ProcessLimits
from constructicon.substrate.git.acquisition import AcquisitionPaths
from constructicon.substrate.git.authority import GitAuthority
from constructicon.substrate.git.contained import ContainedWorkspaceProvider
from constructicon.substrate.git.review_custody import SourceReviewCustody
from tests.substrate.source_review_fixture import placed_for_reservation, reservation_permit
from tests.substrate.test_claude_provider import ClaudeAuthMode
from tests.substrate.test_contained_workspace import context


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


@pytest.mark.skipif(os.name != "posix", reason="POSIX ownership and mode")
def test_custody_rechecks_parent_permissions(tmp_path, monkeypatch):
    window = SourceReviewCustody.create(tmp_path)
    window.authority.mkdir()
    window.bind_authority()
    original_mode = tmp_path.stat().st_mode & 0o777
    tmp_path.chmod(original_mode | 0o020)
    try:
        with pytest.raises(ContractViolation, match="owned and protected"):
            SourceReviewCustody.create(tmp_path)
        with pytest.raises(ContractViolation, match="owned and protected"):
            window.verify(authority=window.authority, workspace_root=window.workspace_root,
                          executor_root=window.executor_root)
    finally:
        tmp_path.chmod(original_mode)
    monkeypatch.setattr(os, "geteuid", lambda: tmp_path.stat().st_uid + 1)
    with pytest.raises(ContractViolation, match="owned and protected"):
        SourceReviewCustody.recover(tmp_path, window.window_id)


def test_custody_rejects_noncanonical_parent(tmp_path):
    protected = tmp_path / "protected"
    protected.mkdir()
    with pytest.raises(ContractViolation, match="canonical"):
        SourceReviewCustody.create(protected / "..")


_DOCUMENT = b"review document/2\nbefore-bytes 1\nafter-bytes 1\n1\n--- AFTER ---\n2"


def _restart(window):
    from tests.substrate.test_claude_provider import _fixture_recipe

    workspace = ContainedWorkspaceProvider(
        GitAuthority(window.authority, window.directory / "legacy"),
        root=window.workspace_root, target_ref="refs/heads/review", provider_id="test-review",
        posture=Posture.READ, launcher=SimpleNamespace(limits=ProcessLimits()),
        source_review_custody=window,
    )
    (commit, launcher, worker, policy, store, profile, identity,
     grants, base, authorization) = _fixture_recipe(workspace, window.directory)
    # No sockets or credential operations in this fixture.
    native.MAX_SOCKET_PATH_BYTES = 4096
    authorization = reservation_permit(authorization, window, identity.revision)
    executor = native.ClaudeOperatorProvider(
        source_authorization=native.source_permit_path(window),
        launcher=launcher, worker_launcher=worker, profile=profile, identity=identity,
        binding_store=SimpleNamespace(root=window.directory / "binding", sealed=store),
        closure=workspace.closure, workspace_provider=workspace,
        workspace_capability_id="owned-workspace", workspace_revision="test",
        acquisition_root=window.executor_root, egress=policy,
        mode=ClaudeAuthMode.SUBSCRIPTION, expected_base=commit, qualification=authorization,
    )
    ctx = replace(
        base, run_lease=base.run_lease.model_copy(update={"run_id": authorization.run_id}),
        binding=base.binding.model_copy(update={
            "capability_id": "claude", "revision": identity.revision, "effective_grants": grants,
        }), check_control=lambda: None, source_graph_hash=authorization.source_graph_hash,
    )
    return commit, executor, ctx, replace(ctx, binding=context().binding)


async def _child(mode, parent, window_id, source_id):
    if mode == "partial":
        partial = SourceReviewCustody.create(Path(parent))
        partial.authority.mkdir()
        os._exit(38)
    window = SourceReviewCustody.recover(Path(parent), window_id)
    commit, executor, ctx, ws_ctx = _restart(window)
    if mode == "interrupt":
        with placed_for_reservation(executor):
            async with leased_window(window, commit, executor, ctx, ws_ctx) as snapshot:
                assert (snapshot / "review.txt").read_bytes() == _DOCUMENT
                os._exit(37)

    for name, provider, old, root in (
        ("workspace", executor.workspace_provider, ws_ctx, window.workspace_root),
        ("executor", executor, ctx, window.executor_root),
    ):
        raw = (Path(parent) / source_id / f"{name}.json").read_bytes()
        row = CapabilityLease.model_validate_json(raw)
        stale = StaleAcquisition(lease=row, disposition="discard")
        paths = AcquisitionPaths(root, acquisition_id_for(row.lease_id, row.acquisition_epoch))
        newer = replace(old, run_lease=old.run_lease.model_copy(update={"epoch": 2}))
        if mode == "sibling":
            with pytest.raises(ContractViolation, match="recovery"):
                await provider.reconcile(newer, (stale,))
            assert not provider.closure.is_closed(paths)
            assert not paths.guard.exists()
            continue
        inode = paths.guard.stat().st_ino if paths.guard.exists() else None
        if mode == "recover" or (mode == "resume" and name == "executor"):
            assert paths.payload.is_dir() == (name == "workspace")
            assert not provider.closure.is_closed(paths)
        else:
            assert mode in ("replay", "resume") and inode
            assert not paths.payload.exists()
            assert provider.closure.is_closed(paths)
        result = await provider.reconcile(newer, (stale,))
        assert result.reaped == (row.resource_ref,)
        assert not paths.payload.exists()
        if inode:
            assert paths.guard.stat().st_ino == inode
        assert provider.closure.is_closed(paths)
        with pytest.raises(ContractViolation, match="permanently closed"):
            provider.closure.require_open(paths)
        if mode == "recover" and name == "workspace":
            os._exit(39)


@pytest.mark.skipif(sys.platform != "linux", reason="physical acquisition recovery requires Linux")
def test_fresh_process_reconciles_interrupted_leases_and_retains_closure(tmp_path):
    def prepare():
        return _prepare(
            _DOCUMENT, tmp_path, size=len(_DOCUMENT),
            sha256=hashlib.sha256(_DOCUMENT).hexdigest(),
            commit=expected_review_objects(_DOCUMENT)[1],
        )

    original, sibling = prepare(), prepare()
    for mode, window, expected in (
        ("interrupt", original, 37), ("sibling", sibling, 0),
        ("recover", original, 39), ("resume", original, 0),
        ("replay", original, 0), ("partial", None, 38),
    ):
        result = subprocess.run(
            [sys.executable, "-c",
             "import sys; from tests.substrate.test_review_custody import _run_child; "
             "_run_child(*sys.argv[1:])",
             mode, str(tmp_path), window.window_id if window else "", original.window_id],
            capture_output=True, text=True, check=False, timeout=60,
        )
        assert result.returncode == expected, (mode, result.stdout, result.stderr)
    [partial] = set(tmp_path.iterdir()) - {original.directory, sibling.directory}
    assert (partial / "git").is_dir()
    assert not (partial / "registration").exists()
    with pytest.raises(ContractViolation, match="custody unavailable"):
        SourceReviewCustody.recover(tmp_path, partial.name)


def _run_child(*args):
    asyncio.run(_child(*args))
