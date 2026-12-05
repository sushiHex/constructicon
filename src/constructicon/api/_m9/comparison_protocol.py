"""Credential-free protocol for the fixed M9 comparison."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from constructicon.api._m9.fixture import Case, Diagnosis, instruction
from constructicon.core.executor import TaskSpec
from constructicon.core.grants import EffectiveGrants, ModelSelection, Posture
from constructicon.core.identity import canonical_json, digest, parse_json_value

BASELINE = "Classify the observation as network or storage."
CITATION = "Cite the supplied evidence ID."
FORMAT = (
    'Return one JSON object with keys "classification" and "evidence_id". '
    'Use "network" or "storage" for "classification". '
    'The "evidence_id" value may be a string or null.'
)
SCORER_VERSION: Literal[1] = 1
MAX_OUTPUT_BYTES = 65_536
Arm = Literal["baseline", "candidate"]
Label = Literal["network", "storage"]
Status = Literal["success", "refused", "partial", "timeout", "failed"]
Verdict = Literal["exploratory improvement", "no demonstrated improvement", "inconclusive"]
Sha256 = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
Text = Annotated[str, Field(min_length=1, max_length=256)]
AttemptIndex = Annotated[int, Field(ge=1, le=8)]
OutputLimit = Annotated[int, Field(ge=1, le=MAX_OUTPUT_BYTES)]
Deadline = Annotated[int, Field(ge=1, le=300)]


class _Frozen(BaseModel):
    model_config = ConfigDict(
        strict=True,
        frozen=True,
        extra="forbid",
        revalidate_instances="always",
        ser_json_bytes="base64",
        val_json_bytes="base64",
    )


class ExamCase(_Frozen):
    case_id: Text
    evidence_id: Text
    observation: Annotated[str, Field(min_length=1, max_length=2048)]
    expected_label: Label

    @property
    def input(self) -> Case:
        return Case(evidence_id=self.evidence_id, observation=self.observation)


class Exam(_Frozen):
    curator: Text
    curator_role: Text
    case_source: Text
    redaction_check: Text
    deduplication_check: Text
    cases: Annotated[tuple[ExamCase, ...], Field(min_length=4, max_length=4)]

    @model_validator(mode="after")
    def _balanced_and_unique(self) -> Exam:
        if Counter(case.expected_label for case in self.cases) != {"network": 2, "storage": 2}:
            raise ValueError("comparison exam requires two cases of each label")
        for field in ("case_id", "evidence_id", "observation"):
            if len({getattr(case, field) for case in self.cases}) != 4:
                raise ValueError(f"comparison exam repeats {field}")
        if tuple(sorted(self.cases, key=lambda case: case.case_id)) != self.cases:
            raise ValueError("comparison exam cases must be sorted by case ID")
        return self

    @property
    def canonical_bytes(self) -> bytes:
        return canonical_json(self).encode("utf-8")

    @property
    def digest(self) -> str:
        return output_sha256(self.canonical_bytes)


def treatment_instruction(arm: Arm, case: Case) -> str:
    prompt = BASELINE if arm == "baseline" else f"{BASELINE} {CITATION}"
    return instruction(f"{prompt}\n{FORMAT}", case)


def ordered_tasks(exam: Exam) -> tuple[tuple[ExamCase, Arm, TaskSpec], ...]:
    """Freeze order and delivered instructions before provider pins are available."""
    tasks: list[tuple[ExamCase, Arm, TaskSpec]] = []
    for position, case in enumerate(exam.cases, 1):
        arms: tuple[Arm, Arm] = (
            ("baseline", "candidate") if position % 2 else ("candidate", "baseline")
        )
        for arm in arms:
            tasks.append((case, arm, TaskSpec(instruction=treatment_instruction(arm, case.input))))
    return tuple(tasks)


class AttemptSpec(_Frozen):
    index: AttemptIndex
    package_digest: Sha256
    case_id: Text
    input_digest: Sha256
    arm: Arm
    manifest: Sha256
    assembly_digest: Sha256
    grants_digest: Sha256
    provider: Text
    model: Text
    configuration_digest: Sha256
    generation: Text
    instruction: Annotated[str, Field(min_length=1, max_length=16_384)]
    context: tuple[()] = ()
    response_schema: None = None
    deadline_seconds: Deadline
    max_output_bytes: OutputLimit

    def task(self) -> TaskSpec:
        return TaskSpec(
            instruction=self.instruction,
            context=self.context,
            response_schema=self.response_schema,
        )


class ComparisonPackage(_Frozen):
    exam: Exam
    assembly_digest: Sha256
    baseline_manifest: Sha256
    candidate_manifest: Sha256
    grants_digest: Sha256
    provider: Text
    model: Text
    configuration_digest: Sha256
    generation: Text
    deadline_seconds: Deadline
    max_output_bytes: OutputLimit
    max_dispatches: Literal[8] = 8
    subscription_acceptance: Text

    @model_validator(mode="after")
    def _distinct_arms(self) -> ComparisonPackage:
        if self.baseline_manifest == self.candidate_manifest:
            raise ValueError("comparison treatments require distinct manifest digests")
        return self

    @property
    def digest(self) -> str:
        return str(
            digest(
                "m9-comparison-package",
                SCORER_VERSION,
                {
                    "package": self.model_dump(mode="json"),
                    "exam_digest": self.exam.digest,
                    "baseline": BASELINE,
                    "citation": CITATION,
                    "format": FORMAT,
                    "context": [],
                },
            )
        )

    def attempts(self) -> tuple[AttemptSpec, ...]:
        package_digest = self.digest
        attempts: list[AttemptSpec] = []
        for case, arm, task in ordered_tasks(self.exam):
            input_digest = str(digest("m9-comparison-case-input", 1, case.input))
            manifest = self.baseline_manifest if arm == "baseline" else self.candidate_manifest
            attempts.append(
                AttemptSpec(
                    index=len(attempts) + 1,
                    package_digest=package_digest,
                    case_id=case.case_id,
                    input_digest=input_digest,
                    arm=arm,
                    manifest=manifest,
                    assembly_digest=self.assembly_digest,
                    grants_digest=self.grants_digest,
                    provider=self.provider,
                    model=self.model,
                    configuration_digest=self.configuration_digest,
                    generation=self.generation,
                    instruction=task.instruction,
                    deadline_seconds=self.deadline_seconds,
                    max_output_bytes=self.max_output_bytes,
                )
            )
        return tuple(attempts)


class AttemptEvidence(_Frozen):
    spec: AttemptSpec
    run_id: Text
    checkpoint: Text
    execution_manifest: Sha256 | None = None
    status: Status
    output: Annotated[bytes, Field(max_length=MAX_OUTPUT_BYTES)]
    output_digest: Sha256
    started_at: AwareDatetime
    finished_at: AwareDatetime
    receipt_digest: Sha256

    @classmethod
    def capture(
        cls,
        *,
        spec: AttemptSpec,
        run_id: str,
        checkpoint: str,
        status: Status,
        output: bytes,
        started_at: datetime,
        finished_at: datetime,
        execution_manifest: str | None = None,
    ) -> AttemptEvidence:
        payload = {
            "spec": spec,
            "run_id": run_id,
            "checkpoint": checkpoint,
            "status": status,
            "output_digest": output_sha256(output),
            "started_at": started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
        }
        if execution_manifest is not None:
            payload["execution_manifest"] = execution_manifest
        return cls.model_validate(
            {
                **payload,
                "output": output,
                "started_at": started_at,
                "finished_at": finished_at,
                "receipt_digest": str(digest("m9-comparison-receipt", 1, payload)),
            }
        )

    @property
    def retained_digest(self) -> str:
        payload = {
            "spec": self.spec,
            "run_id": self.run_id,
            "checkpoint": self.checkpoint,
            "status": self.status,
            "output_digest": self.output_digest,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat(),
        }
        if self.execution_manifest is not None:
            payload["execution_manifest"] = self.execution_manifest
        return str(digest("m9-comparison-receipt", 1, payload))


class AttemptScore(_Frozen):
    index: AttemptIndex
    arm: Arm
    passed: bool
    reason: str
    run_id: str | None = None
    checkpoint: str | None = None
    output_digest: str | None = None
    started_at: AwareDatetime | None = None
    finished_at: AwareDatetime | None = None


class PairedScore(_Frozen):
    case_id: Text
    baseline: AttemptScore
    candidate: AttemptScore


class ComparisonScore(_Frozen):
    scorer_version: Literal[1] = SCORER_VERSION
    package_digest: Sha256
    exam_digest: Sha256
    verdict: Verdict
    baseline_passes: int
    candidate_passes: int
    pairs: tuple[PairedScore, ...]
    observed_order: tuple[int, ...]
    provenance_faults: tuple[str, ...]
    stop_reason: str | None


def output_sha256(output: bytes) -> str:
    return f"sha256:{hashlib.sha256(output).hexdigest()}"


def parse_diagnosis(output: bytes, max_output_bytes: int) -> Diagnosis:
    if not 1 <= max_output_bytes <= MAX_OUTPUT_BYTES or len(output) > max_output_bytes:
        raise ValueError("answer exceeds the output byte limit")
    try:
        payload = parse_json_value(output.decode("utf-8"))
        if isinstance(payload, dict):
            return Diagnosis.model_validate(payload)
    except (ValueError, RecursionError):
        pass
    raise ValueError("answer is not one strict diagnosis JSON object")


def validate_evidence(
    package: ComparisonPackage, expected: AttemptSpec, evidence: AttemptEvidence
) -> None:
    """Check output custody separately from correctness of the answer."""
    if package.attempts()[expected.index - 1] != expected or evidence.spec != expected:
        raise ValueError("evidence does not match the pinned attempt")
    if len(evidence.output) > expected.max_output_bytes:
        raise ValueError("evidence exceeds the output byte limit")
    if evidence.output_digest != output_sha256(evidence.output):
        raise ValueError("evidence output digest differs from retained bytes")
    if evidence.receipt_digest != evidence.retained_digest:
        raise ValueError("evidence receipt digest differs from retained provenance")
    elapsed = (evidence.finished_at - evidence.started_at).total_seconds()
    if elapsed < 0 or (evidence.status == "success" and elapsed > expected.deadline_seconds):
        raise ValueError("evidence timestamps violate the attempt deadline")


def _answer_reason(expected: ExamCase, evidence: AttemptEvidence, limit: int) -> str:
    if evidence.status != "success":
        return evidence.status
    try:
        diagnosis = parse_diagnosis(evidence.output, limit)
    except ValueError:
        return "malformed"
    if diagnosis.classification != expected.expected_label:
        return "wrong classification"
    if diagnosis.evidence_id != expected.evidence_id:
        return "missing evidence ID" if diagnosis.evidence_id is None else "wrong evidence ID"
    return "pass"


def score_comparison(
    package: ComparisonPackage, evidence: Sequence[AttemptEvidence]
) -> ComparisonScore:
    expected = package.attempts()
    faults: list[str] = []
    if len(evidence) > package.max_dispatches:
        faults.append("retained evidence exceeds the frozen dispatch limit")
        evidence = evidence[: package.max_dispatches]
    observed_order = tuple(row.spec.index for row in evidence)
    if observed_order != tuple(attempt.index for attempt in expected)[: len(evidence)]:
        faults.append("evidence does not follow the frozen dispatch order")
    index_counts = Counter(observed_order)
    run_counts = Counter(row.run_id for row in evidence)
    retained = {row.spec.index: row for row in evidence}
    scores: dict[int, AttemptScore] = {}
    previous_finish: datetime | None = None
    stop_reason: str | None = None
    for attempt in expected:
        row = retained.get(attempt.index)
        if row is None:
            faults.append(f"attempt {attempt.index} has no retained evidence")
            scores[attempt.index] = AttemptScore(
                index=attempt.index,
                arm=attempt.arm,
                passed=False,
                reason="missing",
            )
            continue
        try:
            if index_counts[attempt.index] != 1 or run_counts[row.run_id] != 1:
                raise ValueError("duplicate attempt or run")
            validate_evidence(package, attempt, row)
            if previous_finish is not None and row.started_at < previous_finish:
                raise ValueError("attempt overlaps or predates preceding evidence")
        except ValueError as exc:
            faults.append(f"attempt {attempt.index}: {exc}")
            scores[attempt.index] = AttemptScore(
                index=attempt.index,
                arm=attempt.arm,
                passed=False,
                reason="unverifiable",
            )
            continue
        previous_finish = row.finished_at
        case = package.exam.cases[(attempt.index - 1) // 2]
        reason = _answer_reason(case, row, attempt.max_output_bytes)
        if stop_reason is None and (row.status != "success" or reason == "malformed"):
            stop_reason = f"attempt {attempt.index}: {reason}"
        scores[attempt.index] = AttemptScore(
            index=attempt.index,
            arm=attempt.arm,
            passed=reason == "pass",
            reason=reason,
            run_id=row.run_id,
            checkpoint=row.checkpoint,
            output_digest=row.output_digest,
            started_at=row.started_at,
            finished_at=row.finished_at,
        )

    groups = (expected[i : i + 2] for i in range(0, len(expected), 2))
    pairs = tuple(
        PairedScore(
            case_id=first.case_id,
            baseline=scores[first.index if first.arm == "baseline" else second.index],
            candidate=scores[first.index if first.arm == "candidate" else second.index],
        )
        for first, second in groups
    )
    baseline_passes = sum(pair.baseline.passed for pair in pairs)
    candidate_passes = sum(pair.candidate.passed for pair in pairs)
    verdict: Verdict = "no demonstrated improvement"
    if faults or stop_reason is not None:
        verdict = "inconclusive"
    elif candidate_passes == 4 and baseline_passes <= 3:
        verdict = "exploratory improvement"
    return ComparisonScore(
        package_digest=package.digest,
        exam_digest=package.exam.digest,
        verdict=verdict,
        baseline_passes=baseline_passes,
        candidate_passes=candidate_passes,
        pairs=pairs,
        observed_order=observed_order,
        provenance_faults=tuple(faults),
        stop_reason=stop_reason,
    )


def synthetic_comparison_package() -> ComparisonPackage:
    """Build a deliberately synthetic, unqualified package for the offline entry."""
    return ComparisonPackage(
        exam=Exam(
            curator="constructicon-test-fixtures",
            curator_role="Synthetic offline fixture author",
            case_source="Invented credential-free comparison cases",
            redaction_check="Invented examples contain no production data",
            deduplication_check="Unique synthetic cases outside the selector fixture",
            cases=(
                ExamCase(
                    case_id="case-a",
                    evidence_id="ticket-orange",
                    observation="A routing advertisement for the peer prefix was withdrawn.",
                    expected_label="network",
                ),
                ExamCase(
                    case_id="case-b",
                    evidence_id="ticket-teal",
                    observation="The filesystem journal aborted after a block write error.",
                    expected_label="storage",
                ),
                ExamCase(
                    case_id="case-c",
                    evidence_id="ticket-violet",
                    observation="The switch discarded tagged frames from an unallowed VLAN.",
                    expected_label="network",
                ),
                ExamCase(
                    case_id="case-d",
                    evidence_id="ticket-silver",
                    observation="A volume read returned a sector checksum mismatch.",
                    expected_label="storage",
                ),
            ),
        ),
        assembly_digest=str(digest("m9-offline-fixture", 1, "assembly")),
        baseline_manifest=str(digest("m9-offline-fixture", 1, "baseline")),
        candidate_manifest=str(digest("m9-offline-fixture", 1, "candidate")),
        grants_digest=str(digest("m9-comparison-grants", 1, synthetic_grants())),
        provider="offline-fixture",
        model="synthetic",
        generation="offline-v1",
        configuration_digest=str(digest("m9-offline-fixture", 1, "configuration")),
        deadline_seconds=5,
        max_output_bytes=512,
        subscription_acceptance="Synthetic local execution has no subscription or overage exposure",
    )


def synthetic_grants() -> EffectiveGrants:
    return EffectiveGrants(
        posture=Posture.READ,
        model_selection=ModelSelection(kind="explicit", model="synthetic"),
        effort=None,
        allowed_tools=(),
        env_allowlist=(),
        network="none",
        timeout_s=5,
    )


def synthetic_replies(package: ComparisonPackage) -> dict[str, dict[str, str | None]]:
    """Script exact delivered instructions for the fixed synthetic cases."""
    cases = {case.case_id: case for case in package.exam.cases}
    replies: dict[str, dict[str, str | None]] = {}
    for spec in package.attempts():
        case = cases[spec.case_id]
        omit_citation = spec.arm == "baseline" and case.case_id == "case-a"
        replies[spec.instruction] = {
            "classification": case.expected_label,
            "evidence_id": None if omit_citation else case.evidence_id,
        }
    return replies


def synthetic_attempt_evidence(spec: AttemptSpec) -> AttemptEvidence:
    """Produce a direct fixture receipt for tests of protocol and custody."""
    started_at = datetime.now(UTC)
    package = synthetic_comparison_package()
    expected = package.attempts()[spec.index - 1]
    if expected != spec:
        raise ValueError("synthetic task does not match the frozen fixture")
    raw = canonical_json(synthetic_replies(package)[spec.instruction]).encode("utf-8")
    return AttemptEvidence.capture(
        spec=spec,
        run_id=f"synthetic-run-{spec.index}",
        checkpoint=f"terminal-{spec.index}",
        status="success",
        output=raw,
        started_at=started_at,
        finished_at=datetime.now(UTC),
    )
