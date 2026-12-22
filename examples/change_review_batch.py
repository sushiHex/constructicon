"""Review at most sixteen explicitly selected committed Python files durably.

This trusted local entry composes the existing single-file review graph. It
executes no submitted source, calls no model, and keeps all durable authority
in the existing journal and ControlPlane. Status never starts recovery workers.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sqlite3
import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

if __name__ == "__main__" and not __package__:
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root), str(root / "src")]

from constructicon.api import Constructicon
from constructicon.api.control import ControlPlane
from constructicon.api.detail import MAX_DETAIL_BYTES as MAX_DETAIL_CHUNK_BYTES
from constructicon.core.address import ExecutionPath, RunId
from constructicon.core.channel import ChannelMessage, reply_message_id, request_message_id
from constructicon.core.control import (
    ChannelMessageSummary,
    ChannelReplyResult,
    ControlCode,
    ControlRejected,
    DetailRef,
    EventSummary,
    RunResultPreviewV3,
    RunSubmission,
    validate_idempotency_key,
)
from constructicon.core.errors import ContractViolation
from constructicon.core.graph import Graph, GraphNode
from constructicon.core.identity import Digest, canonical_json, digest, parse_json_value
from constructicon.core.manifest import CapabilityBinding, ExecutionManifest
from constructicon.core.run import TERMINAL_STATUS_EVENTS, RunStatus
from constructicon.substrate.journal.sqlite import SqliteJournal
from examples.change_review import (
    ADVICE_REPLY,
    ADVISOR_COMPONENT,
    CHANNEL_ID,
    OPERATOR,
    SOURCE_BYTES,
    ReviewInput,
    _committed_blob_size,
    _read_committed_blob,
    assemble,
    assemble_local,
    checked,
    compare_sources,
    oversized_blob_detail,
    register,
    review_graph,
    validate_review_commits,
)
from examples.change_review_added import (
    ADDED_COMPONENT,
    ADDED_SCOPE,
    AddedReviewInput,
    added_inspection,
    added_request,
    read_added,
)
from examples.change_review_batch_text import render_batch_text
from examples.change_review_handback_status import read_handback
from examples.change_review_inventory import inventory, local_diff, render_inventory_text
from examples.change_review_patch import (
    PATCH_COMPONENT,
    PatchReviewInput,
    patch_inspection,
    patch_request,
    read_patch,
    render_retained_patch,
)

MAX_FILES = 16
MAX_RESPONSE_BYTES = 256 * 1024
MAX_DETAIL_BYTES = 4 * 1024 * 1024
MAX_OBSERVATIONS = 10_000
MAX_ADVICE_BYTES = 4_096
WAIT_SECONDS = 180.0
POLL_SECONDS = 1.0
ROOT_NAME = "python-change-review-batch"
PREPARE_COMPONENT = "example/prepare-python-review"
BatchInput = ReviewInput | PatchReviewInput | AddedReviewInput
COMPLETED_EVENTS = {"NodeCompleted", "NodeRestored", "LoopCompleted", "LoopRestored"}
UNIT_EVENTS = COMPLETED_EVENTS | {
    "NodeStarted", "NodeFailed", "NodeParked", "NodeBlocked", "LoopFailed", "LoopParked",
    "LoopBlocked", "LoopPolicyExhausted", "LoopPolicyReobserved",
}
EXTRA_PREPARERS = {PATCH_COMPONENT: patch_inspection, ADDED_COMPONENT: added_inspection}


class _BatchJournal(SqliteJournal):
    def __init__(self, db: Path) -> None:
        self._view: sqlite3.Connection | None = None
        super().__init__(db)

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        if self._view is not None:
            yield self._view
        else:
            with super()._read() as connection:
                yield connection

    @contextmanager
    def observation(self) -> Iterator[None]:
        """Share one query-only view on this CLI instance. Never span an await."""
        previous = self._view
        with self._read() as connection:
            self._view = connection
            try:
                yield
            finally:
                self._view = previous


def assemble_batch(db: Path) -> tuple[Constructicon, ControlPlane, _BatchJournal]:
    journal = _BatchJournal(db)
    system, control = assemble_local(journal)
    return system, control, journal


def file_identity(repository: str, path: str) -> str:
    """A file's identity survives changes to its commits and batch position."""
    return "file_" + str(
        digest(
            "example-review-batch-file",
            1,
            {
                "repository": repository,
                "path": path,
            },
        )
    ).removeprefix("sha256:")


