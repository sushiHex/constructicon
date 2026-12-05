"""Graph and task binding for one qualified READ comparison attempt.

The host's qualification authorization remains one run, lease and attempt.
This module computes what each authorization would bind and checks an existing
authorization. It has no host entry, permit writer or approval placement path.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, NonNegativeInt, model_validator

from constructicon.api._m9.comparison_protocol import (
    Arm,
    AttemptSpec,
    ComparisonPackage,
    Sha256,
    Status,
    treatment_instruction,
)
from constructicon.api._m9.component import atomic
from constructicon.api._m9.fixture import CASE, Case
from constructicon.core import control as control_law
from constructicon.core import identity as identity_law
from constructicon.core.address import ExecutionPath, RunId, ScopePath
from constructicon.core.component import CapabilityRequirement, ComponentDef
from constructicon.core.control import command_id_for, run_id_for_command
from constructicon.core.envelope import utc_now
from constructicon.core.errors import ContractViolation
from constructicon.core.executor import ExecutorFailure, ExecutorOutcome
from constructicon.core.grants import GrantRequest
from constructicon.core.graph import Graph, GraphNode, Ref
from constructicon.core.identity import Digest, canonical_json, digest
from constructicon.core.manifest import source_graph_hash_for
from constructicon.core.ports import Port
from constructicon.core.qualification import QUALIFICATION_OPERATION, QualificationAuthorization
from constructicon.core.refusal import RefusalCode
from constructicon.runtime.context import NodeContext, NodeImpl
from constructicon.substrate.executors.codex import (
    UNQUALIFIED_PREREQUISITES,
    CodexOperatorHandle,
    CodexOperatorProvider,
)
from constructicon.substrate.executors.codex_host import READ_GRANTS, READ_PROFILE

ACTOR_ID = "static:m9-comparison-reader"
CAPABILITY = "codex-operator"
BINDING = "executor"
NODE_ID = "diagnose"


class ReadAnswer(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    status: Status
    output: str | None
    output_bytes: NonNegativeInt | None
    reason: Literal["missing-text", "invalid-text", "output-limit", "requested-model"] | None = None
    execution_manifest: Sha256

    @model_validator(mode="after")
    def _retained_output(self) -> ReadAnswer:
        if self.output is not None and self.output_bytes != len(self.output.encode("utf-8")):
            raise ValueError("comparison answer byte count differs from retained text")
        if self.status == "success" and (self.output is None or self.reason is not None):
            raise ValueError("comparison success requires a text answer")
        return self


ATTEMPT = Port(
    name="attempt", type_id="constructicon.m9/ComparisonReadAttempt",
    schema_hash=str(digest("m9-comparison-read-schema", 1, AttemptSpec.model_json_schema())),
)
ANSWER = Port(
    name="answer", type_id="constructicon.m9/ComparisonReadAnswer",
    schema_hash=str(digest("m9-comparison-read-schema", 1, ReadAnswer.model_json_schema())),
)


def read_assembly_digest() -> Digest:
    """Identify the exact local assembly files. Installation must pin its own bytes."""
    return _ASSEMBLY_DIGEST


def read_grants_digest() -> Digest:
    return digest("m9-comparison-grants", 1, READ_GRANTS)


_LOCAL_SOURCES = (
    "comparison_read.py", "comparison_entry.py", "comparison_protocol.py", "comparison_run.py",
    "component.py", "fixture.py",
)
_ASSEMBLY_DIGEST = digest("m9-comparison-read-assembly", 1, {
    **{
        name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
        for name in _LOCAL_SOURCES
    },
    "core/control.py": hashlib.sha256(Path(control_law.__file__).read_bytes()).hexdigest(),
    "core/identity.py": hashlib.sha256(Path(identity_law.__file__).read_bytes()).hexdigest(),
})


def _idempotency_key(spec: AttemptSpec) -> str:
    return str(digest("m9-comparison-read-command", 1, spec))


def _run_id(key: str) -> RunId:
    return run_id_for_command(command_id_for(ACTOR_ID, QUALIFICATION_OPERATION, key))


def _check_spec(spec: AttemptSpec) -> None:
    if (
        spec.assembly_digest != str(read_assembly_digest())
        or spec.grants_digest != str(read_grants_digest())
        or spec.provider != CAPABILITY
        or spec.model != READ_GRANTS.model_selection.model
        or spec.deadline_seconds < READ_GRANTS.timeout_s
    ):
        raise ValueError("comparison attempt does not pin the fixed READ assembly")


def _bound_answer(outcome: ExecutorOutcome, spec: AttemptSpec, manifest: Digest) -> ReadAnswer:
    status: Status
    if isinstance(outcome, ExecutorFailure):
        status = "timeout" if outcome.error.kind == "timeout" else (
            "refused" if outcome.error.refusal else "failed"
        )
    else:
        status = outcome.status
    output = outcome.output
    if not isinstance(output, str):
        return ReadAnswer(
            status="failed" if status == "success" else status, output=None,
            output_bytes=None, reason="missing-text", execution_manifest=str(manifest),
        )
    try:
        size = len(output.encode("utf-8"))
    except UnicodeEncodeError:
        return ReadAnswer(status="failed", output=None, output_bytes=None, reason="invalid-text",
                          execution_manifest=str(manifest))
    if size > spec.max_output_bytes:
        return ReadAnswer(status="failed", output=None, output_bytes=size, reason="output-limit",
                          execution_manifest=str(manifest))
    if status == "success" and outcome.requested_model != spec.model:
        return ReadAnswer(status="failed", output=output, output_bytes=size,
                          reason="requested-model", execution_manifest=str(manifest))
    return ReadAnswer(status=status, output=output, output_bytes=size,
                      execution_manifest=str(manifest))


async def _answer(ctx: NodeContext, inputs: Mapping[str, Any], arm: Arm) -> Mapping[str, Any]:
    spec = AttemptSpec.model_validate_json(canonical_json(inputs[ATTEMPT.name]))
    case = Case.model_validate(inputs[CASE.name])
    _check_spec(spec)
    if (
        spec.arm != arm or spec.instruction != treatment_instruction(arm, case)
        or spec.input_digest != str(digest("m9-comparison-case-input", 1, case))
        or ctx.run_id != _run_id(_idempotency_key(spec))
        or ctx.grants != READ_GRANTS
    ):
        raise ContractViolation("comparison task differs from the authorized run",
                                refusal=(RefusalCode.PERMIT_RUN,))
    executor = ctx.capability(BINDING)
    if not isinstance(executor, CodexOperatorHandle):
        raise ContractViolation("comparison requires the qualified Codex READ handle",
                                refusal=(RefusalCode.PERMIT_CAPABILITY,))
    provider = executor.provider
    if (
        type(provider) is not CodexOperatorProvider
        or provider.unavailable_reasons != UNQUALIFIED_PREREQUISITES
        or provider.profile != READ_PROFILE
        or provider.catalog != ()
        or str(provider.identity.configuration_digest) != spec.configuration_digest
        or str(provider.identity.store.operator_binding_digest) != spec.generation
        or provider.qualification is None
        or provider.qualification.stage != "qualification-read"
        or provider.qualification.idempotency_key != _idempotency_key(spec)
        or provider.qualification.actor_id != ACTOR_ID
        or executor.context.path != ctx.path
        or str(executor.context.source_graph_hash) != spec.manifest
    ):
        raise ContractViolation("comparison provider or graph differs from the frozen attempt",
                                refusal=(RefusalCode.PERMIT_REVISION,))
    outcome = await executor.execute(spec.task(), workspace=None, grants=ctx.grants)
    answer = _bound_answer(outcome, spec, executor.context.manifest_hash)
    return {ANSWER.name: answer.model_dump(mode="json")}


async def baseline(ctx: NodeContext, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
    return await _answer(ctx, inputs, "baseline")


async def candidate(ctx: NodeContext, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
    return await _answer(ctx, inputs, "candidate")


baseline.__constructicon_adapter_revision__ = _ASSEMBLY_DIGEST  # type: ignore[attr-defined]
candidate.__constructicon_adapter_revision__ = _ASSEMBLY_DIGEST  # type: ignore[attr-defined]


def _definition(arm: Arm) -> tuple[ComponentDef, NodeImpl]:
    impl = baseline if arm == "baseline" else candidate
    definition, _ = atomic(
        f"constructicon.m9/comparison-read-{arm}", (CASE, ATTEMPT), (ANSWER,), impl,
    )
    return definition.model_copy(update={
        "capability_requirements": (CapabilityRequirement(alias=BINDING, kind="executor"),),
    }), impl


def read_graph(arm: Arm) -> Graph:
    definition, _ = _definition(arm)
    return Graph(
        name=f"m9-comparison-read-{arm}", inputs=(CASE, ATTEMPT), outputs=(ANSWER,),
        nodes=(GraphNode(id=NODE_ID, body=Ref(
            component=definition.name, version=str(definition.content_hash()),
            bind={BINDING: CAPABILITY}, grants=GrantRequest(
                posture=READ_GRANTS.posture, model=READ_GRANTS.model_selection.model,
                effort=READ_GRANTS.effort, allowed_tools=(), env_allowlist=(),
                network=READ_GRANTS.network, timeout_s=READ_GRANTS.timeout_s,
            ),
        )),),
    )


@dataclass(frozen=True)
class BoundReadAttempt:
    spec: AttemptSpec
    graph: Graph
    definition: ComponentDef
    implementation: NodeImpl
    case: Case
    source_graph_hash: Digest
    idempotency_key: str

    @property
    def scope(self) -> ScopePath:
        return ScopePath(segments=(self.graph.name, NODE_ID))

    @property
    def run_id(self) -> RunId:
        return _run_id(self.idempotency_key)

    @property
    def inputs(self) -> dict[str, Any]:
        return {CASE.name: self.case.model_dump(mode="json"),
                ATTEMPT.name: self.spec.model_dump(mode="json")}


def bound_read_attempt(package: ComparisonPackage, spec: AttemptSpec) -> BoundReadAttempt:
    if package.attempts()[spec.index - 1] != spec:
        raise ValueError("comparison attempt differs from the frozen package")
    _check_spec(spec)
    graph = read_graph(spec.arm)
    source = source_graph_hash_for(graph)
    if spec.manifest != str(source):
        raise ValueError("comparison arm does not pin the READ graph")
    definition, impl = _definition(spec.arm)
    case = package.exam.cases[(spec.index - 1) // 2].input
    return BoundReadAttempt(spec, graph, definition, impl, case, source, _idempotency_key(spec))


def require_read_permit(
    bound: BoundReadAttempt,
    authorization: QualificationAuthorization,
    *,
    revision: str,
    operator_binding_digest: Digest,
    now: datetime | None = None,
) -> None:
    if (
        authorization.stage != "qualification-read"
        or authorization.actor_id != ACTOR_ID
        or authorization.idempotency_key != bound.idempotency_key
        or authorization.max_epoch != 1
        or authorization.grants != READ_GRANTS
        or bound.spec.generation != str(operator_binding_digest)
        or not authorization.attempt_record
    ):
        raise ValueError("qualification permit does not bind this comparison attempt")
    journal, record = Path(authorization.journal), Path(authorization.attempt_record)
    if journal == record or any(not path.is_absolute() or path.resolve() != path
                               for path in (journal, record)):
        raise ValueError("comparison permit requires distinct canonical journal and attempt paths")
    faults = authorization.acquisition_faults(
        run_id=bound.run_id, path=ExecutionPath(scope=bound.scope), binding=BINDING,
        source_graph_hash=bound.source_graph_hash, capability_id=CAPABILITY, revision=revision,
        operator_binding_digest=operator_binding_digest, grants=READ_GRANTS, epoch=1,
        now=now if now is not None else utc_now(),
    )
    if faults:
        raise ValueError("; ".join(faults))
