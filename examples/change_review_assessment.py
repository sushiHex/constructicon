"""Validate private change decisions and derive their redacted report view."""

from __future__ import annotations

from copy import deepcopy
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from constructicon.core.identity import Digest, canonical_json

MAX_ASSESSMENT_BYTES = 65_536
MAX_CLAIMS = 32
MAX_NOTE_LENGTH = 1_024
MAX_USAGE_COUNT = 1_000_000_000

_Note = Annotated[str, StringConstraints(max_length=MAX_NOTE_LENGTH, pattern=r"\S")]
_Counter = Annotated[int, Field(ge=0, le=MAX_USAGE_COUNT)]
_Commit = Annotated[str, StringConstraints(pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")]
_Sha256 = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
_Decision = Literal["hold", "continue", "revise"]
_Score = Annotated[int, Field(ge=1, le=10)]
_ClaimCount = Annotated[int, Field(ge=0, le=MAX_CLAIMS)]


class _PrivateModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class _Request(_PrivateModel):
    message_id: Digest
    reply_digest: Digest | None


class _Binding(_PrivateModel):
    repository: Annotated[str, Field(min_length=1, max_length=32_767)]
    before_commit: _Commit
    after_commit: _Commit
    inventory_sha256: _Sha256 | None
    # The control-plane producer derives this form in core/control.py:1450.
    run_id: Annotated[str, StringConstraints(pattern=r"^run-[a-f0-9]{32}$")] | None
    # The batch reader's MAX_FILES bounds the number of adviser requests.
    requests: Annotated[list[_Request], Field(max_length=16)]
    complete: bool

    @model_validator(mode="after")
    def _exact_evidence(self) -> Self:
        if len(self.before_commit) != len(self.after_commit):
            raise ValueError("the commit formats differ")
        ids = [str(request.message_id) for request in self.requests]
        if ids != sorted(set(ids)) or (self.run_id is None and ids):
            raise ValueError("the request set is invalid")
        run_incomplete = self.run_id is not None and (
            not ids or any(request.reply_digest is None for request in self.requests)
        )
        if self.complete and (self.inventory_sha256 is None or run_incomplete):
            raise ValueError("complete evidence needs inventory and all run replies")
        return self


class _Claim(_PrivateModel):
    claim: _Note
    disposition: Literal["confirmed", "refuted", "open"]
    check: _Note | None
    result: _Note | None
    dissent: _Note | None

    @model_validator(mode="after")
    def _checks_support_the_disposition(self) -> Self:
        if self.disposition != "open" and self.result is None:
            raise ValueError("a confirmed or refuted claim needs a check result")
        if self.result is not None and self.check is None:
            raise ValueError("a result needs a check")
        return self


class _Rating(_PrivateModel):
    score: _Score | None
    reason: _Note | None

    @model_validator(mode="after")
    def _rated_with_reason(self) -> Self:
        if self.score is not None and self.reason is None:
            raise ValueError("a rating needs a reason")
        return self


class _Usage(_PrivateModel):
    input_tokens: _Counter | None
    output_tokens: _Counter | None
    elapsed_seconds: Annotated[int | float, Field(ge=0, le=MAX_USAGE_COUNT)] | None


class _Assessment(_PrivateModel):
    schema_version: Annotated[int, Field(ge=1, le=1)]
    binding: _Binding
    decision: _Decision | None
    reason: _Note | None
    claims: Annotated[list[_Claim], Field(max_length=MAX_CLAIMS)]
    rating: _Rating
    usage: _Usage
    unique_confirmed_findings: _ClaimCount | None = Field(
        default=None,
        description="Count distinct findings established by confirmed claims. Enter zero if none.",
    )

    def distinct_confirmed_rows(self) -> int:
        return len({
            (claim.claim, claim.check, claim.result)
            for claim in self.claims if claim.disposition == "confirmed"
        })

    @model_validator(mode="after")
    def _supported_decision(self) -> Self:
        if self.decision is not None and self.reason is None:
            raise ValueError("a decision needs a reason")
        findings = self.unique_confirmed_findings
        if findings is not None and findings > self.distinct_confirmed_rows():
            raise ValueError("unique findings need distinct confirmed evidence")
        return self


_UsageSource = Literal["reported", "unknown"]


class _ClaimCounts(_PrivateModel):
    confirmed: _ClaimCount
    refuted: _ClaimCount
    open: _ClaimCount


class _UsageView(_Usage):
    source: _UsageSource


class _EfficiencyView(_PrivateModel):
    unique_confirmed_findings: _ClaimCount | None
    reported_tokens_per_finding: Annotated[float, Field(ge=0, le=2 * MAX_USAGE_COUNT)] | None
    reported_seconds_per_finding: Annotated[float, Field(ge=0, le=MAX_USAGE_COUNT)] | None


class _DecisionView(_PrivateModel):
    decision: _Decision
    claim_counts: _ClaimCounts
    rating: _Score | None
    usage: _UsageView
    efficiency: _EfficiencyView | None = None


class AssessmentView(_PrivateModel):
    """Bounded assessment fields shared by all report formats."""

    status: Literal["awaiting_assessment", "current", "history"]
    decision: _DecisionView | None = None
    history: _DecisionView | None = None
    reason: Literal["binding_mismatch", "evidence_incomplete"] | None = None

    @model_validator(mode="after")
    def _state_matches_evidence(self) -> Self:
        if (
            (self.status == "current") != (self.decision is not None)
            or (self.status == "history") != (self.history is not None)
            or (self.status == "history") != (self.reason is not None)
            or (self.history is not None and self.history.efficiency is not None)
        ):
            raise ValueError("assessment status contradicts its evidence")
        return self


def template(binding: dict[str, Any]) -> dict[str, Any]:
    """Prefill a private document with a detached copy of trusted evidence."""
    return {
        "schema_version": 1,
        "binding": deepcopy(binding),
        "decision": None,
        "reason": None,
        "claims": [],
        "rating": {"score": None, "reason": None},
        "usage": {"input_tokens": None, "output_tokens": None, "elapsed_seconds": None},
        "unique_confirmed_findings": None,
    }


def schema() -> dict[str, Any]:
    """Describe the version-one private assessment JSON document."""
    return _Assessment.model_json_schema()


def _parse(document: dict[str, Any]) -> _Assessment:
    try:
        if len(canonical_json(document).encode("utf-8")) > MAX_ASSESSMENT_BYTES:
            raise ValueError("assessment is too large")
        return _Assessment.model_validate(document)
    except (ValueError, TypeError, RecursionError):
        raise ValueError("assessment_invalid") from None


def validate(document: dict[str, Any]) -> None:
    """Check that an edited private document contains a reasoned decision."""
    if _parse(document).decision is None:
        raise ValueError("assessment_decision_required")


def _efficiency(stored: _Assessment, confirmed_claims: int) -> _EfficiencyView:
    # Confirmation can establish a passing check without producing a finding.
    findings = stored.unique_confirmed_findings if confirmed_claims else 0
    usage = stored.usage
    tokens = seconds = None
    if findings:
        if usage.input_tokens is not None and usage.output_tokens is not None:
            tokens = (usage.input_tokens + usage.output_tokens) / findings
        if usage.elapsed_seconds is not None:
            seconds = usage.elapsed_seconds / findings
    return _EfficiencyView(
        unique_confirmed_findings=findings,
        reported_tokens_per_finding=tokens,
        reported_seconds_per_finding=seconds,
    )


def assess(
    binding: dict[str, Any], document: dict[str, Any] | None, *, complete: bool,
) -> dict[str, Any]:
    """Project a saved decision using current, independently observed evidence."""
    if document is None:
        return AssessmentView(status="awaiting_assessment").model_dump()
    stored = _parse(document)
    if stored.decision is None:
        return AssessmentView(status="awaiting_assessment").model_dump()
    claims = {"confirmed": 0, "refuted": 0, "open": 0}
    for claim in stored.claims:
        claims[claim.disposition] += 1
    usage = stored.usage.model_dump()
    usage_source: _UsageSource = (
        "reported" if any(value is not None for value in usage.values()) else "unknown"
    )
    current_evidence_complete = complete is True and binding.get("complete") is True
    current = (
        current_evidence_complete and canonical_json(stored.binding) == canonical_json(binding)
    )
    summary = _DecisionView(
        decision=stored.decision,
        claim_counts=_ClaimCounts(**claims),
        rating=stored.rating.score,
        usage=_UsageView(**usage, source=usage_source),
        efficiency=_efficiency(stored, claims["confirmed"]) if current else None,
    )
    if not current:
        return AssessmentView(
            status="history", history=summary,
            reason="binding_mismatch" if current_evidence_complete else "evidence_incomplete",
        ).model_dump()
    return AssessmentView(status="current", decision=summary).model_dump()
