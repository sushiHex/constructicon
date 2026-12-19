"""Offline source consumer. Production source dispatch remains disabled."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from constructicon.api import change_review_source as source
from constructicon.api.claude_qualification import fixed_grants, read_system
from constructicon.api.control import ControlPlane
from constructicon.api.qualification import _drive, _require_dedicated
from constructicon.api.source_review_closure import require_source_review_closure
from constructicon.core.address import GitSha, RunId
from constructicon.core.control import (
    ADMIN_SCOPE,
    READ_SCOPE,
    AuthenticatedActor,
    DetailChunk,
    RunResultPreviewV3,
)
from constructicon.core.errors import ContractViolation
from constructicon.core.manifest import source_graph_hash_for
from constructicon.core.qualification import QualificationAuthorization
from constructicon.core.run import RunStatus
from constructicon.sdk.types import DefinitionBundle
from constructicon.substrate.executors.claude_provider import (
    SOURCE_REVIEW_ADAPTER_REVISION,
    ClaudeOperatorProvider,
)
from constructicon.substrate.git.review_custody import SourceReviewCustody
from constructicon.substrate.journal.sqlite import SqliteJournal
from examples.change_review_commit import ReviewSubject, verify_review_objects
from examples.source_review_approval import OfflineApproval
from examples.source_review_rehearsal import (
    SimulatedUsage,
    _counter,
    _prepare,
    _verified_document,
    _write,
)

_ACTOR = AuthenticatedActor(
    actor_id=source.ACTOR_ID, auth_method="static", scopes=frozenset({READ_SCOPE, ADMIN_SCOPE}),
)


@dataclass(frozen=True)
class SimulatedDelivery:
    subject: ReviewSubject
    approval_id: str
    usage: SimulatedUsage
    reply: str = field(repr=False)
    simulated: Literal[True] = field(default=True, init=False)
    cost_usd: None = field(default=None, init=False)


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


async def run_source_review(
    subject: ReviewSubject, parent: Path, *, approval: OfflineApproval,
    assemble: Callable[[SourceReviewCustody, GitSha], ClaudeOperatorProvider],
    collect: Callable[[SimulatedDelivery], None],
) -> RunId:
    request = source.SourceReviewInput(
        review_commit=subject.review_commit, document_sha256=subject.document_sha256,
        document_bytes=subject.document_bytes,
    )
    instruction = source.instruction_for(request)
    approval.claim(subject, instruction, datetime.now(UTC))
    document = _verified_document(subject)
    custody = _prepare(document, parent, size=subject.document_bytes,
                       sha256=subject.document_sha256, commit=subject.review_commit)
    p = assemble(custody, GitSha(subject.review_commit))
    workspace = p.workspace_provider
    if (type(p) is not ClaudeOperatorProvider or p.qualification is not None or p.write
            or p.identity.adapter_revision != SOURCE_REVIEW_ADAPTER_REVISION
            or p.workspace_capability_id != source.WORKSPACE_CAPABILITY
            or p.expected_base != subject.review_commit
            or workspace.source_review_custody != custody
            or workspace.target_ref != "refs/heads/review"
            or workspace.verify_source_review_window(executor_root=p.acquisition_root)
            != custody.window_id):
        raise ContractViolation("wrong source review provider")
    verify_review_objects(custody.authority, document)
    grants = fixed_grants(p)
    graph = source.source_graph(grants)
    path = custody.directory / "review.sqlite"
    if path.exists():
        raise ContractViolation("source review journal already exists")
    deadline = approval.expires_at - timedelta(seconds=grants.timeout_s)
    now = datetime.now(UTC)
    if now >= deadline:
        raise ContractViolation("insufficient source review window")
    approval.require_review(subject, instruction, now)
    permit = QualificationAuthorization(
        authorization_id=approval.approval_id, stage="qualification-read",
        actor_id=source.ACTOR_ID, idempotency_key=source.idempotency_key_for(instruction),
        scope=source.SCOPE, binding=source.EXECUTOR, source_graph_hash=source_graph_hash_for(graph),
        capability_id=source.CAPABILITY, revision=p.identity.revision,
        operator_binding_digest=p.identity.store.operator_binding_digest,
        journal=str(path), max_epoch=1, not_after=deadline, grants=grants,
        attempt_record=str(custody.directory / "attempt.json"),
    )
    executor = ClaudeOperatorProvider(
        launcher=p.launcher, worker_launcher=p.worker_launcher, profile=p.profile,
        identity=p.identity, binding_store=p.binding_store, closure=p.closure,
        workspace_provider=workspace, workspace_capability_id=p.workspace_capability_id,
        workspace_revision=p.workspace_revision, acquisition_root=p.acquisition_root,
        egress=p.egress, mode=p.mode, expected_base=p.expected_base, qualification=permit,
    )
    _write(custody, "intent.json", json.dumps({
        "approval": approval.approval_id, "simulated": True, "run_id": str(permit.run_id),
        "cost_usd": None,
    }))
    journal = SqliteJournal(path)
    _require_dedicated(journal, permit)
    system = read_system(executor, journal, grants)
    status = await _drive(
        system=system, journal=journal, actor=_ACTOR, idempotency_key=permit.idempotency_key,
        expected_run_id=permit.run_id, graph=graph,
        definitions=(DefinitionBundle(source.source_definition(), source.review_node),),
        inputs={source.REQUEST.name: request.model_dump(mode="json")},
        timeout_s=grants.timeout_s + 60,
    )
    if status is not RunStatus.SUCCEEDED:
        raise ContractViolation("source review did not succeed")
    require_source_review_closure(journal, permit.run_id, custody=custody, executor=executor)
    reply = _private_reply(ControlPlane(system=system, store=journal), permit.run_id, instruction)
    usage = SimulatedUsage(
        custody.window_id, "success",
        _counter(reply.usage.input_tokens) if reply.usage else None,
        _counter(reply.usage.output_tokens) if reply.usage else None,
    )
    _write(custody, "usage.json", json.dumps(asdict(usage)))
    collect(SimulatedDelivery(subject, approval.approval_id, usage, reply.reply))
    return permit.run_id
