"""Offline construction of the existing source-review providers."""

from __future__ import annotations

import shutil
from dataclasses import replace

from constructicon.core.grants import Posture
from constructicon.core.identity import digest
from constructicon.substrate.executors import claude_provider as native
from constructicon.substrate.git import contained
from constructicon.substrate.git.authority import GitAuthority
from constructicon.substrate.git.review_custody import SourceReviewCustody

SCRIPTED_SOURCE_TREE = digest("scripted-source-review", 1, "offline")


def assemble_source_review(
    a, custody, commit, *, moved_vendor=False, scripted=False, workspace_revision="test",
):
    custody = SourceReviewCustody.recover(custody.parent, custody.window_id)
    authority = GitAuthority(custody.authority, custody.directory / "legacy")
    workspace = contained.ContainedWorkspaceProvider(
        authority, root=custody.workspace_root, target_ref="refs/heads/review",
        provider_id=a.executor.workspace_provider.provider_id, posture=Posture.READ,
        launcher=a.executor.workspace_provider.launcher, source_review_custody=custody,
    )
    launcher = a.executor.launcher
    if scripted:
        launcher = replace(
            launcher, claude=replace(launcher.claude, expected_tree=SCRIPTED_SOURCE_TREE),
        )
    if moved_vendor:
        tree = custody.directory / "vendor"
        shutil.copytree(launcher.claude.tree, tree)
        launcher = replace(launcher, claude=replace(launcher.claude, tree=tree))
    recipe = {
        "workspace_provider": workspace,
        "workspace_capability_id": "claude-read-workspace" if scripted else "owned-workspace",
        "workspace_revision": workspace_revision, "mode": a.executor.mode,
        "expected_base": commit,
    }
    fields = native.identity_fields(launcher, a.executor.worker_launcher, **recipe)
    identity = a.executor.identity.model_copy(update=fields)
    authorization = a.executor.qualification.model_copy(update={
        "revision": identity.revision, "authorization_id": "a" * 64,
        "journal": str(custody.directory / "review.sqlite"),
        "attempt_record": str(custody.directory / "attempt.json"),
    })
    executor = native.ClaudeOperatorProvider(**(a.kwargs | recipe | {
        "launcher": launcher, "identity": identity,
        "qualification": None if scripted else authorization,
        "source_authorization": None if scripted else native.source_permit_path(custody),
        "acquisition_root": custody.executor_root, "closure": workspace.closure,
    }))
    return executor, workspace
