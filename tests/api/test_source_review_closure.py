"""Source review delivery needs both affirmative journal and Git facts."""

from __future__ import annotations

import hashlib
import sys
from types import SimpleNamespace

import pytest
from examples.change_review_commit import expected_review_objects
from examples.source_review_rehearsal import _prepare

from constructicon.api.change_review_source import SCOPE
from constructicon.api.claude_qualification import CAPABILITY, EXECUTOR, WORKSPACE
from constructicon.api.source_review_closure import (
    require_source_review_closure,
    require_source_review_recovery,
)
from constructicon.core.address import ExecutionPath, RunId
from constructicon.core.errors import ContractViolation
from constructicon.core.grants import Posture
from constructicon.core.identity import canonical_json
from constructicon.core.manifest import (
    SELF_BINDING,
    SELF_CAPABILITY,
    CapabilityBinding,
    CapabilityLease,
    manifest_hash_for,
)
from constructicon.core.run import RunStatus
from constructicon.core.workspace import acquisition_id_for, lease_id_for
from constructicon.substrate.git.acquisition import AcquisitionClosure, AcquisitionPaths
from constructicon.substrate.git.authority import GitAuthority
from constructicon.substrate.git.contained import ContainedWorkspaceProvider
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.run_worlds import sealed_test_manifest, start_test_run
from tests.substrate.test_contained_workspace import context

RUN = RunId("source-review-closure-fixture")


@pytest.mark.parametrize(("defect", "message"), [
    (None, None),
    ("running", "terminal event"),
    ("missing lease", "exactly two"),
    ("extra lease", "exactly two"),
    ("discarded", "expected release"),
    ("foreign window", "reference differs"),
    ("foreign provider", "reference differs"),
    ("missing Git ref", "no Git closure"),
    ("missing guard", "guard is unavailable"),
    ("extra payload", "unaccounted"),
    ("extra guard", "unaccounted"),
    ("dangling payload", "payload remains"),
])
@pytest.mark.skipif(sys.platform != "linux", reason="Linux custody and Git authority")
def test_source_review_requires_exact_closure(tmp_path, defect, message):
    document = b"review document/2\nbefore-bytes 1\nafter-bytes 1\n1\n--- AFTER ---\n2"
    _, commit = expected_review_objects(document)
    window = _prepare(document, tmp_path, size=len(document),
                      sha256=hashlib.sha256(document).hexdigest(), commit=commit)
    authority = GitAuthority(window.authority, window.directory / "legacy")
    workspace = ContainedWorkspaceProvider(
        authority, root=window.workspace_root, target_ref="refs/heads/review",
        provider_id="fixture-workspace", posture=Posture.READ, launcher=SimpleNamespace(),
        source_review_custody=window,
    )
    executor = SimpleNamespace(
        workspace_provider=workspace, closure=AcquisitionClosure(authority),
        acquisition_root=window.executor_root, expected_base=commit,
        identity=SimpleNamespace(revision="claude-fixture", store=SimpleNamespace(
            operator_binding_digest="sha256:" + "1" * 64,
        )), workspace_capability_id="owned-workspace", workspace_revision="workspace-fixture",
    )
    draft = sealed_test_manifest().model_copy(update={"capability_bindings": (
        CapabilityBinding(scope=SCOPE, binding=SELF_BINDING, capability_id=SELF_CAPABILITY,
                          revision="0", effective_grants=context().binding.effective_grants),
        CapabilityBinding(scope=SCOPE, binding=EXECUTOR, capability_id=CAPABILITY,
                          revision=executor.identity.revision,
                          effective_grants=context().binding.effective_grants),
        CapabilityBinding(scope=SCOPE, binding=WORKSPACE,
                          capability_id=executor.workspace_capability_id,
                          revision=executor.workspace_revision,
                          effective_grants=context().binding.effective_grants),
    )})
    manifest = draft.model_copy(update={"manifest_hash": manifest_hash_for(draft)})
    journal = SqliteJournal(tmp_path / "fixture.sqlite")
    journal.create_run(RUN, manifest_json=manifest.model_dump_json(),
                       manifest_hash=manifest.manifest_hash, input_hash=manifest.input_hash,
                       inputs={})
    worker = start_test_run(journal, RUN, owner_id="closure-fixture")
    path = ExecutionPath(scope=SCOPE)
    bindings = (EXECUTOR,) if defect == "missing lease" else (EXECUTOR, WORKSPACE)
    if defect == "extra lease":
        bindings = (*bindings, "unexpected")
    for binding in bindings:
        logical = lease_id_for(RUN, path, binding)
        acquisition = acquisition_id_for(logical, worker.epoch)
        reference = {"schema_version": 2, "window": window.window_id,
                     "acquisition": acquisition}
        if binding == EXECUTOR:
            root = window.executor_root
            reference.update(binding=executor.identity.store.operator_binding_digest,
                             revision=executor.identity.revision, run=RUN, path=path,
                             manifest=manifest.manifest_hash)
        else:
            root = window.workspace_root
            reference.update(provider=workspace.provider_id, base=commit)
        injected = defect if binding == WORKSPACE else None
        if injected == "foreign window":
            reference["window"] = "0" * 32
        if injected == "foreign provider":
            reference["provider"] = "other"
        journal.record_capability_lease(worker, CapabilityLease(
            lease_id=logical, acquisition_epoch=worker.epoch, run_id=RUN,
            binding_id=binding, path=path, state="active", resource_ref=canonical_json(reference),
        ))
        journal.transition_capability_lease(
            worker, lease_id=logical, acquisition_epoch=worker.epoch,
            expected=frozenset({"active"}), target="closed",
            disposition="discarded" if injected == "discarded" else "released",
        )
        paths = AcquisitionPaths(root, acquisition)
        paths.guard.parent.mkdir(exist_ok=True)
        if injected != "missing guard":
            paths.guard.touch()
        if injected != "missing Git ref":
            workspace.closure.commit(paths)
        paths.payload.parent.mkdir(exist_ok=True)
        if injected == "extra payload":
            (paths.payload.parent / "unrecorded").mkdir()
        if injected == "extra guard":
            (paths.guard.parent / "unrecorded").touch()
        if injected == "dangling payload":
            paths.payload.symlink_to("missing")
    if defect != "running":
        journal.transition_run(worker, expected=frozenset({RunStatus.RUNNING}),
                               target=RunStatus.SUCCEEDED, event_kind="RunSucceeded")
    if defect in (None, "running"):
        with pytest.raises(ContractViolation, match="not abandoned"):
            require_source_review_recovery(journal, RUN, custody=window, executor=executor)
    if message is None:
        require_source_review_closure(journal, RUN, custody=window, executor=executor)
    else:
        with pytest.raises(ContractViolation, match=message):
            require_source_review_closure(journal, RUN, custody=window, executor=executor)
