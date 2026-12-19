"""Verify durable and physical closure before releasing a source review reply."""

from __future__ import annotations

import stat

from constructicon.api.claude_qualification import CAPABILITY, EXECUTOR, WORKSPACE
from constructicon.core.address import ExecutionPath, RunId
from constructicon.core.control import RunHead
from constructicon.core.errors import ContractViolation
from constructicon.core.identity import canonical_json
from constructicon.core.manifest import SELF_BINDING, SELF_CAPABILITY, parse_manifest_json
from constructicon.core.run import RunStatus
from constructicon.core.workspace import acquisition_id_for, lease_id_for
from constructicon.substrate.executors.claude_provider import ClaudeOperatorProvider
from constructicon.substrate.git.acquisition import AcquisitionPaths
from constructicon.substrate.git.review_custody import SourceReviewCustody
from constructicon.substrate.journal.sqlite import SqliteJournal


def require_source_review_closure(
    journal: SqliteJournal, run_id: RunId, *, custody: SourceReviewCustody,
    executor: ClaudeOperatorProvider,
) -> None:
    """Require affirmative release of both first-epoch acquisitions in this window."""
    head = journal.run_head(run_id)
    if (head is None or head.record.status is not RunStatus.SUCCEEDED
            or head.event_kind != "RunSucceeded"):
        raise ContractViolation("source review has no successful terminal event")
    _verify_leases(journal, head, custody, executor)


def require_source_review_recovery(
    journal: SqliteJournal, run_id: RunId, *, custody: SourceReviewCustody,
    executor: ClaudeOperatorProvider,
) -> RunHead:
    """Validate the full inventory before cleanup or prove completed cancellation."""
    head = journal.run_head(run_id)
    if head is None or not (
        (head.record.status is RunStatus.RUNNING and head.record.liveness == "lost")
        or (head.record.status is RunStatus.CANCELLED and head.event_kind == "RunCancelled")
    ):
        raise ContractViolation("source review is not abandoned or already cancelled")
    _verify_leases(journal, head, custody, executor)
    return head


def _verify_leases(
    journal: SqliteJournal, head: RunHead, custody: SourceReviewCustody,
    executor: ClaudeOperatorProvider,
) -> None:
    from constructicon.api.change_review_source import SCOPE

    run_id = head.record.run_id
    manifest_hash = head.record.manifest_hash
    raw = journal.load_manifest_json(manifest_hash)
    if raw is None:
        raise ContractViolation("source review has no retained manifest")
    manifest = parse_manifest_json(raw)
    workspace = executor.workspace_provider
    if (workspace.source_review_custody != custody
            or executor.closure.authority is not workspace.authority
            or workspace.verify_source_review_window(executor_root=executor.acquisition_root)
            != custody.window_id):
        raise ContractViolation("source review providers do not share the registered window")

    bindings = {
        (SCOPE, SELF_BINDING, SELF_CAPABILITY, "0"),
        (SCOPE, EXECUTOR, CAPABILITY, executor.identity.revision),
        (SCOPE, WORKSPACE, executor.workspace_capability_id, executor.workspace_revision),
    }
    if len(manifest.capability_bindings) != len(bindings) or {
        (binding.scope, binding.binding, binding.capability_id, binding.revision)
        for binding in manifest.capability_bindings
    } != bindings:
        raise ContractViolation("source review manifest does not bind the expected providers")
    path = ExecutionPath(scope=SCOPE)
    leases = journal.capability_leases(run_id)
    if len(leases) != 2 or {lease.binding_id for lease in leases} != {EXECUTOR, WORKSPACE}:
        raise ContractViolation("source review does not have exactly two expected leases")
    disposition = "released"
    if head.record.status is not RunStatus.SUCCEEDED and journal.checkpoint(run_id, path) is None:
        disposition = "discarded"
    for lease in leases:
        pending = (head.record.status is RunStatus.RUNNING
                   and lease.state == "active" and lease.disposition is None)
        logical = lease_id_for(run_id, path, lease.binding_id)
        acquisition = acquisition_id_for(logical, 1)
        if (lease.run_id != run_id or lease.path != path or lease.lease_id != logical
                or lease.acquisition_epoch != 1 or lease.lifetime != "invocation"
                or (not pending and (lease.state != "closed" or lease.disposition != disposition))):
            raise ContractViolation("source review lease has no expected release")
        reference: dict[str, object] = {
            "schema_version": 2, "acquisition": acquisition, "window": custody.window_id,
        }
        if lease.binding_id == EXECUTOR:
            root = custody.executor_root
            closure = executor.closure
            reference.update(binding=executor.identity.store.operator_binding_digest,
                             revision=executor.identity.revision, run=run_id,
                             path=path, manifest=manifest_hash)
        else:
            root = custody.workspace_root
            closure = workspace.closure
            reference.update(provider=workspace.provider_id, base=executor.expected_base)
        if lease.resource_ref != canonical_json(reference):
            raise ContractViolation("source review lease reference differs from the window")
        paths = AcquisitionPaths(root, acquisition)
        if not pending and not closure.is_closed(paths):
            raise ContractViolation("source review acquisition has no Git closure")
        try:
            if (not stat.S_ISDIR(paths.guard.parent.lstat().st_mode)
                    or not stat.S_ISREG(paths.guard.lstat().st_mode)):
                raise ContractViolation("source review acquisition guard is invalid")
        except OSError as error:
            raise ContractViolation("source review acquisition guard is unavailable") from error
        try:
            namespace = paths.payload.parent
            if (not stat.S_ISDIR(namespace.lstat().st_mode)
                    or any(item != paths.payload for item in namespace.iterdir())
                    or any(item != paths.guard for item in paths.guard.parent.iterdir())):
                raise ContractViolation("unaccounted source review acquisition")
        except OSError as error:
            raise ContractViolation("source review inventory is unreadable") from error
        if pending:
            continue
        try:
            paths.payload.lstat()
        except FileNotFoundError:
            continue
        except OSError as error:
            raise ContractViolation("source review acquisition payload is unreadable") from error
        raise ContractViolation("source review acquisition payload remains")
