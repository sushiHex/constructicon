"""Settle a withdrawn source review against its retained journal evidence."""

from __future__ import annotations

import stat

from constructicon.api import change_review_source as source
from constructicon.api._maintenance_source import read_bounded, write_once
from constructicon.api.claude_qualification import EXECUTOR
from constructicon.core.address import ExecutionPath
from constructicon.core.errors import ContractViolation
from constructicon.core.identity import canonical_json, parse_json_value
from constructicon.core.metering import MeteringAttempt
from constructicon.core.qualification import QualificationAuthorization
from constructicon.core.run import RunStatus
from constructicon.substrate.git.review_custody import SourceReviewCustody
from constructicon.substrate.journal.sqlite import SqliteJournal

_INTENT_LIMIT = 8192
_ATTEMPT_LIMIT = 32768


def settle_source_review(
    custody: SourceReviewCustody, approval_id: str, permit: QualificationAuthorization,
    reply: source.SourceReviewReply, *, replay: bool = False,
) -> MeteringAttempt:
    """Verify the retained reply and write the one-meter usage record once."""
    if permit.authorization_id != approval_id:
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
            or admission.get("approval") != approval_id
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
            or usage.outcome is None or usage.outcome.result != "success"):
        raise ValueError("source-review-delivery-metering-binding")
    if (not isinstance(attempt_record, dict) or attempt_record.get("phase") != "outcome"
            or attempt_record.get("dispatch") != "completed"
            or attempt_record.get("authorization_id") != approval_id
            or attempt_record.get("run_id") != intent.run_id
            or type(attempt_record.get("epoch")) is not int
            or attempt_record["epoch"] != intent.acquisition_epoch
            or attempt_record.get("acquisition_id") != intent.acquisition_id):
        raise ValueError("source-review-delivery-attempt-binding")

    path = custody.directory / "usage.json"
    evidence = canonical_json({
        "approval_id": approval_id, "window_id": custody.window_id, "simulated": False,
        "cost_usd": None, "usage": usage.model_dump(mode="json"),
    }).encode("utf-8")
    try:
        write_once(path, evidence)
    except FileExistsError:
        # Transport loss after publication permits only an exact journal-backed replay.
        if not replay or read_bounded(path, len(evidence)) != evidence:
            raise
    return usage
