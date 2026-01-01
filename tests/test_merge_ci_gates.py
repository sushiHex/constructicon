"""Exercise the merge aggregate and pin its complete workflow dependency set."""

import os
import re
import subprocess
import textwrap
from pathlib import Path

import pytest

from tests.ci_cache_policy import assert_only_archive_cache_is_advisory
from tests.test_m8_operator_commands import _bash

WORKFLOWS = Path(__file__).parents[1] / ".github/workflows"
PORTABLE_JOBS = {"windows-discovery", "macos", "verify", "mutations"}
SCOPE_JOBS = {"classify", "docs"}
SHARDS = ("1", "2", "3", "4")
RECEIPT = "13770 tests in 4 shares, " + "a" * 64


def _portable_gate() -> str:
    return (WORKFLOWS / "verify.yml").read_text(encoding="utf-8").split(
        "\n  verify-complete:\n", 1,
    )[1]


def _verify_job() -> str:
    workflow = (WORKFLOWS / "verify.yml").read_text(encoding="utf-8")
    return workflow.split("\n  verify:\n", 1)[1].split("\n  mutations:\n", 1)[0]


def test_portable_aggregate_covers_every_other_job_and_always_runs() -> None:
    workflow = (WORKFLOWS / "verify.yml").read_text(encoding="utf-8")
    jobs = set(re.findall(r"^  ([\w-]+):$", workflow.split("\njobs:\n", 1)[1], re.M))
    assert jobs == PORTABLE_JOBS | SCOPE_JOBS | {"verify-complete"}
    gate = _portable_gate()
    assert "    if: always()\n" in gate
    needs = re.search(r"^    needs: \[([^\]]+)\]$", gate, re.M)
    assert needs is not None
    assert {item.strip() for item in needs[1].split(",")} == PORTABLE_JOBS | SCOPE_JOBS
    for job, variable in (
        ("classify", "CLASSIFICATION"), ("docs", "DOCS"),
        ("windows-discovery", "WINDOWS_DISCOVERY"), ("macos", "MACOS"),
        ("verify", "VERIFY"),
        ("mutations", "MUTATIONS"),
    ):
        assert f"          {variable}: ${{{{ needs.{job}.result }}}}" in gate
    assert "      fail-fast: false\n" in workflow
    assert "          SCOPE: ${{ needs.classify.outputs.scope }}" in gate
    # Required outcomes stay strict; only identified archive cache transport is advisory.
    assert_only_archive_cache_is_advisory(workflow)
    assert "name:" not in gate.split("    steps:\n", 1)[0]
    assert re.findall(r"^    if: (.+)$", workflow, re.M) == [
        "needs.classify.outputs.scope == 'docs'",
        *("needs.classify.outputs.scope == 'full'" for _ in PORTABLE_JOBS),
        "always()",
    ]


def test_every_shard_receipt_reaches_the_aggregate() -> None:
    """The matrix, its outputs, the gate's inputs and its comparisons name the same shards."""
    job, gate = _verify_job(), _portable_gate()
    # Without fail-fast: false one failed shard cancels the others, which then name no fault.
    assert ("    strategy:\n      fail-fast: false\n      matrix:\n"
            "        shard: ${{ fromJSON(github.event_name == 'push' && '[1]' || "
            f"'[{', '.join(SHARDS)}]') }}}}\n    outputs:\n") in job
    assert re.findall(r"^      (shard-\d+): (.+)$", job, re.M) == [
        (f"shard-{n}", f"${{{{ steps.suite.outputs.shard-{n} }}}}") for n in SHARDS]
    assert re.findall(r"^          (SHARD_\d+): (.+)$", gate, re.M) == [
        (f"SHARD_{n}", f"${{{{ needs.verify.outputs.shard-{n} }}}}") for n in SHARDS]
    assert f'              shards="{" ".join(SHARDS)}"\n' in gate


