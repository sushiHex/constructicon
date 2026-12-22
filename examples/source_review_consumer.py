"""Local source review supervision and private reply delivery."""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from constructicon.api import change_review_source as source
from constructicon.api import source_review_guest as guest
from constructicon.api._maintenance_source import read_bounded, write_once
from constructicon.api.claude_qualification import EXECUTOR
from constructicon.api.source_review_record import SourceReviewRecord
from constructicon.core.address import ExecutionPath, GitSha, RunId
from constructicon.core.errors import ContractViolation
from constructicon.core.identity import canonical_json, parse_json_value
from constructicon.core.metering import MeteringAttempt
from constructicon.core.qualification import QualificationAuthorization
from constructicon.core.run import RunStatus
from constructicon.substrate.executors.claude_provider import ClaudeOperatorProvider
from constructicon.substrate.git.review_custody import SourceReviewCustody
from constructicon.substrate.journal.sqlite import SqliteJournal
from examples.change_review_commit import ReviewSubject
from examples.source_review_approval import OfflineApproval
from examples.source_review_rehearsal import SimulatedUsage, _counter, _verified_document, _write

_INTENT_LIMIT = 8192
_ATTEMPT_LIMIT = 32768


@dataclass(frozen=True)
class SimulatedDelivery:
    subject: ReviewSubject
    approval_id: str
    usage: SimulatedUsage
    reply: str = field(repr=False)
    simulated: Literal[True] = field(default=True, init=False)
    cost_usd: None = field(default=None, init=False)


@dataclass(frozen=True)
class SourceReviewDelivery:
    subject: ReviewSubject
    approval_id: str
    window_id: str
    usage: MeteringAttempt
    reply: str = field(repr=False)
    simulated: Literal[False] = field(default=False, init=False)
    cost_usd: None = field(default=None, init=False)


def deliver_source_review(
    subject: ReviewSubject, custody: SourceReviewCustody, record: SourceReviewRecord,
    permit: QualificationAuthorization, reply: source.SourceReviewReply,
    collect: Callable[[SourceReviewDelivery], None],
) -> None:
    """Deliver once from a withdrawn window after verifying retained reply and usage."""
    pins = record.record
    if (pins["before"] != subject.before_ref.commit or pins["after"] != subject.after_ref.commit
            or subject.before_ref.paths != (pins["path"],)
            or subject.after_ref.paths != (pins["path"],)
            or permit.authorization_id != record.sha256):
        raise ValueError("source-review-delivery-subject")
    path = custody.directory / "review.sqlite"
    attempt_path = custody.directory / "attempt.json"
    if permit.journal != str(path) or permit.attempt_record != str(attempt_path):
        raise ValueError("source-review-delivery-custody")
    try:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or not stat.S_ISREG((custody.directory / "withdrawn").lstat().st_mode)):
            raise ValueError("source-review-delivery-custody")
    except OSError:
        raise ValueError("source-review-delivery-custody") from None
    try:
        admission = parse_json_value(
            read_bounded(custody.directory / "intent.json", _INTENT_LIMIT).decode("utf-8"),
        )
    except (OSError, ContractViolation, ValueError, RecursionError):
        raise ValueError("source-review-delivery-intent") from None
    if (not isinstance(admission, dict) or admission.get("simulated") is not False
            or admission.get("approval") != record.sha256
            or admission.get("run_id") != permit.run_id
            or "cost_usd" not in admission or admission["cost_usd"] is not None):
        raise ValueError("source-review-delivery-intent")
    try:
        raw_attempt = read_bounded(attempt_path, _ATTEMPT_LIMIT)
        attempt_record = parse_json_value(raw_attempt.decode("utf-8"))
    except (OSError, ContractViolation, ValueError, RecursionError):
        raise ValueError("source-review-delivery-attempt-binding") from None

    journal = SqliteJournal(path, read_only=True)
    head = journal.run_head(permit.run_id)
    if (head is None or head.record.status is not RunStatus.SUCCEEDED
            or head.event_kind != "RunSucceeded"):
        raise ValueError("source-review-delivery-run")
    run_path = ExecutionPath(scope=source.SCOPE)
    checkpoint = journal.checkpoint(permit.run_id, run_path)
    retained = checkpoint.outputs.get(source.REPLY.name) if checkpoint is not None else None
    if retained is None or retained.payload != reply.model_dump(mode="json"):
        raise ValueError("source-review-delivery-reply")

    meter = journal.executor_metering_snapshot(
        permit.run_id, through_event_seq=head.event_seq, limit=1,
    )
    if meter is None or meter.attempt_count != 1 or len(meter.attempts) != 1:
        raise ValueError("source-review-delivery-metering-count")
    usage = meter.attempts[0]
    intent = usage.intent
    if (intent.path != run_path or intent.binding_id != EXECUTOR
            or intent.revision != permit.revision or intent.acquisition_epoch != 1
            or intent.source != reply.metering_source
            or (usage.outcome is not None and usage.outcome.result != "success")):
        raise ValueError("source-review-delivery-metering-binding")
    if (not isinstance(attempt_record, dict) or attempt_record.get("phase") != "outcome"
            or attempt_record.get("dispatch") != "completed"
            or attempt_record.get("authorization_id") != record.sha256
            or attempt_record.get("run_id") != intent.run_id
            or type(attempt_record.get("epoch")) is not int
            or attempt_record["epoch"] != intent.acquisition_epoch
            or attempt_record.get("acquisition_id") != intent.acquisition_id):
        raise ValueError("source-review-delivery-attempt-binding")

    write_once(custody.directory / "usage.json", canonical_json({
        "approval_id": record.sha256, "window_id": custody.window_id, "simulated": False,
        "cost_usd": None, "usage": usage.model_dump(mode="json"),
    }).encode("utf-8"))
    collect(SourceReviewDelivery(subject, record.sha256, custody.window_id, usage, reply.reply))


