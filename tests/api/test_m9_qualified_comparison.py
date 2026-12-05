"""Exercise the qualified comparison through the real Codex wire adapter."""

from __future__ import annotations

import json
from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta

import pytest

from constructicon.api._m9.comparison_entry import preflight_qualified_comparison
from constructicon.api._m9.comparison_journal import reconstruct_comparison
from constructicon.api._m9.comparison_protocol import (
    synthetic_comparison_package,
    synthetic_replies,
)
from constructicon.api._m9.comparison_read import (
    ACTOR_ID,
    BINDING,
    CAPABILITY,
    bound_read_attempt,
    read_assembly_digest,
    read_grants_digest,
    read_graph,
)
from constructicon.api._m9.comparison_run import read_comparison
from constructicon.core.manifest import parse_manifest_json, source_graph_hash_for
from constructicon.core.qualification import QualificationAuthorization
from constructicon.substrate.executors.codex import CodexOperatorProvider, configuration_digest
from constructicon.substrate.executors.codex_host import READ_GRANTS, READ_PROFILE
from constructicon.substrate.executors.codex_lane import production_configuration
from constructicon.substrate.executors.linux import LinuxLauncher
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.e2e import m9_qualified_rehearsal
from tests.e2e.m9_qualified_rehearsal import run_qualified_comparison
from tests.substrate import test_codex_adapter as adapter
from tests.substrate.test_codex_protocol import completed

portable_binding = adapter.portable_binding
substituted_guard = adapter.substituted_guard


def _fixture(tmp_path, portable_binding, *, timeout_last):
    _, binding, closure = portable_binding
    configuration = production_configuration()
    package = synthetic_comparison_package().model_copy(update={
        "assembly_digest": str(read_assembly_digest()),
        "baseline_manifest": str(source_graph_hash_for(read_graph("baseline"))),
        "candidate_manifest": str(source_graph_hash_for(read_graph("candidate"))),
        "grants_digest": str(read_grants_digest()),
        "provider": CAPABILITY,
        "model": READ_GRANTS.model_selection.model,
        "configuration_digest": str(configuration_digest(configuration)),
        "generation": str(binding.sealed.operator_binding_digest),
        "deadline_seconds": READ_GRANTS.timeout_s + 30,
    })
    providers = []
    replies = synthetic_replies(package)
    for spec in package.attempts():
        bound = bound_read_attempt(package, spec)
        output = json.dumps(replies[spec.instruction], ensure_ascii=False)
        native = adapter.clean_native(records=[completed(answer=output)])
        result = replace(adapter.FINISHED, timed_out=timeout_last and spec.index == 8)
        launcher = adapter.bare_launcher(native, result)
        identity = adapter.identity_for(launcher, READ_PROFILE, binding.sealed).model_copy(
            update={"configuration_digest": configuration_digest(configuration)},
        )
        permit = QualificationAuthorization(
            authorization_id=f"test-comparison-{spec.index}",
            stage="qualification-read",
            actor_id=ACTOR_ID,
            idempotency_key=bound.idempotency_key,
            scope=bound.scope,
            binding=BINDING,
            source_graph_hash=bound.source_graph_hash,
            capability_id=CAPABILITY,
            revision=identity.revision,
            operator_binding_digest=identity.store.operator_binding_digest,
            journal=str(tmp_path / f"run-{spec.index}.sqlite"),
            max_epoch=1,
            not_after=datetime.now(UTC) + timedelta(hours=1),
            grants=READ_GRANTS,
            attempt_record=str(tmp_path / f"permit-{spec.index}.attempt"),
        )
        providers.append(CodexOperatorProvider(
            launcher=launcher, profile=READ_PROFILE, identity=identity,
            expected_account=adapter.EXPECTED, binary=adapter.BINARY,
            configuration=configuration, catalog=(), acquisition_root=tmp_path / "acquisitions",
            binding_store=binding, closure=closure, qualification=permit,
        ))
    return package, providers