def prepare_batch(
    repository: Path,
    before_commit: str,
    after_commit: str,
    paths: Sequence[str],
    *,
    allow_local_patch: bool = False,
    allow_added: bool = False,
) -> dict[str, BatchInput]:
    """Validate every immutable blob before opening any application state."""
    if not 1 <= len(paths) <= MAX_FILES:
        raise ValueError(f"batch_file_count_invalid: select between 1 and {MAX_FILES} files")
    if len(set(paths)) != len(paths):
        raise ValueError("batch_path_duplicate: select each path once")
    if len(str(repository.resolve()).encode("utf-8")) > 4_096:
        raise ValueError("batch_repository_unbounded: repository locator exceeds 4096 bytes")
    validate_review_commits(repository, before_commit, after_commit)
    ordered_paths = sorted(paths)
    exclusions = []
    patch_paths = set()
    added_paths = set()
    refusal_code = "source_bytes_exceeded"
    for path in ordered_paths:
        for side, commit in (("before", before_commit), ("after", after_commit)):
            size = _committed_blob_size(repository, commit, path)
            if size is None:
                if side == "before" and allow_added and path.endswith(".py"):
                    added_paths.add(path)
                    continue
                refusal_code = "review_source_invalid"
                exclusions.append(f"{json.dumps(path)} at {side} revision {commit} is absent")
            elif size > SOURCE_BYTES:
                if allow_local_patch and path.endswith(".py") and path not in added_paths:
                    patch_paths.add(path)
                else:
                    exclusions.append(oversized_blob_detail(path, side, commit, size))
    if exclusions:
        message = "; ".join(exclusions)
        raise ValueError(f"{refusal_code}: {message}; batch refused before submission")

    changes: dict[str, BatchInput] = {}
    for path in ordered_paths:
        change: BatchInput
        if path in added_paths:
            change = read_added(repository, before_commit, after_commit, path)
        elif path in patch_paths:
            change, _ = read_patch(repository, before_commit, after_commit, path)
        else:
            before_ref, before = _read_committed_blob(repository, before_commit, path)
            after_ref, after = _read_committed_blob(repository, after_commit, path)
            change = ReviewInput(
                **compare_sources(before, after).model_dump(),
                before_ref=before_ref,
                after_ref=after_ref,
            )
        identity = file_identity(change.before_ref.repository, path)
        if identity in changes:
            raise ValueError("batch_file_identity_collision: distinct paths have one identity")
        changes[identity] = change
    return changes


def _prepare_component(change: BatchInput) -> str:
    if isinstance(change, AddedReviewInput):
        return ADDED_COMPONENT
    if isinstance(change, PatchReviewInput):
        return PATCH_COMPONENT
    return PREPARE_COMPONENT


def batch_graph(versions: Mapping[str, Digest], files: Mapping[str, BatchInput]) -> Graph:
    """Rename boundaries only; each child remains the existing review_graph."""
    nodes = []
    inputs = []
    outputs = []
    for identity in sorted(files, key=lambda key: files[key].after_ref.paths[0]):
        prepare = EXTRA_PREPARERS.get(_prepare_component(files[identity]))
        graph = review_graph(versions, prepare=prepare() if prepare is not None else None)
        incoming = graph.inputs[0].model_copy(update={"name": f"change_{identity}"})
        analysis = graph.outputs[0].model_copy(update={"name": f"analysis_{identity}"})
        advice = ADVICE_REPLY.model_copy(update={"name": f"advice_{identity}"})
        child = graph.model_copy(
            update={
                "inputs": (incoming,),
                "outputs": (analysis, advice),
            }
        )
        nodes.append(GraphNode(id=identity, body=child))
        inputs.append(incoming)
        outputs.extend((analysis, advice))
    return Graph(name=ROOT_NAME, nodes=tuple(nodes), inputs=tuple(inputs), outputs=tuple(outputs))


def read_detail(control: ControlPlane, reference: DetailRef) -> Any:
    """Follow public digest-bound cursors, with a cumulative UTF-8 byte limit."""
    cursor = None
    parts = []
    consumed = 0
    while True:
        chunk = checked(
            control.details_read(
                OPERATOR,
                reference,
                cursor=cursor,
                max_bytes=MAX_DETAIL_CHUNK_BYTES,
            )
        )
        if chunk.total_bytes > MAX_DETAIL_BYTES:
            raise ValueError("batch_detail_bytes_exceeded: detail exceeds the 4 MiB read limit")
        raw = chunk.text.encode("utf-8")
        if (
            chunk.uri != reference.uri
            or chunk.digest != reference.digest
            or chunk.offset != consumed
            or consumed + len(raw) > MAX_DETAIL_BYTES
        ):
            raise ValueError(
                "batch_detail_invalid: detail chunks contradict their reference or offset"
            )
        parts.append(chunk.text)
        consumed += len(raw)
        cursor = chunk.next_cursor
        if cursor is None:
            if consumed != chunk.total_bytes:
                raise ValueError(
                    "batch_detail_invalid: detail ended before its declared byte count"
                )
            return json.loads("".join(parts))


