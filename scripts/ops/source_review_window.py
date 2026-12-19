"""One offline, operator-reserved source window. No production dispatch entry."""

from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from examples.source_review_consumer import _deliver, _request
from examples.source_review_rehearsal import _verified_document
from scripts.ops.claude_read_commands import bounded
from scripts.ops.claude_read_session import json_bytes
from scripts.ops.m9_owner_approval import StandingApproval, private_directory
from scripts.ops.m9_read_window import _claim_slot, _retain
from scripts.ops.source_review_store import DedicatedSourceStore

from constructicon.api import change_review_source as source
from constructicon.api import source_review_guest as guest
from constructicon.api.claude_qualification import fixed_grants
from constructicon.api.source_review_record import RECORD_LIMIT, SourceReviewRecord, issue
from constructicon.core.grants import EffectiveGrants
from constructicon.core.manifest import source_graph_hash_for


def selection(subject, grants, *, controller, runtime, host_key_alias):
    """Bind reviewed host pins and exactly one published file, without its local locator."""
    before, after = subject.before_ref, subject.after_ref
    if len(before.paths) != 1 or before.paths != after.paths:
        raise ValueError("approval-path")
    request = _request(subject)
    instruction = source.instruction_for(request)
    return {
        "controller": controller, "runtime": runtime, "host_key_alias": host_key_alias,
        "before": str(before.commit), "after": str(after.commit), "path": before.paths[0],
        **request.model_dump(mode="json"),
        "instruction_sha256": str(source.instruction_digest(instruction)).removeprefix("sha256:"),
        "source_graph": str(source_graph_hash_for(source.source_graph(grants))),
        "component": str(source.source_definition().content_hash()),
        "guard": str(source.guard_revision()), "actor": source.ACTOR_ID,
        "scope": source.SCOPE.render(), "capability": source.CAPABILITY,
        "grants": grants.model_dump(mode="json"),
    }


def _check(approval, parent, holder=None):
    refusal = approval._standing(parent, datetime.now(UTC), holder)
    if refusal:
        raise ValueError(refusal)


async def run_window(
    subject, parent: Path, *, record_path: Path, record_sha256: str, selected,
    store: DedicatedSourceStore, assemble, transfer, collect,
):
    """Use a dedicated test store and scripted transport only.

    Maintenance is real. Every admitted window disables the reserved store,
    including failures before transfer. The caller excludes other operators.
    """
    private_directory(parent)
    if record_path.parent != parent:
        raise ValueError("approval-location")
    active = parent / "active"
    holder = uuid4().hex
    _retain(active, holder.encode("ascii"))
    try:
        record = SourceReviewRecord.from_bytes(bounded(record_path, RECORD_LIMIT))
        if (record.sha256 != record_sha256
                or issue(selected, not_after=record.not_after) != record.raw):
            raise ValueError("approval-selection")
        pins = record.record
        approval = StandingApproval(record.raw, record.sha256, pins, record.not_after, record_path)
        _check(approval, parent)
        suspension = approval.suspension(parent)
        _retain(suspension, holder.encode("ascii"))
    except BaseException:
        active.unlink()
        raise

    try:
        request = _request(subject)
        host = {key: pins[key] for key in ("controller", "runtime", "host_key_alias")}

        def check_subject(grants):
            actual = selection(subject, grants, **host)
            if issue(actual, not_after=record.not_after) != record.raw:
                raise ValueError("approval-subject")

        check_subject(EffectiveGrants.model_validate(pins["grants"]))
        document = _verified_document(subject)
        staged = transfer(document, request, pins["host_key_alias"])
        custody = guest.prepare_staged(staged, request, parent)
        try:
            route = guest.qualify_source(custody, request, assemble)
            store.verify(route.provider)
            observed = route.request
            instruction = source.instruction_for(observed)
            observed_digest = str(source.instruction_digest(instruction))
            if (str(route.provider.launcher.expected_runtime) != pins["runtime"]
                    or observed != request
                    or observed_digest != "sha256:" + pins["instruction_sha256"]):
                raise ValueError("approval-observation")
            check_subject(fixed_grants(route.provider))
            permit = guest.rehearsal_permit(route, record.sha256, record.not_after)
            if (permit.revision != route.provider.identity.revision
                    or str(permit.source_graph_hash) != pins["source_graph"]
                    or permit.grants is None
                    or permit.grants.model_dump(mode="json") != pins["grants"]):
                raise ValueError("approval-observation")
            _check(approval, parent, holder)
            if bounded(active, 64) != holder.encode("ascii"):
                raise ValueError("approval-custody")
            claim = _claim_slot(parent, approval, lambda *_: permit.model_dump_json().encode())
            if claim is None:
                raise ValueError("approval-exhausted")
        except BaseException:
            guest.withdraw_source(custody)
            raise
        reply = await guest.run_qualified(
            route, permit, approval_id=record.sha256, expires_at=record.not_after,
        )
    finally:
        # Retain active custody on uncertain withdrawal or a lost receipt.
        receipt = store.withdraw()
        _retain(parent / ("withdrawal-" + record.sha256), json_bytes(asdict(receipt)))
        if bounded(active, 64) != holder.encode("ascii"):
            raise ValueError("approval-custody")
        active.unlink()
    _deliver(subject, custody, record.sha256, reply, collect)
    if bounded(suspension, 64) != holder.encode("ascii"):
        raise ValueError("approval-suspended")
    suspension.unlink()
    return permit.run_id