@pytest.mark.parametrize("timeout_last", (False, True), ids=("success", "last-baseline-timeout"))
async def test_qualified_comparison_runs_all_eight_delivered_tasks(
    tmp_path, portable_binding, substituted_guard, timeout_last,
):
    package, providers = _fixture(tmp_path, portable_binding, timeout_last=timeout_last)
    pins = preflight_qualified_comparison(package, providers)
    assert len(set(pins)) == 8
    assert not any(provider.launcher.calls for provider in providers)
    assert not list(tmp_path.glob("run-*.sqlite"))
    directory = tmp_path / "comparison"
    report = await run_qualified_comparison(directory, package, providers, expected_manifests=pins)
    assert len(report.attempts) == 8
    assert report.stop_reason == ("timeout" if timeout_last else None), report
    assert report.score.verdict == (
        "inconclusive" if timeout_last else "exploratory improvement"
    )
    assert report.score.observed_order == tuple(range(1, 9))
    assert [row.spec.arm for row in report.attempts] == [
        "baseline", "candidate", "candidate", "baseline",
        "baseline", "candidate", "candidate", "baseline",
    ]
    for row, provider, pin in zip(report.attempts, providers, pins, strict=True):
        spec = row.spec
        bound = bound_read_attempt(package, spec)
        (turn,) = [
            request for request in provider.launcher.native.received
            if request.get("method") == "turn/start"
        ]
        assert turn["params"]["input"] == [{"type": "text", "text": spec.instruction}]
        assert row.dispatched_at is not None
        assert row.evidence is not None
        assert row.evidence.run_id == bound.run_id
        assert row.evidence.execution_manifest == str(pin)
        if row.evidence.status == "success":
            expected = synthetic_replies(package)[spec.instruction]
            assert row.evidence.output == json.dumps(expected, ensure_ascii=False).encode()
        journal = SqliteJournal(provider.qualification.journal)
        stored = journal.load_manifest_json(pin)
        assert stored is not None
        manifest = parse_manifest_json(stored)
        assert str(manifest.source_graph_hash) == spec.manifest
        assert journal.run_inputs(bound.run_id) == bound.inputs
        assert journal.snapshot().stable_version(bound.definition.name) is None
        (lease,) = journal.capability_leases(bound.run_id)
        assert (lease.state, lease.disposition) == ("closed", "released")
    assert report.score.pairs[-1].baseline.reason == (
        "timeout" if timeout_last else "pass"
    )
    assert read_comparison(directory) == report
    permits = tuple(provider.qualification for provider in providers)
    verified = reconstruct_comparison(
        report, package, expected_package_digest=package.digest,
        expected_manifests=pins, authorizations=permits,
    )
    assert verified.score == report.score
    assert len(verified.usage) == 8
    forged = report.model_copy(update={"score": report.score.model_copy(update={
        "baseline_passes": 0,
    })})
    with pytest.raises(ValueError, match="comparison-verifier-operator-score"):
        reconstruct_comparison(
            forged, package, expected_package_digest=package.digest,
            expected_manifests=pins, authorizations=permits,
        )
    with pytest.raises(ValueError, match="comparison-native-run-cardinality"):
        reconstruct_comparison(
            report, package, expected_package_digest=package.digest,
            expected_manifests=pins, authorizations=tuple(reversed(permits)),
        )
    with pytest.raises(FileExistsError):
        await run_qualified_comparison(directory, package, providers, expected_manifests=pins)
    assert [len(provider.launcher.calls) for provider in providers] == [1] * 8


async def test_last_permit_pins_are_checked_before_any_comparison_dispatch(
    tmp_path, portable_binding, substituted_guard,
):
    package, providers = _fixture(tmp_path, portable_binding, timeout_last=False)
    pins = preflight_qualified_comparison(package, providers)
    providers[-1].qualification = providers[0].qualification
    directory = tmp_path / "comparison"
    with pytest.raises(ValueError, match="does not bind this comparison attempt"):
        await run_qualified_comparison(directory, package, providers, expected_manifests=pins)
    assert not directory.exists()
    assert not any(provider.launcher.calls for provider in providers)
    assert not list(tmp_path.glob("run-*.sqlite"))


async def test_preflight_manifest_mismatch_refuses_before_reservation(
    tmp_path, portable_binding, substituted_guard,
):
    package, providers = _fixture(tmp_path, portable_binding, timeout_last=False)
    pins = preflight_qualified_comparison(package, providers)
    directory = tmp_path / "comparison"
    with pytest.raises(ValueError, match="manifests differ from the frozen preflight"):
        await run_qualified_comparison(
            directory, package, providers, expected_manifests=tuple(reversed(pins)),
        )
    assert not directory.exists()
    assert not any(provider.launcher.calls for provider in providers)


async def test_rehearsal_refuses_physical_launcher_before_reservation(
    tmp_path, portable_binding, substituted_guard,
):
    package, providers = _fixture(tmp_path, portable_binding, timeout_last=False)
    pins = preflight_qualified_comparison(package, providers)
    scripted = providers[-1].launcher
    providers[-1].launcher = LinuxLauncher(**{
        field.name: getattr(scripted, field.name) for field in fields(LinuxLauncher) if field.init
    })
    directory = tmp_path / "comparison"
    with pytest.raises(ValueError, match="scripted native byte peer"):
        await run_qualified_comparison(directory, package, providers, expected_manifests=pins)
    assert not directory.exists()
    assert not any(provider.launcher.calls for provider in providers[:-1])


class Interrupted(BaseException):
    pass


async def test_committed_native_attempt_survives_lost_comparison_receipt(
    tmp_path, portable_binding, substituted_guard, monkeypatch,
):
    package, providers = _fixture(tmp_path, portable_binding, timeout_last=False)
    pins = preflight_qualified_comparison(package, providers)
    directory = tmp_path / "comparison"
    execute = m9_qualified_rehearsal._execute

    async def interrupt_after_read(plan, spec):
        receipt = await execute(plan, spec)
        assert receipt.status == "success"
        assert receipt.execution_manifest == str(pins[0])
        assert json.loads(plan.attempt_record.read_bytes())["dispatch"] == "completed"
        raise Interrupted

    with monkeypatch.context() as patch:
        patch.setattr(m9_qualified_rehearsal, "_execute", interrupt_after_read)
        with pytest.raises(Interrupted):
            await run_qualified_comparison(directory, package, providers, expected_manifests=pins)
    report = read_comparison(directory)
    assert report.stop_reason == "uncertain"
    assert report.score.verdict == "inconclusive"
    (row,) = report.attempts
    assert row.spec.index == 1 and row.evidence is None and row.completed_at is None
    for target in (directory, tmp_path / "fresh-comparison"):
        with pytest.raises(FileExistsError):
            await run_qualified_comparison(target, package, providers, expected_manifests=pins)
    assert [len(provider.launcher.calls) for provider in providers] == [1] + [0] * 7