def retained_batch(
    system: Constructicon,
    control: ControlPlane,
    run_id: RunId,
) -> tuple[dict[str, BatchInput], ExecutionManifest]:
    """Recover mapping from public durable inputs, including a prepared command.

    The trusted local transport owns this assembled system. inputs_for_run is
    its existing public read API; using it avoids a second ledger and still
    works before the first RunStarted event or command completion exists.
    Every mutation continues through ControlPlane.
    """
    summary = checked(control.runs_status(OPERATOR, run_id))
    # Public local reads avoid re-resolving the entire manifest on every
    # 16 KiB detail page. The seal still comes from the authorized summary.
    manifest = system.manifest_for_run(run_id)
    if len(canonical_json(manifest).encode("utf-8")) > MAX_DETAIL_BYTES:
        raise ValueError("batch_detail_bytes_exceeded: manifest exceeds the 4 MiB read limit")
    inputs = system.inputs_for_run(run_id)
    if (
        digest("inputs", 1, inputs) != summary.input_hash
        or manifest.input_hash != summary.input_hash
        or manifest.manifest_hash != summary.manifest_hash
    ):
        raise ValueError("batch_inputs_invalid: retained inputs contradict the sealed run")
    if not 1 <= len(inputs) <= MAX_FILES:
        raise ValueError("batch_membership_invalid: run does not contain a bounded review batch")
    files: dict[str, BatchInput] = {}
    subject = None
    for name, raw in inputs.items():
        change: BatchInput
        if isinstance(raw, Mapping) and raw.get("scope") == ADDED_SCOPE:
            change = AddedReviewInput.model_validate(raw)
        elif isinstance(raw, Mapping) and "patch_sha256" in raw:
            change = PatchReviewInput.model_validate(raw)
        else:
            change = ReviewInput.model_validate(raw)
        before, after = change.before_ref, change.after_ref
        if (
            len(before.paths) != 1
            or before.paths != after.paths
            or before.repository != after.repository
        ):
            raise ValueError(
                "batch_membership_invalid: each review must select one consistent file"
            )
        path = before.paths[0]
        special_input = isinstance(change, (PatchReviewInput, AddedReviewInput))
        # Enforce the same path boundary without reading the repository again.
        if (
            not path
            or len(path) > 200
            or path.startswith("/")
            or ":" in path
            or "\\" in path
            or any(part in {"", ".", ".."} for part in path.split("/"))
            or (special_input and not path.endswith(".py"))
        ):
            raise ValueError("batch_membership_invalid: retained path is not canonical")
        current = (before.repository, before.commit, after.commit)
        if subject is not None and current != subject:
            raise ValueError("batch_membership_invalid: reviews do not share a commit pair")
        subject = current
        identity = file_identity(before.repository, path)
        if name != f"change_{identity}" or identity in files:
            raise ValueError("batch_membership_invalid: retained input has the wrong file identity")
        files[identity] = change
    versions = {}
    for resolution in manifest.resolved_components:
        previous = versions.setdefault(resolution.component, resolution.resolved_version)
        if previous != resolution.resolved_version:
            raise ValueError("batch_membership_invalid: review children use inconsistent pins")
    preparers = {_prepare_component(change) for change in files.values()}
    if set(versions) != preparers | {ADVISOR_COMPONENT}:
        raise ValueError(
            "batch_membership_invalid: run contains components outside the review batch"
        )
    if canonical_json(batch_graph(versions, files)) != canonical_json(manifest.source_graph):
        raise ValueError("batch_membership_invalid: run is not the exact review batch composition")
    return dict(sorted(files.items(), key=lambda item: item[1].after_ref.paths[0])), manifest


def events_for(control: ControlPlane, run_id: RunId) -> tuple[list[EventSummary], int, bool]:
    cursor = None
    events = []
    through = 0
    while True:
        page = checked(control.runs_events(OPERATOR, run_id, cursor=cursor, limit=100))
        through = page.through_seq
        events.extend(page.items)
        cursor = page.page.next_cursor
        if cursor is None:
            return events, through, False
        if len(events) >= MAX_OBSERVATIONS:
            return events, through, True


