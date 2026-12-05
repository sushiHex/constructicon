"""Execute one qualified READ and independently reconstruct retained comparison evidence."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from constructicon.api._m9.comparison_entry import _Prepared
from constructicon.api._m9.comparison_protocol import (
    AttemptEvidence,
    AttemptSpec,
    ComparisonPackage,
    ComparisonScore,
    score_comparison,
)
from constructicon.api._m9.comparison_read import (
    ACTOR_ID,
    BINDING,
    CAPABILITY,
    BoundReadAttempt,
    ReadAnswer,
    bound_read_attempt,
    require_read_permit,
)
from constructicon.api._m9.comparison_run import ComparisonReport, _answer_stop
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
from constructicon.core.errors import JournalDamaged
from constructicon.core.executor import Usage
from constructicon.core.identity import Digest, digest
from constructicon.core.qualification import QualificationAuthorization
from constructicon.core.run import RunStatus
from constructicon.core.workspace import acquisition_id_for, lease_id_for
from constructicon.sdk.types import DefinitionBundle
from constructicon.substrate._lifetime import finish_owned
from constructicon.substrate.executors.codex_host import READ_GRANTS
from constructicon.substrate.journal.sqlite import SqliteJournal

_ACTOR = AuthenticatedActor(
    actor_id=ACTOR_ID, auth_method="static", scopes=frozenset({ADMIN_SCOPE, OPERATE_SCOPE}),
)


@dataclass(frozen=True)
class ComparisonVerification:
    score: ComparisonScore
    usage: tuple[Usage | None, ...]


async def execute_qualified_attempt(plan: _Prepared, spec: AttemptSpec) -> AttemptEvidence:
    permit = plan.provider.qualification
    if plan.bound.spec != spec or permit is None:
        raise ValueError("comparison-dispatch-plan")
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

    evidence, _usage = _native_evidence(bound, plan.manifest, permit, journal)
    return evidence


def _unique_keys(fields: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(fields)
    if len(result) != len(fields):
        raise ValueError("comparison-native-attempt-duplicate-field")
    return result


def _read_attempt(path: Path) -> dict[str, object]:
    following = path.with_name(path.name + ".next")
    if following.exists() or following.is_symlink():
        raise ValueError("comparison-native-attempt-unsettled")
    with path.open("rb") as source:
        raw = source.read(65537)
    if len(raw) > 65536:
        raise ValueError("comparison-native-attempt-bound")
    record = json.loads(raw, object_pairs_hook=_unique_keys)
    if not isinstance(record, dict):
        raise ValueError("comparison-native-attempt-shape")
    return record


def _native_evidence(
    bound: BoundReadAttempt, manifest: Digest, permit: QualificationAuthorization,
    journal: SqliteJournal,
) -> tuple[AttemptEvidence, Usage | None]:
    path = ExecutionPath(scope=bound.scope)
    records = journal.run_records(limit=2)
    if len(records) != 1 or records[0].run_id != bound.run_id:
        raise ValueError("comparison-native-run-cardinality")
    record = records[0]
    origin = record.origin
    checkpoint = journal.checkpoint(bound.run_id, path)
    terminal = journal.latest_terminal_event(bound.run_id)
    if (
        record.status is not RunStatus.SUCCEEDED or origin is None
        or (origin.kind, origin.effects, origin.capabilities, origin.actor_id)
        != ("start", "live", "normal", ACTOR_ID)
        or record.manifest_hash != manifest or journal.run_inputs(bound.run_id) != bound.inputs
        or checkpoint is None or checkpoint.run_id != bound.run_id or checkpoint.path != path
        or checkpoint.input_hash != record.input_hash
        or checkpoint.resolved_version != bound.definition.content_hash()
        or set(checkpoint.outputs) != {"answer"} or terminal is None
        or terminal.run_id != bound.run_id or terminal.kind != "RunSucceeded"
    ):
        raise ValueError("comparison-native-terminal-binding")
    envelope = checkpoint.outputs["answer"]
    if (envelope.run_id, envelope.path, envelope.port) != (bound.run_id, path, "answer"):
        raise ValueError("comparison-native-answer-binding")
    answer = ReadAnswer.model_validate(envelope.payload)
    if answer.execution_manifest != str(manifest):
        raise ValueError("comparison-native-answer-manifest")
    output = b"" if answer.output is None else answer.output.encode("utf-8")
    if len(output) > bound.spec.max_output_bytes:
        raise ValueError("comparison-native-answer-bound")
    leases = journal.capability_leases(bound.run_id)
    if len(leases) != 1:
        raise ValueError("comparison-native-lease-cardinality")
    lease = leases[0]
    if (lease.path, lease.binding_id, lease.acquisition_epoch, lease.state, lease.disposition,
        lease.run_id, lease.lease_id) != (
        path, BINDING, 1, "closed", "released", bound.run_id,
        lease_id_for(bound.run_id, path, BINDING),
    ):
        raise ValueError("comparison-native-lease-binding")
    if permit.attempt_record is None:
        raise ValueError("comparison-native-attempt-path")
    attempt = _read_attempt(Path(permit.attempt_record))
    at = attempt.get("at")
    facts = attempt.get("facts")
    # Producers: AttemptRecord._write stamps UTC and CodexOperatorHandle records
    # the authorization, logical acquisition, dispatch and bounded outcome facts.
    if (
        set(attempt) != {"at", "phase", "epoch", "run_id", "authorization_id",
                         "acquisition_id", "dispatch", "facts"}
        or attempt["phase"] != "outcome" or type(attempt["epoch"]) is not int
        or attempt["epoch"] != 1 or attempt["run_id"] != bound.run_id
        or attempt["authorization_id"] != permit.authorization_id
        or attempt["acquisition_id"] != acquisition_id_for(lease.lease_id, 1)
        or attempt["dispatch"] not in ("completed", "possibly dispatched", "not dispatched")
        or not isinstance(at, str) or not isinstance(facts, dict)
    ):
        raise ValueError("comparison-native-attempt-binding")
    ended = datetime.fromisoformat(at)
    identities = facts.get("identities")
    usage = facts.get("usage")
    if usage == "unknown":
        observed = None
    elif (
        isinstance(usage, dict) and set(usage) == {"input_tokens", "output_tokens"}
        and all(count is None or (type(count) is int and count >= 0) for count in usage.values())
    ):
        observed = Usage.model_validate(usage)
    else:
        raise ValueError("comparison-native-usage")
    if (
        ended.tzinfo is None or not record.created_at <= ended <= terminal.created_at
        or not isinstance(identities, dict)
        or identities.get("capability_revision") != permit.revision
        or identities.get("operator_binding_digest") != str(permit.operator_binding_digest)
        or (answer.status == "success" and (
            attempt["dispatch"] != "completed" or facts.get("status") != "success"
            or type(facts.get("answer_bytes")) is not int or facts["answer_bytes"] != len(output)
        ))
    ):
        raise ValueError("comparison-native-outcome-binding")
    require_read_permit(
        bound, permit, revision=permit.revision,
        operator_binding_digest=permit.operator_binding_digest, now=record.created_at,
    )
    return AttemptEvidence.capture(
        spec=bound.spec, run_id=str(bound.run_id), execution_manifest=str(manifest),
        checkpoint=str(digest("m9-comparison-terminal", 1, {
            "manifest": manifest, "checkpoint": checkpoint, "terminal": terminal,
            "native_attempt": digest("m9-comparison-native-attempt", 1, attempt),
        })),
        status=answer.status, output=output, started_at=record.created_at,
        finished_at=terminal.created_at,
    ), observed


def _settled_file(path: Path) -> tuple[int, int, int, int, int]:
    if not path.is_absolute() or path.resolve() != path or not path.is_file():
        raise ValueError("comparison-verifier-evidence-file")
    info = path.stat()
    if info.st_nlink != 1:
        raise ValueError("comparison-verifier-evidence-file")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def reconstruct_comparison(
    operator_report: ComparisonReport, package: ComparisonPackage, *,
    expected_package_digest: str, expected_manifests: Sequence[Digest],
    authorizations: Sequence[QualificationAuthorization],
) -> ComparisonVerification:
    """Verify a custodied, quiescent set of eight native artifacts and the report.

    Call only after the supervisor and any other writer have exited or against
    a preserved copy made after settlement. SQLite never recovers or writes here.
    """
    package = ComparisonPackage.model_validate_json(package.model_dump_json())
    specs = package.attempts()
    if package.digest != expected_package_digest or operator_report.package != package:
        raise ValueError("comparison-verifier-package")
    if (
        len(expected_manifests) != len(specs) or len(set(expected_manifests)) != len(specs)
        or len(authorizations) != len(specs)
        or len({permit.authorization_id for permit in authorizations}) != len(specs)
        or len({permit.revision for permit in authorizations}) != 1
    ):
        raise ValueError("comparison-verifier-selection")
    if len(operator_report.attempts) != len(specs):
        raise ValueError("comparison-verifier-incomplete")
    files: dict[Path, tuple[int, int, int, int, int]] = {}
    file_ids: set[tuple[int, int]] = set()
    rows: list[AttemptEvidence] = []
    usage: list[Usage | None] = []
    stop = None
    previous_completion: datetime | None = None
    for spec, manifest, permit, operator in zip(
        specs, expected_manifests, authorizations, operator_report.attempts, strict=True,
    ):
        try:
            if permit.attempt_record is None:
                raise ValueError("comparison-verifier-attempt-path")
            journal_path = Path(permit.journal)
            for path in (journal_path, Path(permit.attempt_record)):
                if path in files:
                    raise ValueError("comparison-verifier-crossed-path")
                snapshot = _settled_file(path)
                identity = (snapshot[0], snapshot[1])
                if identity in file_ids:
                    raise ValueError("comparison-verifier-evidence-file")
                files[path] = snapshot
                file_ids.add(identity)
            evidence, observed = _native_evidence(
                bound_read_attempt(package, spec), manifest, permit,
                SqliteJournal(journal_path, read_only=True),
            )
        except (OSError, JournalDamaged, sqlite3.Error) as exc:
            raise ValueError("comparison-verifier-native-evidence-unavailable") from exc
        if (
            stop is not None or operator.spec != spec or operator.evidence != evidence
            or operator.dispatched_at is None or operator.completed_at is None
            or not operator.claimed_at <= operator.dispatched_at <= evidence.started_at
            <= evidence.finished_at <= operator.completed_at
            or (previous_completion is not None and operator.claimed_at < previous_completion)
        ):
            raise ValueError("comparison-verifier-operator-attempt")
        stop = _answer_stop(spec, evidence)
        if operator.stop_reason != stop:
            raise ValueError("comparison-verifier-operator-stop")
        previous_completion = operator.completed_at
        rows.append(evidence)
        usage.append(observed)
    try:
        if any(_settled_file(path) != before for path, before in files.items()):
            raise ValueError("comparison-verifier-evidence-changed")
    except OSError as exc:
        raise ValueError("comparison-verifier-evidence-changed") from exc
    score = score_comparison(package, rows)
    if (score.provenance_faults or score != operator_report.score
            or stop != operator_report.stop_reason):
        raise ValueError("comparison-verifier-operator-score")
    return ComparisonVerification(score=score, usage=tuple(usage))
