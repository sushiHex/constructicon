"""One operator-reserved window. The trusted supervisor owns permit placement."""

import os
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from examples.source_review_consumer import _request, deliver_source_review
from examples.source_review_rehearsal import _verified_document
from scripts.ops.claude_read_commands import bounded, parsed, sha
from scripts.ops.claude_read_session import json_bytes
from scripts.ops.m9_owner_approval import StandingApproval, private_directory
from scripts.ops.m9_read_window import _claim_slot, _retain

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
from constructicon.api.source_review_store import DedicatedSourceStore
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


def reissue(subject, record):
    """The canonical record of this subject, under the record's own host pins and grants."""
    pins = record.record
    actual = selection(
        subject, EffectiveGrants.model_validate(pins["grants"]),
        **{key: pins[key] for key in ("controller", "runtime", "host_key_alias")},
    )
    return issue(actual, not_after=record.not_after)


def _check_park(parent):
    if os.path.lexists(parent / "PARK-NOW"):
        raise ValueError("park-requested")


def _check(approval, parent, holder=None):
    _check_park(parent)
    refusal = approval._standing(parent, datetime.now(UTC), holder)
    if refusal:
        raise ValueError(refusal)


@dataclass
class _Local:
    parent: Path
    store: DedicatedSourceStore
    transfer: object
    command: object
    placement: object

    def observe(self, boot, installation, alias):
        require_source_review_host(expected_boot=boot, expected_installation=installation)

    def verify(self, observed):
        self.store.verify(observed)

    def withdraw(self):
        return self.store.withdraw()

    @property
    def binding(self):
        return self.store.binding

    uncertain = False

    def register(self, window):
        self.custody = SourceReviewCustody.recover(self.parent, window)
        return self.custody.directory

    def place(self, window, data):
        return self.placement(source_permit_path(self.custody), data)

    def close(self, window):
        guest.withdraw_source(self.custody)

    def payload(self, window, result, permit):
        return bounded(self.custody.directory / "reply.json", 6 * REPLY_MAX_BYTES + COMMAND_LIMIT)

    def deliver(self, subject, record, permit, reply, collect):
        deliver_source_review(subject, self.custody, record, permit, reply, collect)


async def run_window(
    subject, parent: Path, *, record_path: Path, record_sha256: str, selected,
    store: DedicatedSourceStore, controller: str, installation: str, boot: str,
    command, transfer, collect, placement,
):
    return await supervise(
        subject, parent, record_path=record_path, record_sha256=record_sha256,
        selected=selected, controller=controller, installation=installation, boot=boot,
        boundary=_Local(parent, store, transfer, command, placement), collect=collect,
    )


async def supervise(
    subject, parent, *, record_path, record_sha256, selected, controller,
    installation, boot, boundary, collect,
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
        grants = EffectiveGrants.model_validate(pins["grants"])
        if reissue(subject, record) != record.raw:
            raise ValueError("approval-subject")
        document = _verified_document(subject)
        if controller != pins["controller"]:
            raise ValueError("approval-controller")
        boundary.observe(boot, installation, pins["host_key_alias"])
        _check_park(parent)
        staged = boundary.transfer(document, request, pins["host_key_alias"])

        async def phase(name, *, directory=None, **fields):
            raw = json_bytes({"phase": name, "request": request.model_dump(mode="json"), **fields})
            response = await boundary.command(raw, staged=directory)
            if type(response) is not bytes or not 0 < len(response) <= COMMAND_LIMIT:
                raise ValueError("approval-response")
            result = parsed(response)
            if type(result) is not dict:
                raise ValueError("approval-response")
            return result

        prepared = await phase("prepare", directory=staged)
        if set(prepared) != {"window_id"}:
            raise ValueError("approval-preparation")
        if not isinstance(prepared["window_id"], str) or not re.fullmatch(
            "[a-f0-9]{32}", prepared["window_id"],
        ):
            raise ValueError("approval-window")
        window = prepared["window_id"]
        directory = boundary.register(window)
        try:
            observed = await phase("qualify", **prepared)
            revision = observed.pop("provider_revision", None)
            observed_store = observed.pop("store_pin", None)
            boundary.verify(observed_store)
            expected = review_pins(request, grants, pins["runtime"])
            if json_bytes(observed) != json_bytes(expected) or type(revision) is not str:
                raise ValueError("approval-observation")
            permit = guest.permit_for_directory(
                directory, request, record.sha256, record.not_after, grants=grants,
                revision=str(Digest(revision)),
                binding=boundary.binding.sealed.operator_binding_digest,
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
            with boundary.place(window, data):
                if (bounded(active, 64) != holder.encode("ascii")
                        or bounded(suspension, 64) != holder.encode("ascii")):
                    raise ValueError("approval-custody")
                _check_park(parent)
                result = await phase(
                    "run", **prepared, slot=claim[1], permit_sha256=sha(data),
                    revision=revision, approval_id=record.sha256, store_pin=observed_store,
                    expires_at=record.not_after.isoformat(),
                )
        finally:
            boundary.close(window)
    finally:
        # Retain active custody on uncertain withdrawal or a lost receipt.
        receipt = boundary.withdraw()
        _retain(parent / ("withdrawal-" + record.sha256), json_bytes(asdict(receipt)))
        if bounded(active, 64) != holder.encode("ascii") or boundary.uncertain:
            raise ValueError("approval-custody")
        active.unlink()
    # JSON may escape each reply byte as six ASCII characters.
    payload = boundary.payload(window, result, permit)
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
    boundary.deliver(subject, record, permit, reply, collect)
    if bounded(suspension, 64) != holder.encode("ascii"):
        raise ValueError("approval-suspended")
    suspension.unlink()
    return permit.run_id
