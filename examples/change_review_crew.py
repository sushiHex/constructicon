"""A paired scripted review of one committed Python file."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from constructicon.api import Constructicon
from constructicon.api.control import ControlPlane
from constructicon.core.address import RunId
from constructicon.core.admission import AdmissionRejected
from constructicon.core.control import (
    RunResultPreviewV3,
    RunSubmission,
)
from constructicon.core.graph import Connection, Graph, GraphNode, Ref
from constructicon.core.identity import Digest, canonical_json, digest
from constructicon.core.manifest import CapabilityBinding, ExecutionManifest
from constructicon.core.run import RunStatus
from constructicon.sdk.std import ADVICE_REPLY, ADVICE_REQUEST, ADVISOR_CHANNEL, ADVISOR_COMPONENT
from examples.change_review import (
    ANALYSIS,
    CHANGE,
    CHANNEL_ID,
    OPERATOR,
    ReviewInput,
    checked,
    register,
)
from examples.change_review_batch import (
    MAX_ADVICE_BYTES,
    MAX_DETAIL_BYTES,
    _reply_for,
    bounded_response,
    elapsed_seconds,
    events_for,
    file_identity,
    prepare_batch,
    retained_request,
    wait_for_settlement,
)

ROOT_NAME = "python-change-review-crew"
INSPECTOR = "example/prepare-python-review"
ROLES = ("first", "second")
DEFAULT_CHANNELS = (CHANNEL_ID, CHANNEL_ID)


def crew_graph(
    versions: Mapping[str, Digest],
    channels: tuple[str, str] = DEFAULT_CHANNELS,
) -> Graph:
    """Pin one inspection and two independently addressed advice requests."""
    branches = []
    advice_ports = tuple(
        ADVICE_REPLY.model_copy(update={"name": f"advice_{role}"}) for role in ROLES
    )
    for role, channel, advice in zip(ROLES, channels, advice_ports, strict=True):
        advisor = Ref(
            component=ADVISOR_COMPONENT,
            version=str(versions[ADVISOR_COMPONENT]),
            bind={ADVISOR_CHANNEL: channel},
        )
        # Each branch has one source for its advice boundary. Its unique
        # exported name lets the root expose both replies without ambiguity.
        branches.append(
            GraphNode(
                id=role,
                body=Graph(
                    name=role,
                    nodes=(GraphNode(id="review", body=advisor),),
                    inputs=(ADVICE_REQUEST,),
                    outputs=(advice,),
                ),
            )
        )
    inspect = Ref(component=INSPECTOR, version=str(versions[INSPECTOR]))
    return Graph(
        name=ROOT_NAME,
        nodes=(GraphNode(id="inspect", body=inspect), *branches),
        connections=tuple(
            Connection(src="inspect", dst=role, map={"request": "inspect.request"})
            for role in ROLES
        ),
        inputs=(CHANGE,),
        outputs=(ANALYSIS, *advice_ports),
    )


def prepare_crew(repository: Path, before_commit: str, after_commit: str, path: str) -> ReviewInput:
    """Read one bounded whole Python file at both revisions before opening state."""
    if not path.endswith(".py"):
        raise ValueError("crew_path_invalid: select one committed Python file")
    prepared = prepare_batch(repository, before_commit, after_commit, (path,))
    change = next(iter(prepared.values()))
    if not isinstance(change, ReviewInput):
        raise ValueError("crew_input_invalid: expected whole-file review evidence")
    return change


def _validate_subject(change: ReviewInput) -> None:
    before, after = change.before_ref, change.after_ref
    if (
        len(before.paths) != 1
        or before.paths != after.paths
        or before.repository != after.repository
        or not before.paths[0].endswith(".py")
    ):
        raise ValueError("crew_input_invalid: expected one committed Python file at both revisions")


def _retained(
    system: Constructicon,
    control: ControlPlane,
    run_id: RunId,
) -> tuple[ReviewInput, ExecutionManifest, tuple[CapabilityBinding, ...]]:
    summary = checked(control.runs_status(OPERATOR, run_id))
    manifest = system.manifest_for_run(run_id)
    inputs = system.inputs_for_run(run_id)
    if (
        len(canonical_json(manifest).encode("utf-8")) > MAX_DETAIL_BYTES
        or manifest.manifest_hash != summary.manifest_hash
        or manifest.input_hash != summary.input_hash
        or digest("inputs", 1, inputs) != summary.input_hash
        or set(inputs) != {"change"}
    ):
        raise ValueError("crew_membership_invalid: inputs or manifest do not match the sealed run")
    change = ReviewInput.model_validate(inputs["change"])
    _validate_subject(change)
    versions = {ref.component: ref.resolved_version for ref in manifest.resolved_components}
    bindings = tuple(
        sorted(
            (binding for binding in manifest.capability_bindings if binding.channel is not None),
            key=lambda binding: binding.scope.segments,
        )
    )
    if (
        set(versions) != {INSPECTOR, ADVISOR_COMPONENT}
        or len(bindings) != 2
        or tuple(binding.scope.segments for binding in bindings)
        != tuple((ROOT_NAME, role, "review") for role in ROLES)
        or canonical_json(manifest.source_graph)
        != canonical_json(
            crew_graph(
                versions,
                (bindings[0].capability_id, bindings[1].capability_id),
            )
        )
    ):
        raise ValueError("crew_membership_invalid: run is outside the exact paired recipe")
    return change, manifest, bindings


def observe(system: Constructicon, control: ControlPlane, run_id: RunId) -> dict[str, Any]:
    """Read both branches from the sealed run and reveal answers together."""
    change, manifest, bindings = _retained(system, control, run_id)
    result = checked(control.runs_result(OPERATOR, run_id))
    assert isinstance(result, RunResultPreviewV3)
    events, through, partial = events_for(control, run_id)
    requests = [retained_request(control, run_id, binding, change) for binding in bindings]
    replies = [_reply_for(control, req[1]) if req else None for req in requests]
    reveal = all(replies)
    branches: list[dict[str, Any]] = []
    for role, binding, request, reply in zip(ROLES, bindings, requests, replies, strict=True):
        path = binding.scope.render()
        kinds = {event.kind for event in events if event.path == path}
        status = "unknown" if partial else "pending"
        if request:
            status = "parked" if "NodeParked" in kinds else "awaiting_advice"
        if reply:
            status = "reply_recorded"
        if result.status in {RunStatus.FAILED, RunStatus.CANCELLED}:
            status = "not_completed"
        if "NodeFailed" in kinds:
            status = "failed"
        if {"NodeCompleted", "NodeRestored"} & kinds:
            status = "succeeded"
        branches.append(
            {
                "role": role,
                "execution_path": path,
                "status": status,
                "request": request[0].model_dump(mode="json") if request else None,
                "reply_recorded": reply is not None,
                "reply_digest": str(reply[0].detail.digest) if reply else None,
                "reply": reply[0].model_dump(mode="json") if reveal and reply else None,
                "advice": reply[1].envelope.payload if reveal and reply else None,
            }
        )
    inspected = any(
        event.path == f"{ROOT_NAME}/inspect" and event.kind in {"NodeCompleted", "NodeRestored"}
        for event in events
    )
    if not reveal and (result.outputs or result.status is RunStatus.SUCCEEDED):
        raise ValueError("crew_reply_invalid: completed outputs lack both retained replies")
    path = change.after_ref.paths[0]
    return bounded_response(
        {
            "schema_version": 1,
            "run_id": str(run_id),
            "mapping_status": "complete",
            "partial": partial,
            "limitations": ["crew_events_partial: observation limit reached"] if partial else [],
            "through_event_seq": through,
            "elapsed_seconds": None if partial else elapsed_seconds(events, result),
            "resume_count": None
            if partial
            else sum(event.kind == "RunResumed" and event.path is None for event in events),
            "graph_hash": manifest.source_graph_hash.root,
            "manifest_hash": manifest.manifest_hash.root,
            "bindings": [binding.model_dump(mode="json") for binding in bindings],
            "branches": branches,
            "files": [
                {
                    "file_id": file_identity(change.after_ref.repository, path),
                    "path": path,
                    "before_ref": change.before_ref.model_dump(mode="json"),
                    "after_ref": change.after_ref.model_dump(mode="json"),
                    "status": result.status.value,
                    "analysis": change.model_dump(mode="json"),
                    "analysis_provenance": "completed_output" if inspected else "sealed_preflight",
                    "request": None,
                    "reply": None,
                    "advice": None,
                    "failures": [
                        event.payload
                        for event in events
                        if event.kind == "NodeFailed" and event.payload is not None
                    ],
                    "usage": {
                        "coverage": "unknown",
                        "reason": "scripted replies have no measured usage",
                    },
                }
            ],
            "result": result.model_dump(mode="json"),
        }
    )


async def _settle(
    system: Constructicon,
    control: ControlPlane,
    run_id: RunId,
    *,
    target: str | None = None,
) -> dict[str, Any]:
    settled = await wait_for_settlement(
        system, control, run_id, targets=(target,) if target else (),
    )
    observation = observe(system, control, run_id)
    observation["wait_status"] = "settled" if settled else "timed_out"
    if not settled:
        observation["partial"] = True
        observation["limitations"].append(
            "crew_wait_timeout: durable run retained; replay the original key"
        )
    return observation


async def submit(
    system: Constructicon,
    control: ControlPlane,
    change: ReviewInput,
    *,
    key: str,
    channels: tuple[str, str] = DEFAULT_CHANNELS,
) -> dict[str, Any]:
    _validate_subject(change)
    versions = await register(control)
    submission = checked(
        await control.runs_start(
            OPERATOR,
            proposal=crew_graph(versions, channels),
            inputs={"change": change.model_dump(mode="json")},
            idempotency_key=key,
        )
    )
    if isinstance(submission, AdmissionRejected):
        raise ValueError(f"crew_admission_rejected: {submission.model_dump_json()}")
    assert isinstance(submission, RunSubmission)
    response = await _settle(system, control, submission.run_id)
    response["submission"] = submission.model_dump(mode="json")
    return bounded_response(response)


async def reply(
    system: Constructicon,
    control: ControlPlane,
    run_id: RunId,
    *,
    request_id: Digest,
    advice: str,
    key: str,
) -> dict[str, Any]:
    if len(advice.encode("utf-8")) > MAX_ADVICE_BYTES:
        raise ValueError("crew_advice_bytes_exceeded: advice exceeds 4096 UTF-8 bytes")
    change, _, bindings = _retained(system, control, run_id)
    for binding in bindings:
        request = retained_request(control, run_id, binding, change)
        if request is not None and request[0].message_id == request_id:
            break
    else:
        raise ValueError("crew_request_not_in_run: select a retained request from this run")
    receipt = checked(
        await control.channels_reply(
            OPERATOR,
            message_id=request_id,
            payload=advice,
            idempotency_key=key,
        )
    )
    response = await _settle(system, control, run_id, target=binding.scope.render())
    response["reply"] = receipt.model_dump(mode="json", exclude={"detail"})
    return bounded_response(response)