def test_a_shard_without_its_own_receipt_fails_its_own_job_by_name() -> None:
    suite = "        id: suite\n"
    step = _verify_job().split(suite, 1)[1].split("      - name: Acquire", 1)[0]
    assert step.split("      - name: ", 1)[1].startswith(
        "Refuse a shard without its own receipt\n        env:\n"
        "          SHARD: ${{ matrix.shard }}\n"
        "          RECEIPT: ${{ steps.suite.outputs[format('shard-{0}', matrix.shard)] }}\n"
        "        run: |\n")
    shell = textwrap.dedent(step.split("        run: |\n", 1)[1])
    for receipt, code, reason in ((RECEIPT, 0, ""), ("", 1, "shard 3 published no receipt")):
        done = subprocess.run(
            [str(_bash()), "-e", "-c", shell], stdin=subprocess.DEVNULL, capture_output=True,
            env={**os.environ, "SHARD": "3", "RECEIPT": receipt}, text=True, check=False,
            timeout=30)
        assert done.returncode == code and done.stdout == ""
        assert done.stderr.startswith(reason) and bool(done.stderr) is bool(reason)


def test_windows_job_keeps_discovery_and_exercises_minimum_python_disposal() -> None:
    workflow = (WORKFLOWS / "verify.yml").read_text(encoding="utf-8")
    windows = workflow.split("\n  windows-discovery:\n", 1)[1].split("\n  macos:\n", 1)[0]
    assert 'python-version: "3.12"' in windows
    assert "tests/test_m8_discovery_procedure.py" in windows
    assert "UV_PROJECT_ENVIRONMENT: .venv311" in windows
    assert "uv run --no-active --locked --python 3.11 python -m pytest" in windows
    for target in (
        "tests/test_gitworld.py",
        "tests/test_portable_acquisition_namespace.py",
        "tests/substrate/test_pi_provider.py::"
        "test_materialized_task_reads_exact_workspace_and_closes_both_leases",
        "tests/api/test_pi_leases.py::"
        "test_scripted_read_counterfactual_simulates_effects_and_discards_both_leases",
        *(f" tests/e2e/test_{name}.py" for name in ("land", "land_page", "land_repair", "traps")),
    ):
        assert target in windows
    assert "    if: needs.classify.outputs.scope == 'full'\n" in windows
    assert not re.search(r"^        if:", windows, re.M)
    assert "continue-on-error" not in windows


def _run_portable_gate(results: dict[str, str]) -> subprocess.CompletedProcess[str]:
    shell = textwrap.dedent(_portable_gate().split("        run: |\n", 1)[1])
    environment = {**os.environ, **results}
    return subprocess.run(
        [str(_bash()), "-c", shell], stdin=subprocess.DEVNULL,
        env=environment, capture_output=True, text=True, check=False, timeout=30,
    )


def _successful_results(scope: str) -> dict[str, str]:
    return {
        "GITHUB_EVENT_NAME": "pull_request", "CLASSIFICATION": "success", "SCOPE": scope,
        "DOCS": "success" if scope == "docs" else "skipped",
        **dict.fromkeys(("WINDOWS_DISCOVERY", "MACOS", "VERIFY", "MUTATIONS"),
                        "skipped" if scope == "docs" else "success"),
        **{f"SHARD_{n}": "" if scope == "docs" else RECEIPT for n in SHARDS},
    }


@pytest.mark.parametrize("scope", ["docs", "full"])
def test_portable_gate_positively_accepts_the_complete_selected_jobs(scope: str) -> None:
    completed = _run_portable_gate(_successful_results(scope))
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout == "all selected portable jobs succeeded\n"
    assert completed.stderr == ""


@pytest.mark.parametrize("scope", ["docs", "full"])
@pytest.mark.parametrize("job", ["CLASSIFICATION", "DOCS", "WINDOWS_DISCOVERY",
                                 "VERIFY", "MUTATIONS"])
@pytest.mark.parametrize("result", ["", "success", "failure", "cancelled", "skipped",
                                    "pending", "unknown"])