def current_events(events: Sequence[EventSummary]) -> dict[str, EventSummary]:
    """The event that decides each unit's state now, by path without loop iterations.

    A new attempt runs every unfinished unit again, so it supersedes an earlier
    start, park or failure. A completion survives because its checkpoint does.
    """
    current: dict[str, EventSummary] = {}
    for event in events:
        if event.kind in {"RunStarted", "RunResumed", "RunReclaimed"}:
            current = {path: e for path, e in current.items() if e.kind in COMPLETED_EVENTS}
        elif event.path is not None and event.kind in UNIT_EVENTS:
            current[re.sub(r"(\[\d+\])+$", "", event.path)] = event
    return current


def requests_for(
    control: ControlPlane,
    run_id: RunId,
    files: Mapping[str, BatchInput],
    manifest: ExecutionManifest,
) -> tuple[dict[str, tuple[ChannelMessageSummary, ChannelMessage]], bool]:
    """At most one addressed lookup per file, independent of inbox history."""
    requests: dict[str, tuple[ChannelMessageSummary, ChannelMessage]] = {}
    for identity, change in files.items():
        bindings = [
            binding
            for binding in manifest.capability_bindings
            if binding.scope.segments == (ROOT_NAME, identity, "review")
            and binding.capability_id == CHANNEL_ID
            and binding.channel is not None
        ]
        if len(bindings) != 1:
            raise ValueError("batch_request_invalid: file has no unique sealed advisor channel")
        pair = retained_request(control, run_id, bindings[0], change)
        if pair:
            requests[identity] = pair
    return requests, False


def retained_request(
    control: ControlPlane, run_id: RunId, binding: CapabilityBinding, change: BatchInput,
) -> tuple[ChannelMessageSummary, ChannelMessage] | None:
    """Read one exact addressed request after the caller verifies its recipe."""
    channel = binding.channel
    assert channel is not None
    path = ExecutionPath(scope=binding.scope)
    # This is the same identity function the producer uses in
    # runtime/walker.py:208 (_intent), never a second ID law.
    message_id = request_message_id(
        run_id=run_id,
        path=path,
        channel_id=binding.capability_id,
        channel_revision=binding.revision,
        lane=channel.endpoint.lane,
        interaction=channel.endpoint.interaction,
        port=channel.port,
    )
    item = control.channels_message(OPERATOR, message_id)
    if isinstance(item, ControlRejected):
        if len(item.faults) == 1 and item.faults[0].code is ControlCode.CHANNEL_MESSAGE_UNKNOWN:
            return None
        checked(item)
    message = ChannelMessage.model_validate(read_detail(control, item.detail))
    if isinstance(change, AddedReviewInput):
        expected = added_request(change)
    elif isinstance(change, PatchReviewInput):
        expected = patch_request(change)
    else:
        expected = {
            "question": "What tests or follow-up does this change need?",
            "analysis": change.model_dump(mode="json"),
        }
    if (
        message.message_id != message_id
        or message.envelope.run_id != run_id
        or message.envelope.path != path
        or message.kind != "request"
        or message.channel_id != binding.capability_id
        or canonical_json(message.envelope.payload) != canonical_json(expected)
    ):
        raise ValueError(
            "batch_request_invalid: request does not match its retained file input"
        )
    return item, message


def _reply_for(
    control: ControlPlane,
    request: ChannelMessage,
) -> tuple[ChannelMessageSummary, ChannelMessage] | None:
    if request.reply_port is None:
        raise ValueError("batch_request_invalid: advice request has no pinned reply port")
    identity = reply_message_id(request_id=request.message_id, reply_port=request.reply_port)
    summary = control.channels_message(OPERATOR, identity)
    if isinstance(summary, ControlRejected):
        if (
            len(summary.faults) == 1
            and summary.faults[0].code is ControlCode.CHANNEL_MESSAGE_UNKNOWN
        ):
            return None
        checked(summary)
    message = ChannelMessage.model_validate(read_detail(control, summary.detail))
    if (
        message.kind != "reply"
        or message.reply_to != request.message_id
        or message.envelope.run_id != request.envelope.run_id
        or message.envelope.path != request.envelope.path
    ):
        raise ValueError("batch_reply_invalid: retained reply contradicts its request")
    return summary, message


def bounded_response(response: dict[str, Any]) -> dict[str, Any]:
    """Omit payloads explicitly when the public response limit binds."""
    # main prints one trailing LF; it is part of the public byte bound too.
    if len(canonical_json(response).encode("utf-8")) + 1 <= MAX_RESPONSE_BYTES:
        return response
    response["partial"] = True
    response["limitations"].append(
        "batch_response_bytes_exceeded: payloads omitted; follow detail references"
    )
    for item in response["files"]:
        for field in ("analysis", "advice"):
            if item[field] is not None:
                item[field] = None
                item.setdefault("omitted", []).append(field)
    if len(canonical_json(response).encode("utf-8")) + 1 > MAX_RESPONSE_BYTES:
        raise ValueError("batch_response_unbounded: metadata exceeds the 256 KiB response limit")
    return response


