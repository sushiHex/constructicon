"""One operator-reserved window. The trusted supervisor owns permit placement."""

from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from examples.source_review_consumer import _request, deliver_source_review
from examples.source_review_rehearsal import _verified_document
from scripts.ops.claude_read_commands import bounded, parsed, sha
from scripts.ops.claude_read_session import json_bytes
from scripts.ops.m9_owner_approval import StandingApproval, private_directory
from scripts.ops.m9_read_window import _claim_slot, _retain
from scripts.ops.source_review_store import DedicatedSourceStore

from constructicon.api import source_review_guest as guest
from constructicon.api.change_review_source import (
    REPLY_MAX_BYTES,
    SourceReviewReply,
    instruction_digest,
    instruction_for,
)
from constructicon.api.source_review_observation import require_source_review_host
from constructicon.api.source_review_operator import COMMAND_LIMIT, review_pins
from constructicon.api.source_review_record import RECORD_LIMIT, SourceReviewRecord, issue
from constructicon.core.grants import EffectiveGrants
from constructicon.core.identity import Digest
from constructicon.substrate.executors.claude_provider import source_permit_path
from constructicon.substrate.git.review_custody import SourceReviewCustody


def selection(subject, grants, *, controller, runtime, host_key_alias):
    """Bind reviewed host pins and exactly one published file, without its local locator."""
    before, after = subject.before_ref, subject.after_ref
    if len(before.paths) != 1 or before.paths != after.paths:
        raise ValueError("approval-path")
    request = _request(subject)
    return {
        "controller": controller, "host_key_alias": host_key_alias,
        "before": str(before.commit), "after": str(after.commit), "path": before.paths[0],
        **review_pins(request, grants, runtime),
    }


def _check(approval, parent, holder=None):
    refusal = approval._standing(parent, datetime.now(UTC), holder)
    if refusal:
        raise ValueError(refusal)


async def run_window(
    subject, parent: Path, *, record_path: Path, record_sha256: str, selected,
    store: DedicatedSourceStore, controller: str, installation: str, boot: str,
    command, transfer, collect, placement,
):
    """The placement context must install exclusively and remove on every exit.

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

        grants = EffectiveGrants.model_validate(pins["grants"])
        actual = selection(subject, grants, **host)
        if issue(actual, not_after=record.not_after) != record.raw:
            raise ValueError("approval-subject")
        document = _verified_document(subject)
        if controller != pins["controller"]:
            raise ValueError("approval-controller")
        require_source_review_host(expected_boot=boot, expected_installation=installation)
        staged = transfer(document, request, pins["host_key_alias"])

        async def phase(name, *, directory=None, **fields):
            raw = json_bytes({"phase": name, "request": request.model_dump(mode="json"), **fields})
            response = await command(raw, staged=directory)
            if type(response) is not bytes or not 0 < len(response) <= COMMAND_LIMIT:
                raise ValueError("approval-response")
            result = parsed(response)
            if type(result) is not dict:
                raise ValueError("approval-response")
            return result

        prepared = await phase("prepare", directory=staged)
        if set(prepared) != {"window_id"}:
            raise ValueError("approval-preparation")
        custody = SourceReviewCustody.recover(parent, prepared["window_id"])
        try:
            observed = await phase("qualify", **prepared)
            revision = observed.pop("provider_revision", None)
            observed_store = observed.pop("store_pin", None)
            store.verify(observed_store)
            expected = review_pins(request, grants, pins["runtime"])
            if json_bytes(observed) != json_bytes(expected) or type(revision) is not str:
                raise ValueError("approval-observation")
            permit = guest.permit_for_observation(
                custody, request, record.sha256, record.not_after, grants=grants,
                revision=str(Digest(revision)),
                binding=store.binding.sealed.operator_binding_digest,
            )
            if (str(permit.source_graph_hash) != pins["source_graph"]
                    or permit.grants is None
                    or permit.grants != grants):
                raise ValueError("approval-observation")
            _check(approval, parent, holder)
            if bounded(active, 64) != holder.encode("ascii"):
                raise ValueError("approval-custody")
            data = permit.model_dump_json().encode()
            claim = _claim_slot(parent, approval, lambda *_: data)
            if claim is None:
                raise ValueError("approval-exhausted")
            if bounded(parent / ("selection-" + claim[1]), COMMAND_LIMIT) != data:
                raise ValueError("approval-placement")
            with placement(source_permit_path(custody), data):
                result = await phase(
                    "run", **prepared, slot=claim[1], permit_sha256=sha(data),
                    revision=revision, approval_id=record.sha256, store_pin=observed_store,
                    expires_at=record.not_after.isoformat(),
                )
        except BaseException:
            guest.withdraw_source(custody)
            raise
    finally:
        # Retain active custody on uncertain withdrawal or a lost receipt.
        receipt = store.withdraw()
        _retain(parent / ("withdrawal-" + record.sha256), json_bytes(asdict(receipt)))
        if bounded(active, 64) != holder.encode("ascii"):
            raise ValueError("approval-custody")
        active.unlink()
    # JSON may escape each reply byte as six ASCII characters.
    payload = bounded(custody.directory / "reply.json", 6 * REPLY_MAX_BYTES + COMMAND_LIMIT)
    if json_bytes(result) != json_bytes({"bytes": len(payload), "sha256": sha(payload)}):
        raise ValueError("approval-reply-readback")
    try:
        reply = SourceReviewReply.model_validate_json(payload)
    except ValueError:
        raise ValueError("approval-reply") from None
    if (reply.instruction_digest != instruction_digest(instruction_for(request))
            or reply.capability_revision != revision
            or reply.reply_bytes != len(reply.reply.encode("utf-8"))):
        raise ValueError("approval-reply")
    deliver_source_review(subject, custody, record, permit, reply, collect)
    if bounded(suspension, 64) != holder.encode("ascii"):
        raise ValueError("approval-suspended")
    suspension.unlink()
    return permit.run_id
