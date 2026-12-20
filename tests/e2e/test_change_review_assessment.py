"""Acceptance and refusal cases for private change decisions."""

import json
from copy import deepcopy
from datetime import UTC, datetime

import pytest
from examples.change_review_assessment import (
    MAX_ASSESSMENT_BYTES,
    MAX_CLAIMS,
    MAX_NOTE_LENGTH,
    MAX_USAGE_COUNT,
    AssessmentView,
    assess,
    schema,
    template,
    validate,
)
from examples.change_review_html import render
from examples.change_review_report import Report
from pydantic import ValidationError

from constructicon.core.control import run_id_for_command
from constructicon.core.identity import canonical_json, digest


def _digest(kind: str, subject: str) -> str:
    return str(digest(kind, 1, subject))


def _binding(*, run: bool = False) -> dict:
    requests = [
        {"message_id": _digest("request", subject), "reply_digest": _digest("detail", subject)}
        for subject in ("alpha", "beta")
    ]
    return {
        "repository": "/private/review-source",
        "before_commit": "a" * 40,
        "after_commit": "b" * 40,
        "inventory_sha256": _digest("inventory", "reviewed").removeprefix("sha256:"),
        "run_id": str(run_id_for_command("cmd-" + "c" * 64)) if run else None,
        "requests": sorted(requests, key=lambda row: row["message_id"]) if run else [],
        "complete": True,
    }


def _claim(disposition="open", *, check=None, result=None, dissent=None) -> dict:
    return {
        "claim": "Private claim", "disposition": disposition, "check": check, "result": result,
        "dissent": dissent,
    }


def _decision(binding: dict) -> dict:
    return {**template(binding), "decision": "hold", "reason": "Private reason"}


def test_no_run_decision_reopens_with_a_redacted_projection():
    binding = _binding()
    draft = template(binding)
    assert assess(binding, None, complete=True) == assess(binding, draft, complete=True) == {
        "status": "awaiting_assessment", "decision": None, "history": None, "reason": None,
    }
    with pytest.raises(ValueError, match=r"^assessment_decision_required$"):
        validate(draft)

    document = _decision(binding)
    document["claims"] = [
        _claim("confirmed", check="Private inspection", result="Private observation"),
        _claim("refuted", check="Private test", result="Private output"),
        _claim(dissent="Private dissent needs independent evidence"),
    ]
    document["rating"] = {"score": 10, "reason": "Private rating reason"}
    document["usage"]["output_tokens"] = 0
    reopened = json.loads(json.dumps(document))
    validate(reopened)
    assert assess(binding, reopened, complete=True) == {
        "status": "current",
        "decision": {
            "decision": "hold",
            "claim_counts": {"confirmed": 1, "refuted": 1, "open": 1},
            "rating": 10,
            "usage": {
                "input_tokens": None, "output_tokens": 0, "elapsed_seconds": None,
                "source": "reported",
            },
            "efficiency": {
                "unique_confirmed_findings": None,
                "reported_tokens_per_finding": None,
                "reported_seconds_per_finding": None,
            },
        },
        "history": None,
        "reason": None,
    }
    assert reopened == document


def test_private_schema_is_versioned_and_matches_the_editable_template():
    specification = schema()
    draft = template(_binding(run=True))
    assert set(specification["required"]) == set(draft) - {"unique_confirmed_findings"}
    assert specification["properties"]["unique_confirmed_findings"]["default"] is None
    assert specification["additionalProperties"] is False
    assert specification["properties"]["schema_version"]["minimum"] == draft["schema_version"]
    assert specification["properties"]["schema_version"]["maximum"] == draft["schema_version"]
    binding_schema = specification["$defs"]["_Binding"]
    assert set(binding_schema["required"]) == set(draft["binding"])
    assert binding_schema["additionalProperties"] is False
    assert binding_schema["properties"]["requests"]["maxItems"] == 16


def test_public_assessment_model_refuses_private_text_and_contradictory_history():
    binding = _binding(run=True)
    current = assess(binding, _decision(binding), complete=True)
    assert AssessmentView.model_validate(current).model_dump() == current
    with pytest.raises(ValidationError):
        AssessmentView.model_validate({**current, "status": "history"})
    with pytest.raises(ValidationError):
        AssessmentView.model_validate({
            "status": "history", "history": current["decision"], "reason": "binding_mismatch",
        })
    current["decision"]["reason"] = "Private reason"
    with pytest.raises(ValidationError):
        AssessmentView.model_validate(current)


def test_completed_run_counts_reported_batch_usage_once_and_preserves_unknown():
    binding = _binding(run=True)
    document = _decision(binding)
    current = assess(binding, document, complete=True)["decision"]
    assert document["claims"] == []
    assert current["usage"] == {
        "input_tokens": None, "output_tokens": None, "elapsed_seconds": None,
        "source": "unknown",
    }
    document["usage"] = {"input_tokens": 800, "output_tokens": 400, "elapsed_seconds": 30}
    current = assess(binding, document, complete=True)["decision"]
    assert current["usage"] == {**document["usage"], "source": "reported"}
    assert current["efficiency"] == {
        "unique_confirmed_findings": 0,
        "reported_tokens_per_finding": None,
        "reported_seconds_per_finding": None,
    }
    assert current["rating"] is None