def test_portable_gate_requires_exact_selected_and_unselected_states(
    scope: str, job: str, result: str,
) -> None:
    results = _successful_results(scope)
    expected = results[job]
    results[job] = result
    completed = _run_portable_gate(results)
    assert (completed.returncode == 0) is (result == expected)
    if result != expected:
        assert completed.stdout == ""


@pytest.mark.parametrize("shard", SHARDS)
@pytest.mark.parametrize("receipt", ["", RECEIPT.replace("a", "b"), "13769" + RECEIPT[5:]])
def test_portable_gate_refuses_an_absent_or_different_shard_receipt(
    shard: str, receipt: str,
) -> None:
    completed = _run_portable_gate({**_successful_results("full"), f"SHARD_{shard}": receipt})
    assert completed.returncode != 0 and completed.stdout == ""
    assert completed.stderr.splitlines() == (
        [f"shard {shard} published no receipt"] if not receipt else
        [f"shard {n} differs from shard 1: {RECEIPT} is not {receipt}" for n in SHARDS[1:]]
        if shard == "1" else
        [f"shard {shard} differs from shard 1: {receipt} is not {RECEIPT}"])


def test_portable_gate_names_every_absent_receipt_even_when_the_job_failed() -> None:
    completed = _run_portable_gate({
        **_successful_results("full"), "VERIFY": "failure", **{f"SHARD_{n}": "" for n in SHARDS}})
    assert completed.returncode != 0 and completed.stdout == ""
    assert completed.stderr.splitlines() == [f"shard {n} published no receipt" for n in SHARDS]


@pytest.mark.parametrize(("event", "receipt", "accepted"), [
    ("push", RECEIPT, True), ("push", "", False),
    ("pull_request", RECEIPT, False), ("", RECEIPT, False)])
def test_only_a_push_may_have_one_shard(event: str, receipt: str, accepted: bool) -> None:
    """One shard is the whole suite in one process. A pull request always needs all four."""
    completed = _run_portable_gate({
        **_successful_results("full"), "GITHUB_EVENT_NAME": event,
        **{f"SHARD_{n}": "" for n in SHARDS}, "SHARD_1": receipt})
    assert (completed.returncode == 0) is accepted, completed.stderr


@pytest.mark.parametrize("scope", ["", "unknown", "DOCS"])
def test_portable_gate_never_accepts_an_unknown_classification(scope: str) -> None:
    results = _successful_results("full")
    results["SCOPE"] = scope
    completed = _run_portable_gate(results)
    assert completed.returncode != 0 and completed.stdout == ""


@pytest.mark.parametrize("variable", ["CLASSIFICATION", "SCOPE", "DOCS",
                                      "WINDOWS_DISCOVERY", "VERIFY", "MUTATIONS",
                                      *(f"SHARD_{n}" for n in SHARDS)])
def test_portable_gate_refuses_absent_evidence_variables(variable: str, monkeypatch) -> None:
    results = _successful_results("full")
    results.pop(variable)
    monkeypatch.delenv(variable, raising=False)
    completed = _run_portable_gate(results)
    assert completed.returncode != 0 and completed.stdout == ""


def test_required_contexts_are_unconditional_pr_checks_without_path_filters() -> None:
    for filename, context in (
        ("verify.yml", "verify-complete"),
        ("m8-runner-qualification.yml", "qualify"),
        ("m8-containment.yml", "containment"),
    ):
        workflow = (WORKFLOWS / filename).read_text(encoding="utf-8")
        assert "  pull_request:\n" in workflow
        assert "paths:" not in workflow and "paths-ignore:" not in workflow
        assert_only_archive_cache_is_advisory(workflow)
        assert workflow.count(f"\n  {context}:\n") == 1
    qualification = (WORKFLOWS / "m8-runner-qualification.yml").read_text(encoding="utf-8")
    assert re.findall(r"^  ([\w-]+):$", qualification.split("\njobs:\n", 1)[1], re.M) == [
        "qualify",
    ]
    assert not re.search(r"^    if:", qualification, re.M)
    assert not re.search(r"^    name:", qualification, re.M)
