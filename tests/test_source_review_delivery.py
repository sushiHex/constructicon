"""Private delivery uses native journal evidence at the successful run cut."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from examples.source_review_consumer import deliver_source_review
from scripts.ops.source_review_window import selection

from constructicon.api import change_review_source as source
from constructicon.api import source_review_guest as guest
from constructicon.api.claude_qualification import CAPABILITY, EXECUTOR
from constructicon.api.source_review_record import SourceReviewRecord, issue
from constructicon.core.address import ExecutionPath, IterationFrame, ScopePath
from constructicon.core.envelope import Envelope
from constructicon.core.executor import ExecutorSuccess, Usage
from constructicon.core.grants import EffectiveGrants
from constructicon.core.identity import Digest
from constructicon.core.journal import Checkpoint
from constructicon.core.manifest import CapabilityBinding, CapabilityLease, manifest_hash_for
from constructicon.core.run import RunStatus
from constructicon.core.workspace import LeaseContext, acquisition_id_for, lease_id_for
from constructicon.substrate.executors.attempt_record import AttemptRecord
from constructicon.substrate.git.review_custody import SourceReviewCustody
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.api.test_source_review_record import selected_record
from tests.e2e.test_source_review_rehearsal import AFTER, _subject
from tests.run_worlds import sealed_test_manifest, start_test_run


def retain_settled_run(directory, permit, request, case="partial"):
    """Write the evidence that one completed run leaves. No run or vendor produced it."""
    run, marked, grants = permit.run_id, permit.revision, permit.grants
    path = ExecutionPath(scope=source.SCOPE)
    binding = CapabilityBinding(scope=source.SCOPE, binding=EXECUTOR, capability_id=CAPABILITY,
                                revision=marked, effective_grants=grants)
    manifest = sealed_test_manifest().model_copy(update={"capability_bindings": (binding,)})
    manifest = manifest.model_copy(update={"manifest_hash": manifest_hash_for(manifest)})
    journal = SqliteJournal(directory / "review.sqlite")
    journal.create_run(
        run, manifest_json=manifest.model_dump_json(), manifest_hash=manifest.manifest_hash,
        input_hash=manifest.input_hash, inputs={},
    )
    lease = start_test_run(journal, run, owner_id="source-review-delivery")
    model = grants.model_selection.model
    assert model is not None
    private_text = "Private source review text"
    reply = source.SourceReviewReply(
        reply=private_text, metering_source="claude_main_loop_v1",
        capability_revision=marked, instruction_digest=source.instruction_digest(
            source.instruction_for(request),
        ), reply_bytes=len(private_text.encode()), served_model=None, requested_model=model,
        # Private reply data cannot set native totals.
        usage=Usage(input_tokens=7, output_tokens=9),
    )
    second = ExecutionPath(scope=source.SCOPE, iterations=(
        IterationFrame(loop=ScopePath(segments=("loop",)), index=0),
    ))
    for at in (path, second) if case == "multiple" else (path,):
        logical = lease_id_for(run, at, EXECUTOR)
        journal.record_capability_lease(lease, CapabilityLease(
            run_id=run, lease_id=logical, acquisition_epoch=1, binding_id=EXECUTOR,
            path=at, state="active",
        ))
        context = LeaseContext(run_lease=lease, binding=binding, path=at,
                               manifest_hash=manifest.manifest_hash)
        meter = journal.executor_meter(context, revision=marked, source="claude_main_loop_v1",
                                       configured_model=model)
        if case != "missing":
            meter.intend()
            meter.check_dispatch()
            if case != "intent-only":
                meter.settle(ExecutorSuccess(
                    requested_model=model,
                    usage=Usage(input_tokens=0 if case == "partial" else None),
                ))
        journal.transition_capability_lease(
            lease, lease_id=logical, acquisition_epoch=1, expected=frozenset({"active"}),
            target="closed", disposition="released",
        )
    output = Envelope(run_id=run, path=path, port=source.REPLY.name, created_at=datetime.now(UTC),
                      payload=reply.model_dump(mode="json"))
    journal.record_completion(lease, Checkpoint(
        run_id=run, path=path, input_hash=manifest.input_hash, resolved_version=None,
        outputs={source.REPLY.name: output},
    ))
    journal.transition_run(lease, expected=frozenset({RunStatus.RUNNING}),
                           target=RunStatus.SUCCEEDED, event_kind="RunSucceeded")
    attempt = AttemptRecord.reserve(directory / "attempt.json", {
        "authorization_id": "another" if case == "other-attempt" else permit.authorization_id,
        "run_id": run, "epoch": 1, "acquisition_id": acquisition_id_for(
            lease_id_for(run, path, EXECUTOR), 1,
        ),
    })
    assert attempt.intend() is None
    attempt.complete("completed", {})
    (directory / "intent.json").write_text(json.dumps({
        "approval": permit.authorization_id, "run_id": run, "simulated": case == "rehearsal",
        "cost_usd": None,
    }), encoding="utf-8")
    return reply


@pytest.mark.parametrize("case", ["partial", "unknown", "rehearsal", "subject", "reply", "missing",
                                 "multiple", "other-attempt", "intent-only"])
def test_private_delivery_requires_the_review_and_its_one_native_attempt(tmp_path, case):
    subject = _subject(tmp_path, AFTER)
    custody = SourceReviewCustody.create(tmp_path.resolve())
    grants = EffectiveGrants.model_validate(selected_record()["grants"])
    marked = Digest("sha256:" + "a" * 64)
    selected = selection(subject, grants, controller="b" * 40, runtime=str(marked),
                         host_key_alias="test-guest")
    until = datetime.now(UTC) + timedelta(hours=1)
    record = SourceReviewRecord.from_bytes(issue(selected, not_after=until))
    request = source.SourceReviewInput(**{
        key: selected[key] for key in source.SourceReviewInput.model_fields
    })
    permit = guest.permit_for_observation(
        custody, request, record.sha256, until, grants=grants, revision=str(marked), binding=marked,
    )
    reply = retain_settled_run(custody.directory, permit, request, case)
    guest.withdraw_source(custody)

    if case == "subject":
        # A different approved path can have the same derived bytes and run id.
        subject = subject.model_copy(update={
            "before_ref": subject.before_ref.model_copy(update={"paths": ("other.py",)}),
            "after_ref": subject.after_ref.model_copy(update={"paths": ("other.py",)}),
        })
    if case == "reply":
        reply = reply.model_copy(update={"reply": "Unrelated reply"})
    deliveries = []
    usage_file = custody.directory / "usage.json"
    refusal = {
        "rehearsal": "intent", "subject": "subject", "reply": "reply", "missing": "metering-count",
        "multiple": "metering-count", "other-attempt": "attempt-binding",
        "intent-only": "metering-binding",
    }.get(case)
    if refusal:
        with pytest.raises(ValueError, match=rf"source-review-delivery-{refusal}$"):
            deliver_source_review(subject, custody, record, permit, reply, deliveries.append)
        assert deliveries == [] and not usage_file.exists()
        return

    deliver_source_review(subject, custody, record, permit, reply, deliveries.append)
    delivery, = deliveries
    assert delivery.subject == subject and delivery.approval_id == record.sha256
    assert delivery.reply == reply.reply and reply.reply not in repr(delivery)
    assert delivery.simulated is False and delivery.cost_usd is None
    outcome = delivery.usage.outcome
    assert outcome is not None
    assert outcome.coverage == ("partial" if case == "partial" else "unavailable")
    assert outcome.output_tokens is None
    assert outcome.input_tokens == (0 if case == "partial" else None)
    raw = usage_file.read_bytes()
    assert reply.reply.encode() not in raw
    assert json.loads(raw)["usage"] == delivery.usage.model_dump(mode="json")
    with pytest.raises(FileExistsError):
        deliver_source_review(subject, custody, record, permit, reply, deliveries.append)
    assert deliveries == [delivery] and usage_file.read_bytes() == raw