def elapsed_seconds(events: Sequence[EventSummary], result: RunResultPreviewV3) -> float | None:
    """Journal wall time including waits, only for a matching final event cut."""
    if not events or result.status not in {RunStatus.SUCCEEDED, RunStatus.CANCELLED}:
        return None
    first, last = events[0], events[-1]
    if (
        first.kind != "RunStarted" or first.path is not None
        or last.kind != TERMINAL_STATUS_EVENTS[result.status] or last.path is not None
        or first.run_id != result.run_id or last.run_id != result.run_id
        or last.seq != result.metering.through_event_seq
        or last.created_at < first.created_at
    ):
        return None
    return (last.created_at - first.created_at).total_seconds()


def observe(system: Constructicon, control: ControlPlane, run_id: RunId) -> dict[str, Any]:
    files, manifest = retained_batch(system, control, run_id)
    events, through, events_partial = events_for(control, run_id)
    requests, inbox_partial = requests_for(control, run_id, files, manifest)
    result = checked(control.runs_result(OPERATOR, run_id))
    assert isinstance(result, RunResultPreviewV3)
    response: dict[str, Any] = {
        "schema_version": 1,
        "run_id": str(run_id),
        "mapping_status": "complete",
        "partial": events_partial or inbox_partial,
        "limitations": [],
        "through_event_seq": through,
        "elapsed_seconds": None if events_partial else elapsed_seconds(events, result),
        "resume_count": None if events_partial else sum(
            event.kind == "RunResumed" and event.path is None for event in events
        ),
        "files": [],
        "result": result.model_dump(mode="json"),
    }
    if events_partial:
        response["limitations"].append("batch_events_partial: observation limit reached")
    if inbox_partial:
        response["limitations"].append("batch_inbox_partial: observation limit reached")
    outputs = {}
    if result.status is RunStatus.SUCCEEDED and result.detail is not None:
        outputs = read_detail(control, result.detail)["outputs"]
    current = {path: event.kind for path, event in current_events(events).items()}
    for identity, change in files.items():
        prefix = f"{ROOT_NAME}/{identity}/"
        inspect_kind, review_kind = (current.get(prefix + node) for node in ("inspect", "review"))
        # Every failure in the history stays visible, including one a later attempt recovered.
        failures = [
            event.payload
            for event in events
            if event.path and event.path.startswith(prefix)
            and event.kind == "NodeFailed" and event.payload is not None
        ]
        request_pair = requests.get(identity)
        reply_pair = _reply_for(control, request_pair[1]) if request_pair else None
        status = "unknown" if events_partial else "pending"
        if request_pair is not None:
            status = "parked" if review_kind == "NodeParked" else "awaiting_advice"
        if reply_pair is not None:
            status = "reply_recorded"
        if result.status in {RunStatus.FAILED, RunStatus.CANCELLED}:
            status = "not_completed"
        if "NodeFailed" in {inspect_kind, review_kind}:
            status = "failed"
        if review_kind in COMPLETED_EVENTS or result.status is RunStatus.SUCCEEDED:
            status = "succeeded"
        response["files"].append(
            {
                "file_id": identity,
                "path": change.after_ref.paths[0],
                "before_ref": change.before_ref.model_dump(mode="json"),
                "after_ref": change.after_ref.model_dump(mode="json"),
                "status": status,
                "analysis": outputs.get(f"analysis_{identity}", change.model_dump(mode="json")),
                "analysis_provenance": (
                    "completed_output"
                    if inspect_kind in COMPLETED_EVENTS or result.status is RunStatus.SUCCEEDED
                    else "sealed_preflight"
                ),
                "request": request_pair[0].model_dump(mode="json") if request_pair else None,
                "reply": reply_pair[0].model_dump(mode="json") if reply_pair else None,
                "advice": outputs.get(
                    f"advice_{identity}", (reply_pair[1].envelope.payload if reply_pair else None)
                ),
                "failures": failures,
                "usage": {
                    "coverage": "unknown",
                    "reason": "run metering is not attributed per file",
                },
            }
        )
        if isinstance(change, PatchReviewInput):
            # Keep evidence scope visible even if the bounded response omits analysis.
            response["files"][-1]["evidence_partial"] = change.evidence_partial
            response["files"][-1]["evidence_scope"] = change.scope
        elif isinstance(change, AddedReviewInput):
            response["files"][-1]["evidence_scope"] = change.scope
    return bounded_response(response)


