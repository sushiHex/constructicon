"""Credential-free composition of the comparison ledger and native READ controller."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Sequence
from pathlib import Path

from constructicon.api._m9.comparison_entry import _prepare, _Prepared
from constructicon.api._m9.comparison_protocol import (
    AttemptEvidence,
    AttemptSpec,
    ComparisonPackage,
)
from constructicon.api._m9.comparison_read import (
    ACTOR_ID,
    BINDING,
    CAPABILITY,
    ReadAnswer,
)
from constructicon.api._m9.comparison_run import ComparisonReport, run_comparison
from constructicon.api.control import ControlPlane
from constructicon.api.system import Constructicon
from constructicon.core.address import ExecutionPath
from constructicon.core.control import (
    ADMIN_SCOPE,
    OPERATE_SCOPE,
    AuthenticatedActor,
    RegistrationCommandResult,
    RunSubmission,
)
from constructicon.core.envelope import utc_now
from constructicon.core.identity import Digest, digest
from constructicon.core.run import RunStatus
from constructicon.core.workspace import acquisition_id_for
from constructicon.sdk.types import DefinitionBundle
from constructicon.substrate._lifetime import finish_owned
from constructicon.substrate.executors.codex import CodexOperatorProvider
from constructicon.substrate.executors.codex_host import READ_GRANTS
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.substrate.test_codex_adapter import ScriptedLauncher

_ACTOR = AuthenticatedActor(
    actor_id=ACTOR_ID, auth_method="static", scopes=frozenset({ADMIN_SCOPE, OPERATE_SCOPE}),
)


async def _execute(plan: _Prepared, spec: AttemptSpec) -> AttemptEvidence:
    started = utc_now()
    bound = plan.bound
    # Reserve a fresh journal before constructing the control plane. Its
    # startup must never recover unrelated or previously attempted work.
    with plan.journal.open("xb"):
        pass
    journal = SqliteJournal(plan.journal)
    system = Constructicon(
        journal=journal, root_grants=READ_GRANTS, capabilities={CAPABILITY: plan.provider},
        catalog={CAPABILITY: plan.descriptor},
    )
    control = ControlPlane(system=system, store=journal)
    try:
        await control.startup()
        registered = await control.registry_register(
            _ACTOR, definition=DefinitionBundle(bound.definition, bound.implementation),
            idempotency_key=f"{bound.idempotency_key}-register",
        )
        if (
            not isinstance(registered, RegistrationCommandResult)
            or registered.version != bound.definition.content_hash()
            or system.validate(bound.graph, bound.inputs).manifest_hash != plan.manifest
        ):
            raise ValueError("comparison registration or manifest differs from preflight")
        submitted = await control.runs_start(
            _ACTOR, proposal=bound.graph, inputs=bound.inputs,
            idempotency_key=bound.idempotency_key,
        )
        if not isinstance(submitted, RunSubmission) or submitted.run_id != bound.run_id:
            raise ValueError("comparison READ was not admitted")
        while True:
            record = journal.run_record(bound.run_id)
            if record is None:
                raise ValueError("comparison READ has no run record")
            if record.status not in (RunStatus.PENDING, RunStatus.RUNNING):
                break
            await asyncio.sleep(0.01)
    finally:
        await finish_owned(asyncio.create_task(control.shutdown()))

    path = ExecutionPath(scope=bound.scope)
    checkpoint = journal.checkpoint(bound.run_id, path)
    terminal = journal.latest_terminal_event(bound.run_id)
    origin = record.origin
    if (
        record.status is not RunStatus.SUCCEEDED or origin is None
        or (origin.kind, origin.effects, origin.capabilities, origin.actor_id)
        != ("start", "live", "normal", ACTOR_ID)
        or record.manifest_hash != plan.manifest or journal.run_inputs(bound.run_id) != bound.inputs
        or checkpoint is None or checkpoint.run_id != bound.run_id or checkpoint.path != path
        or checkpoint.input_hash != record.input_hash
        or checkpoint.resolved_version != bound.definition.content_hash()
        or set(checkpoint.outputs) != {"answer"} or terminal is None
    ):
        raise ValueError("comparison READ has no matching terminal checkpoint")
    envelope = checkpoint.outputs["answer"]
    if (envelope.run_id, envelope.path, envelope.port) != (bound.run_id, path, "answer"):
        raise ValueError("comparison answer belongs to a different invocation")
    answer = ReadAnswer.model_validate(envelope.payload)
    if answer.execution_manifest != str(plan.manifest):
        raise ValueError("comparison answer records a different execution manifest")
    output = b"" if answer.output is None else answer.output.encode("utf-8")
    if answer.output is not None and answer.output_bytes != len(output):
        raise ValueError("comparison answer size differs from the retained bytes")
    (lease,) = journal.capability_leases(bound.run_id)
    if (lease.path, lease.binding_id, lease.acquisition_epoch, lease.state, lease.disposition) != (
        path, BINDING, 1, "closed", "released",
    ):
        raise ValueError("comparison READ has no matching closed lease")
    permit = plan.provider.qualification
    attempt = json.loads(plan.attempt_record.read_bytes())
    if (
        permit is None or attempt["phase"] != "outcome" or attempt["epoch"] != 1
        or attempt["run_id"] != bound.run_id
        or attempt["authorization_id"] != permit.authorization_id
        or attempt["acquisition_id"] != acquisition_id_for(lease.lease_id, 1)
        or (answer.status == "success" and (
            attempt["dispatch"] != "completed" or attempt["facts"]["answer_bytes"] != len(output)
        ))
    ):
        raise ValueError("comparison READ has no matching native attempt outcome")
    return AttemptEvidence.capture(
        spec=spec, run_id=str(bound.run_id), execution_manifest=str(plan.manifest),
        checkpoint=str(digest("m9-comparison-terminal", 1, {
            "manifest": plan.manifest, "checkpoint": checkpoint, "terminal": terminal,
            "native_attempt": digest("m9-comparison-native-attempt", 1, attempt),
        })),
        status=answer.status, output=output, started_at=started, finished_at=utc_now(),
    )


async def run_qualified_comparison(
    directory: Path, package: ComparisonPackage, providers: Sequence[CodexOperatorProvider],
    *, expected_manifests: Sequence[Digest],
) -> ComparisonReport:
    """Exercise per-run READ permits through the credential-free wire peer."""
    if any(type(provider.launcher) is not ScriptedLauncher or provider.egress is not None
           for provider in providers):
        raise ValueError("comparison rehearsal requires the scripted native byte peer")
    package = ComparisonPackage.model_validate_json(package.model_dump_json())
    plans = _prepare(package, providers)
    if tuple(plan.manifest for plan in plans) != tuple(expected_manifests):
        raise ValueError("comparison manifests differ from the frozen preflight")
    occupied = (directory / "comparison.sqlite3").resolve()
    for plan in plans:
        for path in (plan.journal, plan.attempt_record):
            if path == occupied or os.path.lexists(path) or not path.parent.is_dir():
                raise FileExistsError("comparison requires fresh attempt custody")

    active: asyncio.Task[AttemptEvidence] | None = None

    async def dispatch(spec: AttemptSpec) -> AttemptEvidence:
        nonlocal active
        active = asyncio.current_task()
        try:
            return await _execute(plans[spec.index - 1], spec)
        except Exception:
            logging.getLogger(__name__).exception("test-only dispatch failed")
            raise

    try:
        return await run_comparison(directory, package, dispatch)
    finally:
        # The generic ledger rejects late evidence immediately. Join its
        # cancelled dispatch before returning control of this provider.
        if active is not None and not active.done():
            await finish_owned(asyncio.create_task(asyncio.wait((active,))))