def _request(subject: ReviewSubject) -> source.SourceReviewInput:
    return source.SourceReviewInput(
        review_commit=subject.review_commit, document_sha256=subject.document_sha256,
        document_bytes=subject.document_bytes,
    )


async def recover_source_review(
    subject: ReviewSubject, parent: Path, window_id: str, *,
    assemble: Callable[[SourceReviewCustody, GitSha], ClaudeOperatorProvider],
) -> RunStatus:
    return await guest.recover_source_review(
        _request(subject), parent, window_id, assemble=assemble,
    )


async def run_source_review(
    subject: ReviewSubject, parent: Path, *, approval: OfflineApproval,
    assemble: Callable[[SourceReviewCustody, GitSha], ClaudeOperatorProvider],
    collect: Callable[[SimulatedDelivery], None],
    transfer: Callable[[bytes], Path] | None = None,
) -> RunId:
    request = _request(subject)
    instruction = source.instruction_for(request)
    approval.claim(subject, instruction, datetime.now(UTC))
    document = _verified_document(subject)
    if transfer is None:
        with TemporaryDirectory(dir=parent) as temporary:
            directory = Path(temporary)
            fd = os.open(directory / "review.txt", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(document)
            custody = guest.prepare_staged(directory, request, parent)
    else:
        custody = guest.prepare_staged(transfer(document), request, parent)
    try:
        route = guest.qualify_source(custody, request, assemble)
        approval.require_review(subject, source.instruction_for(route.request), datetime.now(UTC))
        permit = guest.rehearsal_permit(route, approval.approval_id, approval.expires_at)
    except Exception:
        guest.withdraw_source(custody)
        raise
    reply = await guest.run_qualified(
        route, permit, approval_id=approval.approval_id, expires_at=approval.expires_at,
    )
    _deliver(subject, custody, approval.approval_id, reply, collect)
    return permit.run_id


def _deliver(subject, custody, approval_id, reply, collect):
    usage = SimulatedUsage(
        custody.window_id, "success",
        _counter(reply.usage.input_tokens) if reply.usage else None,
        _counter(reply.usage.output_tokens) if reply.usage else None,
    )
    _write(custody, "usage.json", json.dumps(asdict(usage)))
    collect(SimulatedDelivery(subject, approval_id, usage, reply.reply))