def observe_handback(
    control: ControlPlane, response: dict[str, Any], report_path: Path, pin: str,
) -> dict[str, Any]:
    report = read_handback(report_path, pin)
    reply = report.reply_command
    command_id = reply.command.command_id
    file = next((item for item in response["files"] if item["file_id"] == report.file_id), None)
    if file is not None and file.get("evidence_partial") is True:
        raise ValueError("batch_patch_human_only: native handback requires full source facts")
    if file is not None and file.get("evidence_scope") == ADDED_SCOPE:
        raise ValueError("batch_added_human_only: native handback requires two committed files")
    # Handback copies its checked selection and reply in
    # scripts/ops/change_review_batch_reply.py:183-189. The command ID format
    # comes from src/constructicon/core/control.py:1435-1442.
    if (
        report.batch_root.run_id != response["run_id"]
        or file is None or file["request"] is None or file["reply"] is None
        or file["request"]["message_id"] != str(report.request_id)
        or reply.request_id != report.request_id
        or file["reply"]["message_id"] != str(reply.message_id)
        or file["reply"]["detail"] != reply.detail.model_dump(mode="json")
        or re.fullmatch(r"cmd-[0-9a-f]{64}", command_id) is None
    ):
        raise ValueError("batch_handback_reply_mismatch")
    # The public command view in src/constructicon/api/_control_queries.py:373-384
    # returns the lifecycle, actor and exact detail reference.
    command = control.commands_status(OPERATOR, command_id)
    if (
        isinstance(command, ControlRejected) or command.operation != "channels_reply"
        or command.actor_id != OPERATOR.actor_id or command.state != "committed"
        or command.detail is None
    ):
        raise ValueError("batch_handback_command_mismatch")
    completed = ChannelReplyResult.model_validate(read_detail(control, command.detail)["response"])
    # src/constructicon/api/_control_commands.py:1352-1362 commits the
    # original result with replayed=False. Strip only the replay marker.
    if completed != reply.model_copy(update={
        "command": reply.command.model_copy(update={"replayed": False}),
    }):
        raise ValueError("batch_handback_command_mismatch")

    window = report.native_window
    return {
        "source": "pinned_operator_handback",
        "report_sha256": pin,
        "file_id": report.file_id,
        "request_id": str(report.request_id),
        "reply_message_id": str(reply.message_id),
        "reply_command_id": command_id,
        "native_run_id": window.run_id,
        "accepted_read_sha256": window.accepted_read_sha256,
        "metering": window.metering.model_dump(mode="json", exclude={"detail"}),
        "backend_request_count": None,
        "backend_request_count_coverage": "unknown",
    }


async def wait_for_settlement(
    system: Constructicon,
    control: ControlPlane,
    run_id: RunId,
    *,
    file_ids: Sequence[str] = (),
    targets: Sequence[str] = (),
) -> bool:
    """Observe bounded settlement without repeatedly rendering manifest details.

    run_state is the existing public durable projection (api/system.py:539),
    including journal-derived liveness. Its read still validates the run, so
    coarse polling gives the existing worker time between observations.
    """
    deadline = asyncio.get_running_loop().time() + WAIT_SECONDS
    target_paths = set(targets) | {f"{ROOT_NAME}/{identity}/review" for identity in file_ids}
    while True:
        state = system.run_state(run_id)
        if state is None:
            raise ValueError("batch_run_unknown: admitted run has no durable state")
        if state.status in {RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED}:
            return True
        if state.status is RunStatus.PARKED:
            if not target_paths:
                return True
            # Read target evidence only after parking. A reply may initially
            # observe the old PARKED state before its worker starts; it must
            # not return until the target completed and the root settled.
            events, _through, partial = events_for(control, run_id)
            completed = {
                event.path for event in events
                if event.kind in {"NodeCompleted", "NodeRestored", "NodeFailed"}
            }
            if target_paths <= completed:
                # Join the current root transition after the event read, as a
                # node checkpoint itself precedes terminal/parking closure.
                current = system.run_state(run_id)
                if current is not None and current.status in {
                    RunStatus.PARKED,
                    RunStatus.SUCCEEDED,
                    RunStatus.FAILED,
                    RunStatus.CANCELLED,
                }:
                    return True
            if partial:
                return False
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            return False
        await asyncio.sleep(min(POLL_SECONDS, remaining))


