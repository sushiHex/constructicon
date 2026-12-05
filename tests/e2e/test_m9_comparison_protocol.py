"""The offline M9 scorer binds the frozen experiment before judging answers."""

import pytest

from constructicon.api._m9.comparison_protocol import (
    CITATION,
    AttemptEvidence,
    output_sha256,
    parse_diagnosis,
    score_comparison,
    synthetic_attempt_evidence,
    synthetic_comparison_package,
)
from constructicon.core.identity import canonical_json


def test_exact_treatment_order_and_empty_context():
    package = synthetic_comparison_package()
    attempts = package.attempts()
    assert [(row.case_id, row.arm) for row in attempts] == [
        ("case-a", "baseline"),
        ("case-a", "candidate"),
        ("case-b", "candidate"),
        ("case-b", "baseline"),
        ("case-c", "baseline"),
        ("case-c", "candidate"),
        ("case-d", "candidate"),
        ("case-d", "baseline"),
    ]
    for first, second in zip(attempts[::2], attempts[1::2], strict=True):
        baseline, candidate = (first, second) if first.arm == "baseline" else (second, first)
        assert candidate.task().instruction.replace(f" {CITATION}", "", 1) == baseline.instruction
        assert candidate.task().context == baseline.task().context == ()
        assert candidate.task().response_schema is baseline.task().response_schema is None
        assert candidate.input_digest == baseline.input_digest
        assert candidate.max_output_bytes == baseline.max_output_bytes
        assert candidate.deadline_seconds == baseline.deadline_seconds
        assert candidate.manifest != baseline.manifest
    for case, first in zip(package.exam.cases, attempts[::2], strict=True):
        assert case.case_id == first.case_id
        assert canonical_json(case.input) in first.instruction
        assert "expected_label" not in first.instruction
    assert package.exam.digest == output_sha256(package.exam.canonical_bytes)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"classification":"network","classification":"storage","evidence_id":null}',
        b'{"classification":"network","evidence_id":{"inner":1,"inner":2}}',
        b'{"classification":"network","evidence_id":null,"extra":true}',
        b'{"classification":"Network","evidence_id":null}',
        b'{"classification":"network","evidence_id":4}',
        b'{"classification":"network","evidence_id":"\\ud800"}',
        b'{"classification":"network"}',
        b'{"classification":"network","evidence_id":null} {}',
        b"[]",
        b"\xff",
        b"[" * 2048 + b"]" * 2048,
    ],
)
def test_parser_rejects_non_strict_answers(raw):
    with pytest.raises(ValueError, match="one strict diagnosis"):
        parse_diagnosis(raw, 65536)


def test_parser_counts_exact_bytes_without_normalization():
    raw = '{"classification":"network","evidence_id":"é "}'.encode()
    assert parse_diagnosis(raw, len(raw)).evidence_id == "é "
    with pytest.raises(ValueError, match="output byte limit"):
        parse_diagnosis(raw, len(raw) - 1)
    assert (
        parse_diagnosis(b'{"classification":"network","evidence_id":null}', 100).evidence_id is None
    )


def test_three_verdicts_preserve_all_pairs_and_evidence():
    package = synthetic_comparison_package()
    rows = tuple(synthetic_attempt_evidence(spec) for spec in package.attempts())
    positive = score_comparison(package, rows)
    assert positive.verdict == "exploratory improvement"
    assert (positive.baseline_passes, positive.candidate_passes) == (3, 4)
    assert len(positive.pairs) == 4
    assert positive.pairs[0].baseline.reason == "missing evidence ID"
    assert positive.observed_order == tuple(range(1, 9))
    assert positive.pairs[3].baseline.finished_at == rows[-1].finished_at

    with_candidate_failure = list(rows)
    old = rows[6]
    with_candidate_failure[6] = AttemptEvidence.capture(
        spec=old.spec,
        run_id=old.run_id,
        checkpoint=old.checkpoint,
        output=b'{"classification":"network","evidence_id":null}',
        status="success",
        started_at=old.started_at,
        finished_at=old.finished_at,
    )
    negative = score_comparison(package, with_candidate_failure)
    assert negative.verdict == "no demonstrated improvement"
    assert negative.pairs[3].candidate.reason == "wrong classification"

    incomplete = score_comparison(package, rows[:-1])
    assert incomplete.verdict == "inconclusive"
    assert len(incomplete.pairs) == 4
    assert incomplete.pairs[3].baseline.reason == "missing"


def test_altered_and_crossed_evidence_cannot_support_a_result():
    package = synthetic_comparison_package()
    rows = tuple(synthetic_attempt_evidence(spec) for spec in package.attempts())
    for altered in (
        rows[0].model_copy(update={"checkpoint": "some-other-checkpoint"}),
        rows[0].model_copy(update={"output": rows[1].output}),
        rows[0].model_copy(
            update={
                "output": rows[1].output,
                "output_digest": rows[1].output_digest,
            }
        ),
        rows[0].model_copy(update={"status": "partial"}),
        rows[0].model_copy(
            update={
                "spec": rows[0].spec.model_copy(
                    update={
                        "instruction": rows[1].spec.instruction,
                    }
                )
            }
        ),
        rows[1],
    ):
        report = score_comparison(package, (altered, *rows[1:]))
        assert report.verdict == "inconclusive"
        assert not report.pairs[0].baseline.passed
        assert report.provenance_faults


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        ("timeout", "timeout"),
        ("partial", "partial"),
        ("refused", "refused"),
        ("failed", "failed"),
        ("success", "malformed"),
    ],
)
def test_last_baseline_operational_failure_cannot_demonstrate_improvement(status, reason):
    package = synthetic_comparison_package()
    rows = tuple(synthetic_attempt_evidence(spec) for spec in package.attempts())
    last = rows[-1]
    terminal_failure = AttemptEvidence.capture(
        spec=last.spec,
        run_id=last.run_id,
        checkpoint=last.checkpoint,
        output=b"",
        status=status,
        started_at=last.started_at,
        finished_at=last.finished_at,
    )
    report = score_comparison(package, (*rows[:-1], terminal_failure))
    assert report.pairs[3].baseline.reason == reason
    assert report.candidate_passes == 4
    assert report.verdict == "inconclusive"
    assert report.stop_reason == f"attempt 8: {reason}"
    assert not report.provenance_faults
