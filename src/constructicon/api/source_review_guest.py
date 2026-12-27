"""Installed source guest. No vendor selection, credential handling or live grant."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePath

from constructicon.api import change_review_source as source
from constructicon.api._control_commands import _CommandExecutor
from constructicon.api.claude_qualification import (
    CAPABILITY,
    EXECUTOR,
    WORKSPACE_CAPABILITY,
    fixed_grants,
    read_system,
)
from constructicon.api.control import ControlPlane
from constructicon.api.qualification import _drive, _require_dedicated
from constructicon.api.source_review_closure import (
    require_source_review_closure,
    require_source_review_recovery,
)
from constructicon.core.address import GitSha, RunId
from constructicon.core.control import (
    ADMIN_SCOPE,
    OPERATE_SCOPE,
    READ_SCOPE,
    AuthenticatedActor,
    CancellationResult,
    DetailChunk,
    RunResultPreviewV3,
)
from constructicon.core.errors import ContractViolation
from constructicon.core.grants import EffectiveGrants
from constructicon.core.identity import Digest
from constructicon.core.manifest import source_graph_hash_for
from constructicon.core.qualification import QualificationAuthorization
from constructicon.core.run import RunStatus
from constructicon.sdk.types import DefinitionBundle
from constructicon.substrate.executors.claude_provider import (
    SOURCE_REVIEW_ADAPTER_REVISION,
    ClaudeOperatorProvider,
)
from constructicon.substrate.git.review_custody import SourceReviewCustody, _sync_directory
from constructicon.substrate.git.review_document import (
    DOCUMENT_NAME,
    prepare_document,
    read_review_document,
    verify_review_objects,
)
from constructicon.substrate.journal.sqlite import SqliteJournal

_ACTOR = AuthenticatedActor(
    actor_id=source.ACTOR_ID, auth_method="static", scopes=frozenset({READ_SCOPE, ADMIN_SCOPE}),
)


def _private_reply(
    control: ControlPlane, run_id: RunId, instruction: str,
) -> source.SourceReviewReply:
    result = control.runs_result(_ACTOR, run_id)
    if not isinstance(result, RunResultPreviewV3) or result.detail is None:
        raise ContractViolation("missing source review detail")
    text, cursor, total = "", None, None
    while True:
        chunk = control.details_read(_ACTOR, result.detail, cursor=cursor, max_bytes=64_000)
        if not isinstance(chunk, DetailChunk) or total not in (None, chunk.total_bytes):
            raise ContractViolation("invalid source review detail")
        text, cursor, total = text + chunk.text, chunk.next_cursor, chunk.total_bytes
        if cursor is None:
            break
    if len(text.encode()) != total:
        raise ContractViolation("incomplete source review detail")
    reply = source.SourceReviewReply.model_validate(json.loads(text)["outputs"][source.REPLY.name])
    if reply.instruction_digest != source.instruction_digest(instruction):
        raise ContractViolation("source review instruction mismatch")
    return reply


def _provider(
    request: source.SourceReviewInput, custody: SourceReviewCustody,
    assemble: Callable[[SourceReviewCustody, GitSha], ClaudeOperatorProvider],
) -> ClaudeOperatorProvider:
    p = assemble(custody, GitSha(request.review_commit))
    workspace = p.workspace_provider
    if (type(p) is not ClaudeOperatorProvider or p.qualification is not None or p.write
            or p.identity.adapter_revision != SOURCE_REVIEW_ADAPTER_REVISION
            or p.workspace_capability_id != WORKSPACE_CAPABILITY
            or p.expected_base != request.review_commit
            or workspace.source_review_custody != custody
            or workspace.target_ref != "refs/heads/review"
            or workspace.verify_source_review_window(executor_root=p.acquisition_root)
            != custody.window_id):
        raise ContractViolation("wrong source review provider")
    return p


async def recover_source_review(
    request: source.SourceReviewInput, parent: Path, window_id: str, *,
    assemble: Callable[[SourceReviewCustody, GitSha], ClaudeOperatorProvider],
) -> RunStatus:
    """Clean up a lost offline run. Never issue a permit, resume delivery or start a host."""
    custody = SourceReviewCustody.recover(parent, window_id)
    path = custody.directory / "review.sqlite"
    if not path.is_file() or not stat.S_ISREG(path.lstat().st_mode):
        raise ContractViolation("invalid source review journal")
    provider = _provider(request, custody, assemble)
    grants = fixed_grants(provider)
    run_id = source.source_run_id(source.instruction_for(request))
    journal = SqliteJournal(path)
    system = read_system(provider, journal, grants)
    inputs = {source.REQUEST.name: request.model_dump(mode="json")}
    if ([row.run_id for row in journal.run_records(limit=2)] != [run_id]
            or system.inputs_for_run(run_id) != inputs
            or system.manifest_for_run(run_id).source_graph_hash
            != source_graph_hash_for(source.source_graph(grants))):
        raise ContractViolation("unexpected source review journal")
    head = require_source_review_recovery(journal, run_id, custody=custody, executor=provider)
    if head.record.status is RunStatus.RUNNING:
        # The public facade starts background recovery before admitting a mutation.
        # Commit its same idempotent command first, then claim only the observed run.
        actor = AuthenticatedActor(
            actor_id=source.ACTOR_ID, auth_method="static", scopes=frozenset({OPERATE_SCOPE}),
        )
        result = await _CommandExecutor(system=system, store=journal).runs_cancel(
            actor, run_id=run_id, idempotency_key=f"source-review-cleanup-{window_id}",
        )
        if not isinstance(result, CancellationResult):
            raise ContractViolation("source review cancellation was not recorded")
        await system._recover_cancelled_attempt(run_id, expected_event_seq=head.event_seq)
        head = require_source_review_recovery(journal, run_id, custody=custody, executor=provider)
    if head.record.status is not RunStatus.CANCELLED:
        raise ContractViolation("incomplete source review recovery")
    withdraw_source(custody)
    return head.record.status


def prepare_staged(
    directory: Path, request: source.SourceReviewInput, parent: Path,
) -> SourceReviewCustody:
    """Consume the fixed transport leaf in a trusted, private staging directory."""
    document = read_staged(directory, request)
    custody = prepare_document(
        document, parent, size=request.document_bytes, sha256=request.document_sha256,
        commit=request.review_commit,
    )
    consume_staged(directory)
    return custody


def read_staged(directory: Path, request: source.SourceReviewInput) -> bytes:
    """Read the only permitted staging leaf, including after interruption."""
    leaf = directory / DOCUMENT_NAME
    info = directory.lstat()
    if (directory != directory.resolve(strict=True) or not stat.S_ISDIR(info.st_mode)
            or (os.name == "posix" and (info.st_uid != os.geteuid() or info.st_mode & 0o077))
            or list(directory.iterdir()) != [leaf]):
        raise ContractViolation("invalid source staging directory")
    staged = leaf.lstat()
    if (not stat.S_ISREG(staged.st_mode) or staged.st_nlink != 1
            or staged.st_size != request.document_bytes
            or (os.name == "posix" and (staged.st_uid != os.geteuid() or staged.st_mode & 0o077))):
        raise ContractViolation("invalid staged source document")
    with leaf.open("rb") as stream:
        if not os.path.samestat(staged, os.fstat(stream.fileno())):
            raise ContractViolation("staged source document changed")
        return stream.read(request.document_bytes + 1)


def consume_staged(directory: Path) -> None:
    (directory / DOCUMENT_NAME).unlink()
    _sync_directory(directory)


@dataclass(frozen=True)
class SourceQualification:
    custody: SourceReviewCustody
    request: source.SourceReviewInput
    provider: ClaudeOperatorProvider


def _observe(
    custody: SourceReviewCustody, provider: ClaudeOperatorProvider,
) -> source.SourceReviewInput:
    workspace = provider.workspace_provider
    commit = workspace.authority.resolve_ref(workspace.target_ref)
    if commit != provider.expected_base:
        raise ContractViolation("source review target moved")
    document = read_review_document(custody.authority, commit)
    verify_review_objects(custody.authority, document)
    return source.SourceReviewInput(
        review_commit=commit, document_bytes=len(document),
        document_sha256=hashlib.sha256(document).hexdigest(),
    )


def qualify_source(
    custody: SourceReviewCustody, request: source.SourceReviewInput,
    assemble: Callable[[SourceReviewCustody, GitSha], ClaudeOperatorProvider],
) -> SourceQualification:
    """Observe the assembled route independently of the host derivation."""
    provider = _provider(request, custody, assemble)
    observed = _observe(custody, provider)
    if observed != request:
        raise ContractViolation("source review observation mismatch")
    return SourceQualification(custody, observed, provider)


def withdraw_source(custody: SourceReviewCustody) -> None:
    """Close this window to new permits without touching its recovery evidence."""
    marker = custody.directory / "withdrawn"
    try:
        marker.touch(exist_ok=False)
    except FileExistsError:
        if not stat.S_ISREG(marker.lstat().st_mode):
            raise ContractViolation("invalid source withdrawal marker") from None
    _sync_directory(custody.directory)


def rehearsal_permit(
    route: SourceQualification, approval_id: str, expires_at: datetime,
) -> QualificationAuthorization:
    p = route.provider
    return permit_for_observation(
        route.custody, route.request, approval_id, expires_at, grants=fixed_grants(p),
        revision=p.identity.revision, binding=p.identity.store.operator_binding_digest,
    )


def permit_for_observation(
    custody: SourceReviewCustody, request: source.SourceReviewInput,
    approval_id: str, expires_at: datetime, *,
    grants: EffectiveGrants, revision: str, binding: Digest,
) -> QualificationAuthorization:
    """One permit law for the supervisor and the independent guest check."""
    if os.path.lexists(custody.directory / "withdrawn"):
        raise ContractViolation("source review withdrawn")
    return permit_for_directory(
        custody.directory, request, approval_id, expires_at,
        grants=grants, revision=revision, binding=binding,
    )


def permit_for_directory(
    directory: PurePath, request: source.SourceReviewInput,
    approval_id: str, expires_at: datetime, *,
    grants: EffectiveGrants, revision: str, binding: Digest,
) -> QualificationAuthorization:
    """The supervisor names guest paths without opening the guest filesystem."""
    instruction = source.instruction_for(request)
    graph = source.source_graph(grants)
    path = directory / "review.sqlite"
    deadline = expires_at - timedelta(seconds=grants.timeout_s)
    if datetime.now(UTC) >= deadline:
        raise ContractViolation("insufficient source review window")
    return QualificationAuthorization(
        authorization_id=approval_id, stage="qualification-read",
        actor_id=source.ACTOR_ID, idempotency_key=source.idempotency_key_for(instruction),
        scope=source.SCOPE, binding=EXECUTOR, source_graph_hash=source_graph_hash_for(graph),
        capability_id=CAPABILITY, revision=revision,
        operator_binding_digest=binding,
        journal=str(path), max_epoch=1, not_after=deadline, grants=grants,
        attempt_record=str(directory / "attempt.json"),
    )


async def run_qualified(
    route: SourceQualification, permit: QualificationAuthorization, *,
    approval_id: str, expires_at: datetime, source_authorization: Path | None = None,
) -> source.SourceReviewReply:
    try:
        return await _execute(route, permit, approval_id, expires_at, source_authorization)
    finally:
        withdraw_source(route.custody)


async def _execute(
    route: SourceQualification, permit: QualificationAuthorization,
    approval_id: str, expires_at: datetime, source_authorization: Path | None = None,
) -> source.SourceReviewReply:
    custody, request, p = route.custody, route.request, route.provider
    workspace = p.workspace_provider
    grants = fixed_grants(p)
    graph = source.source_graph(grants)
    instruction = source.instruction_for(request)
    path = custody.directory / "review.sqlite"
    if (os.path.lexists(path) or _observe(custody, p) != request
            or permit != rehearsal_permit(route, approval_id, expires_at)):
        raise ContractViolation("incoherent source review permit")
    executor = ClaudeOperatorProvider(
        launcher=p.launcher, worker_launcher=p.worker_launcher, profile=p.profile,
        identity=p.identity, binding_store=p.binding_store, closure=p.closure,
        workspace_provider=workspace, workspace_capability_id=p.workspace_capability_id,
        workspace_revision=p.workspace_revision, acquisition_root=p.acquisition_root,
        egress=p.egress, mode=p.mode, expected_base=p.expected_base, qualification=permit,
        source_authorization=source_authorization,
    )
    if source_authorization is not None and not executor.authorizes_admission(
        source_graph_hash=source_graph_hash_for(graph), capability_id=CAPABILITY,
    ):
        raise ContractViolation("source review placement mismatch")
    with (custody.directory / "intent.json").open("xb") as intent:
        intent.write(json.dumps({
            "approval": permit.authorization_id, "simulated": source_authorization is None,
            "run_id": str(permit.run_id),
            "cost_usd": None,
        }).encode())
        intent.flush()
        os.fsync(intent.fileno())
    _sync_directory(custody.directory)
    journal = SqliteJournal(path)
    _require_dedicated(journal, permit)
    system = read_system(executor, journal, grants)
    status = await _drive(
        system=system, journal=journal, actor=_ACTOR, idempotency_key=permit.idempotency_key,
        expected_run_id=permit.run_id, graph=graph,
        definitions=(DefinitionBundle(source.source_definition(), source.review_node),),
        inputs={source.REQUEST.name: request.model_dump(mode="json")},
        timeout_s=grants.timeout_s + 60,
        refuse_on_host_failure=source_authorization is not None,
    )
    if status is not RunStatus.SUCCEEDED:
        raise ContractViolation("source review did not succeed")
    require_source_review_closure(journal, permit.run_id, custody=custody, executor=executor)
    control = ControlPlane(system=system, store=journal)
    return _private_reply(control, permit.run_id, instruction)