def read_replies(path: Path) -> list[dict[str, str]]:
    with path.open("rb") as stream:
        raw = stream.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("batch_replies_too_large: maximum 256 KiB")
    try:
        rows = parse_json_value(raw.decode("utf-8"))
    except RecursionError as exc:
        raise ValueError("batch_replies_invalid: excessive nesting") from exc
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_FILES:
        raise ValueError("batch_replies_invalid: expected 1 to 16 replies")
    files: set[str] = set()
    keys: set[str] = set()
    for row in rows:
        if (
            not isinstance(row, dict) or set(row) != {"file_id", "advice", "key"}
            or not all(isinstance(value, str) for value in row.values())
        ):
            raise ValueError("batch_replies_invalid: expected file_id, advice and key strings")
        validate_idempotency_key(row["key"])
        row["key"].encode("utf-8")
        if row["file_id"] in files or row["key"] in keys:
            raise ValueError("batch_replies_duplicate: file IDs and keys must each be unique")
        files.add(row["file_id"])
        keys.add(row["key"])
    return rows


async def execute(args: argparse.Namespace) -> dict[str, Any]:
    files = None
    rows = []
    if args.command == "submit":
        files = prepare_batch(
            args.repository, args.before_commit, args.after_commit, args.path,
            allow_local_patch=getattr(args, "allow_local_patch", False),
            allow_added=getattr(args, "allow_added", False),
        )
    elif args.command == "reply":
        rows = [dict(file_id=args.file_id, advice=args.advice, key=args.key)]
    elif args.command == "reply-many":
        rows = read_replies(args.replies)
    if any(len(row["advice"].encode("utf-8")) > MAX_ADVICE_BYTES for row in rows):
        raise ValueError("batch_advice_bytes_exceeded: advice exceeds 4096 UTF-8 bytes")
    report_path = getattr(args, "handback", None)
    report_pin = getattr(args, "handback_sha256", None)
    if (report_path is None) != (report_pin is None):
        raise ValueError("batch_handback_requires_path_and_pin")
    db = args.state / "review.db"
    if files is None and not db.is_file():
        raise ValueError("review_store_missing: submit a review batch first")
    if files is not None:
        args.state.mkdir(parents=True, exist_ok=True)
    system, control, journal = assemble_batch(db)
    submission = None
    replies = []
    settled = None
    try:
        if files is not None:
            # Discover the assembled vocabulary; exact retained refs need no
            # stable promotion.
            system.describe()
            required = {_prepare_component(change) for change in files.values()}
            preparers = tuple(
                prepare() for name, prepare in EXTRA_PREPARERS.items() if name in required
            )
            versions = await register(control, *preparers)
            submission = checked(
                await control.runs_start(
                    OPERATOR,
                    proposal=batch_graph(versions, files),
                    inputs={
                        f"change_{identity}": change.model_dump(mode="json")
                        for identity, change in files.items()
                    },
                    idempotency_key=args.key,
                )
            )
            if not isinstance(submission, RunSubmission):
                raise ValueError(f"batch_admission_rejected: {submission.model_dump_json()}")
            run_id = submission.run_id
            settled = await wait_for_settlement(system, control, run_id)
        else:
            run_id = RunId(args.run_id)
        if rows:
            retained, manifest = retained_batch(system, control, run_id)
            identities = [row["file_id"] for row in rows]
            if not retained.keys() >= set(identities):
                raise ValueError("batch_file_unknown: select a file_id returned by this batch")
            requests, partial = requests_for(
                control, run_id,
                {identity: retained[identity] for identity in identities}, manifest,
            )
            if len(requests) != len(rows):
                code = "batch_inbox_partial" if partial else "batch_request_missing"
                raise ValueError(f"{code}: no retained request was observed for this file")
            # Each command commits independently. Let ControlPlane decide replay
            # and conflicts, then wait once for the whole selected set.
            for row in rows:
                identity = row["file_id"]
                reply = checked(
                    await control.channels_reply(
                        OPERATOR,
                        message_id=requests[identity][0].message_id,
                        payload=row["advice"],
                        idempotency_key=row["key"],
                    )
                )
                replies.append(reply.model_dump(mode="json"))
            settled = await wait_for_settlement(system, control, run_id, file_ids=identities)
        with journal.observation():
            response = observe(system, control, run_id)
            if args.command == "status":
                response["native_handback"] = (
                    observe_handback(control, response, report_path, report_pin)
                    if report_path is not None else None
                )
        if submission is not None:
            response["submission"] = submission.model_dump(mode="json")
        if args.command == "reply":
            response["reply"] = replies[0]
        elif args.command == "reply-many":
            response["replies"] = [
                {"file_id": identity, **result}
                for identity, result in zip(identities, replies, strict=True)
            ]
        if settled is not None:
            response["wait_status"] = "settled" if settled else "timed_out"
            if not settled:
                response["partial"] = True
                response["limitations"].append(
                    "batch_wait_timeout: durable run retained; inspect status or replay the "
                    "original command with the same key"
                )
        return bounded_response(response)
    finally:
        await control.shutdown()