def _html(view: dict) -> str:
    report = Report(
        schema_version=1, generated_at=datetime(2026, 12, 20, tzinfo=UTC),
        before_commit=None, after_commit=None, scope="known", changed=0, selected=0, outside=0,
        run_id=None, status="no_run", through_event_seq=None, partial=False,
        usage="unknown", tracks=[], assessment=AssessmentView.model_validate(view),
        next_action="record_decision",
    )
    return render(report, {}, None)


def test_pilot_aggregate_uses_unique_checked_findings_and_reports_zero_challenge_yield():
    binding = _binding(run=True)
    # #634 aggregate tokens and summed job durations. The input/output split is a fixture.
    blind = _decision(binding)
    claims = [
        {**_claim("confirmed", check="Private inspection", result="Private observation"),
         "claim": claim}
        for claim in ("First finding", "Second finding", "Third finding", "Third finding rephrased")
    ]
    blind["claims"] = [*claims, claims[0].copy()]
    blind["unique_confirmed_findings"] = 3
    blind["usage"] = {"input_tokens": 38_460, "output_tokens": 2_569, "elapsed_seconds": 42.6}
    view = assess(binding, blind, complete=True)
    assert view["decision"]["claim_counts"]["confirmed"] == 5
    assert view["decision"]["efficiency"] == {
        "unique_confirmed_findings": 3,
        "reported_tokens_per_finding": 41_029 / 3,
        "reported_seconds_per_finding": 42.6 / 3,
    }
    page = _html(view)
    assert "13,676.33 tokens / 14.20 seconds" in page
    assert "Third finding" not in page and "Private observation" not in page

    challenge = _decision(binding)
    challenge["unique_confirmed_findings"] = 0
    challenge["claims"] = [
        {**_claim("confirmed", check="Private check", result="The control passed"),
         "claim": "The control preserves valid behavior"},
        _claim(dissent="Unresolved concern"),
    ]
    challenge["usage"] = {"input_tokens": 41_261, "output_tokens": 3_547, "elapsed_seconds": 54}
    view = assess(binding, challenge, complete=True)
    assert view["decision"]["claim_counts"]["confirmed"] == 1
    assert view["decision"]["efficiency"] == {
        "unique_confirmed_findings": 0,
        "reported_tokens_per_finding": None,
        "reported_seconds_per_finding": None,
    }
    page = _html(view)
    assert "Reported once 41261 in / 3547 out / 54 s" in page
    assert "No confirmed findings recorded" in page


@pytest.mark.parametrize("titles", [("One confirmed claim",), ("A claim", "Another claim")])
def test_legacy_decision_with_confirmed_claims_keeps_efficiency_unknown(titles):
    binding = _binding(run=True)
    legacy = _decision(binding)
    legacy.pop("unique_confirmed_findings")
    legacy["claims"] = [
        {**_claim("confirmed", check="Private check", result="Private result"), "claim": title}
        for title in titles
    ]
    legacy["usage"] = {"input_tokens": 4, "output_tokens": 0, "elapsed_seconds": 0}
    validate(legacy)
    view = assess(binding, legacy, complete=True)
    assert view["decision"]["efficiency"] == {
        "unique_confirmed_findings": None,
        "reported_tokens_per_finding": None,
        "reported_seconds_per_finding": None,
    }
    assert "Efficiency unknown" in _html(view)

    legacy["unique_confirmed_findings"] = 1
    view = assess(binding, legacy, complete=True)
    assert "4.00 tokens / 0.00 seconds" in _html(view)
    legacy["usage"]["output_tokens"] = None
    legacy["usage"]["elapsed_seconds"] = 3
    view = assess(binding, legacy, complete=True)
    assert view["decision"]["efficiency"] == {
        "unique_confirmed_findings": 1,
        "reported_tokens_per_finding": None,
        "reported_seconds_per_finding": 3.0,
    }
    assert "tokens unknown / 3.00 seconds" in _html(view)
    past = assess(binding, legacy, complete=False)
    assert past["history"]["efficiency"] is None
    page = _html(past)
    assert "Efficiency unavailable for historical assessments" in page
    assert "3.00 seconds" not in page

    draft = {**legacy, "decision": None}
    awaiting = assess(binding, draft, complete=True)
    assert "Awaiting assessment" in _html(awaiting)
    assert "No confirmed findings" not in _html(awaiting)


def test_explicit_count_rejects_duplicate_inflation():
    binding = _binding()
    document = _decision(binding)
    row = _claim("confirmed", check="Private check", result="Private result")
    document["claims"] = [row, {**row, "dissent": "Different private note"}]
    document["unique_confirmed_findings"] = 2
    with pytest.raises(ValueError, match=r"^assessment_invalid$"):
        validate(document)


