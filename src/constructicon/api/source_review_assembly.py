"""Assemble the installed Claude READ source-review route from sealed host inputs."""

from __future__ import annotations

import sys
from dataclasses import replace

from constructicon.api._claude_read_fixture import MATERIALIZATION_LIMITS
from constructicon.api.claude_qualification import WORKSPACE_CAPABILITY
from constructicon.core.address import GitSha
from constructicon.core.errors import ContractViolation
from constructicon.core.grants import Posture
from constructicon.core.identity import digest
from constructicon.substrate.executors.claude_host import ClaudeHostSession, operator_provider
from constructicon.substrate.executors.claude_lane import read_configuration
from constructicon.substrate.executors.claude_provider import (
    SOURCE_REVIEW_ADAPTER_REVISION,
    ClaudeOperatorProvider,
)
from constructicon.substrate.executors.claude_read_worker import READ_WORKER_LIMITS
from constructicon.substrate.executors.linux import LinuxLauncher, LinuxLaunchProfile
from constructicon.substrate.git.authority import GitAuthority
from constructicon.substrate.git.contained import ContainedWorkspaceProvider
from constructicon.substrate.git.review_custody import SourceReviewCustody

WORKSPACE_REVISION = digest("claude-source-review-workspace", 1, SOURCE_REVIEW_ADAPTER_REVISION)


def assemble_source_review(
    host: ClaudeHostSession, custody: SourceReviewCustody, commit: GitSha,
) -> ClaudeOperatorProvider:
    """Bind the fixed READ recipe and a registered source-review workspace."""
    if sys.platform != "linux":
        raise ContractViolation("Claude host assembly requires Linux")
    custody = SourceReviewCustody.recover(custody.parent, custody.window_id)
    configuration = read_configuration(
        host.configuration, expected_sha256=host.configuration_sha256,
    )
    worker = LinuxLauncher(
        runtime_root=configuration.launch_root / "runtime",
        expected_runtime=configuration.runtime_digest,
        bubblewrap=configuration.launch_root / "bwrap",
        policy=configuration.launch_policy,
        expected_policy_sha256=configuration.launch_policy_sha256,
        limits=READ_WORKER_LIMITS,
        launch_profile=LinuxLaunchProfile.CLAUDE_BOOTSTRAP,
    )
    workspace = ContainedWorkspaceProvider(
        GitAuthority(custody.authority, custody.directory / "legacy"),
        root=custody.workspace_root,
        target_ref="refs/heads/review",
        provider_id=WORKSPACE_CAPABILITY,
        posture=Posture.READ,
        launcher=replace(worker, limits=MATERIALIZATION_LIMITS),
        source_review_custody=custody,
    )
    return operator_provider(
        replace(host, acquisition_root=custody.executor_root),
        workspace=workspace,
        workspace_capability_id=WORKSPACE_CAPABILITY,
        workspace_revision=str(WORKSPACE_REVISION),
        expected_base=commit,
        worker_launcher=worker,
    )