async def retained_local_diff(state: Path, run_id: RunId, file_id: str) -> str:
    db = state / "review.db"
    if not db.is_file():
        raise ValueError("review_store_missing: submit a review batch first")
    system, control = assemble(db)
    try:
        retained, _ = retained_batch(system, control, run_id)
        change = retained.get(file_id)
        if not isinstance(change, PatchReviewInput):
            raise ValueError("batch_patch_file_required: select a retained local-patch file_id")
        return render_retained_patch(change)
    finally:
        await control.shutdown()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, help="required for all run commands")
    parser.add_argument("--format", choices=("json", "text"), default="json")
    commands = parser.add_subparsers(dest="command", required=True)
    submit = commands.add_parser(
        "submit", help="compare explicit committed files and park for advice"
    )
    submit.add_argument("--repository", type=Path, required=True)
    submit.add_argument("--before-commit", required=True)
    submit.add_argument("--after-commit", required=True)
    submit.add_argument("--path", action="append", required=True)
    submit.add_argument("--key", required=True)
    submit.add_argument("--allow-local-patch", action="store_true",
                        help="allow bounded local patch evidence for oversized two-sided files")
    submit.add_argument("--allow-added", action="store_true",
                        help="allow after-only evidence for added Python files in local review")
    status = commands.add_parser("status", help="read retained state without starting recovery")
    status.add_argument("--run-id", required=True)
    status.add_argument("--handback", type=Path, help="one retained operator handback JSON")
    status.add_argument("--handback-sha256", help="trusted SHA-256 of the handback file")
    status.add_argument("--local-diff", metavar="FILE_ID", help="show one retained patch locally")
    reply = commands.add_parser(
        "reply", help="advise one retained file as the fixed local operator"
    )
    reply.add_argument("--run-id", required=True)
    reply.add_argument("--file-id", required=True)
    reply.add_argument("--advice", required=True)
    reply.add_argument("--key", required=True)
    many = commands.add_parser("reply-many", help="deliver independently keyed replies in order")
    many.add_argument("--run-id", required=True)
    many.add_argument("--replies", type=Path, required=True,
                      help="JSON array of file_id, advice, key")
    inspect = commands.add_parser("inventory", help="list changed committed Python paths locally")
    inspect.add_argument("--local-diff", metavar="PATH", help="show one local patch in text mode")
    inspect.add_argument("--repository", type=Path, required=True)
    inspect.add_argument("--before-commit", required=True)
    inspect.add_argument("--after-commit", required=True)
    try:
        args = parser.parse_args(argv)
        if args.command == "inventory":
            report = inventory(args.repository, args.before_commit, args.after_commit)
            output = (
                render_inventory_text(report) if args.format == "text"
                else canonical_json(report) + "\n"
            ).encode("utf-8")
            if args.local_diff is not None:
                if args.format != "text":
                    parser.error("--local-diff requires --format text")
                output += local_diff(args.repository, report, args.local_diff).encode("ascii")
            if len(output) > MAX_RESPONSE_BYTES:
                raise ValueError("inventory_response_unbounded: report exceeds 256 KiB")
            sys.stdout.buffer.write(output)
            return 0
        if args.state is None:
            parser.error("--state is required for submit, status, reply and reply-many")
        if args.command == "status" and args.local_diff is not None:
            if (
                args.format != "text"
                or args.handback is not None
                or args.handback_sha256 is not None
            ):
                parser.error("status --local-diff requires --format text and no handback")
            patch = asyncio.run(
                retained_local_diff(args.state, RunId(args.run_id), args.local_diff)
            )
            sys.stdout.buffer.write(patch.encode("ascii"))
            return 0
        response = asyncio.run(execute(args))
        # Write the protocol bytes directly: a Windows text wrapper may expand
        # LF to CRLF and violate the byte bound checked by bounded_response.
        output = (
            render_batch_text(response)
            if args.format == "text"
            else canonical_json(response) + "\n"
        )
        sys.stdout.buffer.write(output.encode("utf-8"))
        if response["result"]["status"] in {"failed", "cancelled"}:
            return 1
        return 2 if response.get("wait_status") == "timed_out" else 0
    except ContractViolation as exc:
        print(
            json.dumps({"error": str(exc), "refusal": [str(code) for code in exc.refusal]}),
            file=sys.stderr,
        )
        return 1
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
