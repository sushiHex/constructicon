"""Offline construction of the existing source-review providers."""

from __future__ import annotations

import shutil
from dataclasses import replace

from constructicon.core.grants import Posture
from constructicon.substrate.executors import claude_provider as native
from constructicon.substrate.git import contained
from constructicon.substrate.git.authority import GitAuthority
from constructicon.substrate.git.review_custody import SourceReviewCustody


def assemble_source_review(a, custody, commit, *, moved_vendor=False):
    custody = SourceReviewCustody.recover(custody.parent, custody.window_id)
    authority = GitAuthority(custody.authority, custody.directory / "legacy")
    workspace = contained.ContainedWorkspaceProvider(
        authority, root=custody.workspace_root, target_ref="refs/heads/review",
        provider_id=a.executor.workspace_provider.provider_id, posture=Posture.READ,
        launcher=a.executor.workspace_provider.launcher, source_review_custody=custody,
    )
    launcher = a.executor.launcher
    if moved_vendor:
        tree = custody.directory / "vendor"
        shutil.copytree(launcher.claude.tree, tree)
        launcher = replace(launcher, claude=replace(launcher.claude, tree=tree))
    recipe = {
        "workspace_provider": workspace, "workspace_capability_id": "owned-workspace",
        "workspace_revision": "test", "mode": a.executor.mode,
        "expected_base": commit,
    }
    fields = native.identity_fields(launcher, a.executor.worker_launcher, **recipe)
    identity = a.executor.identity.model_copy(update=fields)
    authorization = a.executor.qualification.model_copy(update={
        "revision": identity.revision, "attempt_record": str(custody.directory / "attempt"),
    })
    executor = native.ClaudeOperatorProvider(**(a.kwargs | recipe | {
        "launcher": launcher, "identity": identity, "qualification": authorization,
        "acquisition_root": custody.executor_root, "closure": workspace.closure,
    }))
    return executor, workspace