def test_omitted_claim_list_is_invalid_and_cannot_imply_efficiency():
    binding = _binding()
    document = _decision(binding)
    del document["claims"]
    with pytest.raises(ValueError, match=r"^assessment_invalid$"):
        assess(binding, document, complete=True)


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("repository", "/private/different-checkout"),
        ("before_commit", "d" * 40),
        ("after_commit", "e" * 40),
        ("inventory_sha256", _digest("inventory", "another snapshot").removeprefix("sha256:")),
        ("run_id", "run-" + "f" * 32),
    ],
)
def test_exact_binding_is_required(field, replacement):
    binding = _binding(run=True)
    document = _decision(binding)
    current = assess(binding, document, complete=True)["decision"]
    observed = assess({**binding, field: replacement}, document, complete=True)
    assert observed == {
        "status": "history", "decision": None, "history": {**current, "efficiency": None},
        "reason": "binding_mismatch",
    }


def test_incomplete_evidence_late_reply_and_wrong_digest_show_history_only():
    binding = _binding(run=True)
    document = _decision(binding)
    current = assess(binding, document, complete=True)["decision"]
    assert assess(binding, document, complete=False) == {
        "status": "history", "decision": None, "history": {**current, "efficiency": None},
        "reason": "evidence_incomplete",
    }

    waiting = _decision(binding)
    waiting["binding"]["complete"] = False
    waiting["binding"]["requests"][1]["reply_digest"] = None
    assert binding["requests"][1]["reply_digest"] is not None
    assert assess(waiting["binding"], waiting, complete=True)["reason"] == "evidence_incomplete"
    assert assess(binding, waiting, complete=True)["reason"] == "binding_mismatch"
    waiting["binding"]["requests"][1]["reply_digest"] = binding["requests"][1]["reply_digest"]
    assert assess(binding, waiting, complete=True)["reason"] == "binding_mismatch"
    wrong = deepcopy(binding)
    wrong["requests"][0]["reply_digest"] = _digest("detail", "wrong reply")
    assert assess(wrong, document, complete=True)["reason"] == "binding_mismatch"
    missing = deepcopy(binding)
    missing["requests"].pop()
    assert assess(missing, document, complete=True)["reason"] == "binding_mismatch"


@pytest.mark.parametrize(
    "amend",
    [
        lambda binding: binding.update(inventory_sha256=None),
        lambda binding: binding["requests"][0].update(reply_digest=None),
        lambda binding: binding.update(requests=[]),
        lambda binding: binding.update(run_id=None),
        lambda binding: binding["requests"].reverse(),
        lambda binding: binding["requests"].insert(0, binding["requests"][0].copy()),
    ],
)
def test_private_binding_refuses_a_contradictory_complete_claim(amend):
    document = _decision(_binding(run=True))
    amend(document["binding"])
    with pytest.raises(ValueError, match=r"^assessment_invalid$"):
        validate(document)


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("schema_version", True),
        ("schema_version", 2),
        ("decision", "approve"),
        ("reason", "  "),
        ("reason", "x" * (MAX_NOTE_LENGTH + 1)),
        ("reason", "x" + " " * MAX_NOTE_LENGTH),
        ("reason", "\ud800"),
        ("claims", [_claim("confirmed")]),
        ("claims", [_claim("refuted", result="Unchecked")]),
        ("claims", [_claim(result="Unchecked")]),
        ("claims", [_claim()] * (MAX_CLAIMS + 1)),
        ("unique_confirmed_findings", True),
        ("unique_confirmed_findings", 1),
        ("unique_confirmed_findings", MAX_CLAIMS + 1),
        ("rating", {"score": True, "reason": "Private rating"}),
        ("rating", {"score": 11, "reason": "Private rating"}),
        ("rating", {"score": 1, "reason": None}),
        ("usage", {"input_tokens": 1, "output_tokens": -1, "elapsed_seconds": None}),
        ("usage", {"input_tokens": 1, "output_tokens": 2, "elapsed_seconds": True}),
        ("usage", {"input_tokens": 1, "output_tokens": 2, "elapsed_seconds": -0.1}),
        ("usage", {"input_tokens": MAX_USAGE_COUNT + 1, "output_tokens": None,
                   "elapsed_seconds": None}),
        ("usage", {"input_tokens": 1, "output_tokens": None, "elapsed_seconds": None,
                   "by_request": {"private-id": 1}}),
        ("approved", True),
    ],
)
def test_invalid_edit_has_a_closed_refusal(field, invalid):
    binding = _binding()
    document = {**_decision(binding), field: invalid}
    for call in (lambda: validate(document), lambda: assess(binding, document, complete=False)):
        with pytest.raises(ValueError, match=r"^assessment_invalid$"):
            call()


def test_private_document_byte_bound_counts_utf8():
    document = _decision(_binding())
    row = {**_claim(), "claim": "📋" * MAX_NOTE_LENGTH}
    document["claims"] = [row] * 15
    assert len(canonical_json(document).encode("utf-8")) <= MAX_ASSESSMENT_BYTES
    validate(document)
    document["claims"].append(row)
    assert len(document["claims"]) < MAX_CLAIMS
    assert len(canonical_json(document).encode("utf-8")) > MAX_ASSESSMENT_BYTES
    with pytest.raises(ValueError, match=r"^assessment_invalid$"):
        validate(document)
