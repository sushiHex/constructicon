"""Existing lease identities own inert workspace views and physical recovery."""

from __future__ import annotations

import asyncio
import copy
import io
import os
import random
import shutil
import subprocess
import sys
import tarfile
import threading
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from constructicon.core.address import ExecutionPath, RunId, ScopePath
from constructicon.core.errors import ContractViolation
from constructicon.core.grants import EffectiveGrants, ModelSelection, Posture
from constructicon.core.identity import digest
from constructicon.core.manifest import CapabilityBinding, CapabilityLease
from constructicon.core.run import RunLease
from constructicon.core.workspace import LeaseContext, StaleAcquisition, acquisition_id_for
from constructicon.substrate.executors.linux import ProcessLimits, ProcessResult
from constructicon.substrate.git.acquisition import AcquisitionPaths, acquisition_guard
from constructicon.substrate.git.authority import GitAuthority
from constructicon.substrate.git.contained import ContainedWorkspaceProvider
from constructicon.substrate.git.process import GitProcess
from tests.gitworld import SEED_CALC, let_attributes_count, push_to_main, seed_authority
from tests.substrate.test_linux_containment import launcher as launcher

LINUX = pytest.mark.skipif(
    sys.platform != "linux", reason="physical acquisition guard requires Linux",
)


def context(*, epoch=1, posture=Posture.READ, binding="workspace", run_id="workspace-run"):
    scope = ScopePath(segments=("root", "worker"))
    return LeaseContext(
        run_lease=RunLease(run_id=RunId(run_id), owner_id=f"owner-{epoch}", epoch=epoch,
                           expires_at=datetime.now(UTC) + timedelta(minutes=5)),
        binding=CapabilityBinding(
            scope=scope, binding=binding, capability_id="owned-workspace", revision="test",
            effective_grants=EffectiveGrants(
                posture=posture, model_selection=ModelSelection(kind="backend_default"),
                effort=None,
                allowed_tools=(), env_allowlist=(), network="none", timeout_s=30,
            ),
        ),
        path=ExecutionPath(scope=scope), manifest_hash=digest("test-manifest", 1, "workspace"),
    )


def stale_row(acquired, ctx):
    return StaleAcquisition(lease=CapabilityLease(
        lease_id=acquired.lease_id, acquisition_epoch=ctx.run_lease.epoch,
        run_id=ctx.run_lease.run_id, binding_id=ctx.binding.binding, path=ctx.path,
        state="active", resource_ref=acquired.resource_ref,
    ), disposition="discard")


@pytest.fixture
def provider(tmp_path):
    authority = GitAuthority(seed_authority(tmp_path), tmp_path / "legacy")
    # READ export/lease tests do not execute a process boundary. The physical
    # staging test below substitutes the real provisioned launcher explicitly.
    return ContainedWorkspaceProvider(
        authority, root=tmp_path / "owned", target_ref="refs/heads/main",
        provider_id="test-workspace", posture=Posture.READ,
        launcher=SimpleNamespace(limits=ProcessLimits()),
    )


@pytest.fixture
def read_export(provider, tmp_path, monkeypatch):
    # Windows cannot inherit the physical acquisition guard. Substitute only
    # that primitive; the real Git pump, disk tar, extractor and comparison run.
    if sys.platform != "linux":
        from constructicon.substrate.git import contained

        @asynccontextmanager
        async def guard(paths):
            with (tmp_path / "portable.guard").open("wb") as stream:
                yield stream.fileno()

        monkeypatch.setattr(contained, "acquisition_guard", guard)
        original = GitProcess.run

        async def run(self, *args, **kwargs):
            if kwargs.get("guard") is not None:
                os.fstat(kwargs["guard"])
                kwargs["guard"] = None
            return await original(self, *args, **kwargs)

        monkeypatch.setattr(GitProcess, "run", run)
    return provider


async def test_read_disk_export_crosses_stdout_bound_and_verifies_exact_tree(
    read_export, monkeypatch,
):
    provider = read_export
    contents = "bounded tree bytes\n" * 512
    base = push_to_main(Path(provider.authority.repository_id),
                        {"nested/content.txt": contents}, "disk export")
    provider.launcher.limits = ProcessLimits(artifact_bytes=1024)
    # Positively exercise the old failure through the real producer/pump.
    with pytest.raises(ContractViolation, match="output exceeds"):
        await provider._export("archive", "--format=tar", base)
    original = GitProcess.run
    observed = []

    async def run(self, *args, **kwargs):
        assert kwargs.get("guard") is not None
        output = await original(self, *args, **kwargs)
        if args[0] == "archive":
            assert output == b"", "tar crossed the stdout pump"
            archive = Path(next(arg.removeprefix("--output=") for arg in args
                                if arg.startswith("--output=")))
            assert archive.is_absolute() and archive.stat().st_size > self.limits.artifact_bytes
            observed.append(archive)
        return output

    monkeypatch.setattr(GitProcess, "run", run)
    acquired = await provider.acquire(context())
    await acquired.materialize()
    view = acquired.resource
    assert view.ready and (Path(view.path) / "nested/content.txt").read_text() == contents
    assert len(observed) == 1 and not observed[0].exists()
    assert set(view.paths.payload.iterdir()) == {Path(view.path)}
    assert provider.authority.resolve_ref("refs/heads/main") == base


@pytest.mark.parametrize("attribute", ["export-ignore", "export-subst"])
async def test_read_workspace_refuses_lossy_git_archive(read_export, attribute):
    provider = read_export
    push_to_main(Path(provider.authority.repository_id), {
        ".gitattributes": f"stamp.txt {attribute}\n", "stamp.txt": "$Format:%H$\n",
    }, "lossy archive")
    let_attributes_count(Path(provider.authority.repository_id))
    acquired = await provider.acquire(context())
    with pytest.raises(ContractViolation, match="differs from the exact Git tree"):
        await acquired.materialize()
    assert not acquired.resource.ready and not Path(acquired.resource.path).exists()
    assert not (acquired.resource.paths.payload / "snapshot.tar").exists()


async def test_no_attribute_of_a_commit_changes_a_read_workspace(read_export):
    push_to_main(Path(read_export.authority.repository_id), {
        ".gitattributes": "gone.txt export-ignore\nstamp.txt export-subst\n",
        "gone.txt": "still here\n", "stamp.txt": "$Format:%H$\n",
    }, "attributes")
    acquired = await read_export.acquire(context())
    await acquired.materialize()
    assert (Path(acquired.resource.path) / "gone.txt").read_text() == "still here\n"
    assert (Path(acquired.resource.path) / "stamp.txt").read_text() == "$Format:%H$\n"


@pytest.mark.parametrize("mode", ["100755", "120000"])
async def test_read_disk_export_preserves_git_executable_and_internal_symlink(
    read_export, mode,
):
    provider = read_export
    authority = provider.authority
    base = authority.resolve_ref("refs/heads/main")
    # Git's actual tree and archive are the producer, including on platforms
    # where checkout mode handling cannot create this tree representation.
    raw = "test_calc.py" if mode == "120000" else "#!/bin/sh\n"
    oid = authority._run("hash-object", "-w", "--stdin", input_text=raw).stdout.strip()
    inventory = authority._run("ls-tree", base).stdout
    tree = authority._run(
        "mktree", input_text=inventory + f"{mode} blob {oid}\trun\n",
    ).stdout.strip()
    commit = authority._run(
        "commit-tree", tree, "-p", base, input_text="tree modes\n",
    ).stdout.strip()
    authority._run("update-ref", "refs/heads/main", commit)
    acquired = await provider.acquire(context())
    await acquired.materialize()
    exported = Path(acquired.resource.path) / "run"
    assert acquired.resource.ready
    if mode == "120000" and os.name != "nt":
        assert exported.is_symlink() and os.readlink(exported) == raw
    else:
        assert exported.read_text() == raw
        if os.name != "nt":
            assert exported.stat().st_mode & 0o111
    assert not (acquired.resource.paths.payload / "snapshot.tar").exists()


@pytest.mark.parametrize("damage", ["traversal", "external-symlink", "blob", "archive-failure"])
async def test_read_export_refuses_hostile_or_failed_archive_and_cleans_its_claim(
    read_export, monkeypatch, tmp_path, damage,
):
    provider = read_export
    original = GitProcess.run

    async def run(self, *args, **kwargs):
        output = await original(self, *args, **kwargs)
        if args[0] == "archive":
            archive = Path(next(arg.removeprefix("--output=") for arg in args
                                if arg.startswith("--output=")))
            assert archive.is_file() and archive.stat().st_size > 0
            if damage == "archive-failure":
                raise ContractViolation("scripted archive failed after writing")
            with tarfile.open(archive, "w") as tar:
                member = tarfile.TarInfo("../escaped" if damage == "traversal" else "calc.py")
                if damage == "external-symlink":
                    member.type, member.linkname = tarfile.SYMTYPE, "../../escaped"
                    tar.addfile(member)
                else:
                    member.size = 5
                    tar.addfile(member, io.BytesIO(b"wrong"))
        return output

    monkeypatch.setattr(GitProcess, "run", run)
    acquired = await provider.acquire(context())
    # Windows gets a text file, not a link, so there only the comparison refuses it.
    unsafe = {"traversal"} if os.name == "nt" else {"traversal", "external-symlink"}
    error = tarfile.FilterError if damage in unsafe else ContractViolation
    with pytest.raises(error):
        await acquired.materialize()
    assert not acquired.resource.ready and not Path(acquired.resource.path).exists()
    assert not (acquired.resource.paths.payload / "snapshot.tar").exists()
    assert not (acquired.resource.paths.payload / "escaped").exists()
    assert not (tmp_path / "escaped").exists()


@pytest.mark.parametrize("existing", ["archive", "workspace", "archive-symlink"])
async def test_read_export_refuses_existing_neighbors_without_overwrite_or_deletion(
    read_export, tmp_path, existing,
):
    acquired = await read_export.acquire(context())
    view = acquired.resource
    view.paths.payload.mkdir(parents=True)
    sentinel = tmp_path / "sentinel"
    sentinel.write_bytes(b"not this export's bytes")
    archive = view.paths.payload / "snapshot.tar"
    if existing == "workspace":
        Path(view.path).mkdir()
        neighbor = Path(view.path) / "sentinel"
        neighbor.write_bytes(sentinel.read_bytes())
    elif existing == "archive-symlink":
        try:
            archive.symlink_to(sentinel)
        except OSError as exc:
            if os.name == "nt" and exc.winerror == 1314:
                pytest.skip("Windows account cannot create symbolic links")
            raise
        neighbor = archive
    else:
        archive.write_bytes(sentinel.read_bytes())
        neighbor = archive
    with pytest.raises(FileExistsError):
        await acquired.materialize()
    assert not view.ready and neighbor.read_bytes() == sentinel.read_bytes()
    if existing == "archive-symlink":
        assert archive.is_symlink()
    if existing == "workspace":
        assert not archive.exists()


async def test_read_archive_cancellation_removes_claimed_tar_before_return(
    read_export, monkeypatch,
):
    original = GitProcess.run
    written = asyncio.Event()

    async def run(self, *args, **kwargs):
        output = await original(self, *args, **kwargs)
        if args[0] == "archive":
            written.set()
            await asyncio.Event().wait()
        return output

    monkeypatch.setattr(GitProcess, "run", run)
    acquired = await read_export.acquire(context())
    task = asyncio.create_task(acquired.materialize())
    try:
        async with asyncio.timeout(5):
            await written.wait()
        archive = acquired.resource.paths.payload / "snapshot.tar"
        assert archive.is_file() and archive.stat().st_size > 0
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not acquired.resource.ready and not archive.exists()
        assert not Path(acquired.resource.path).exists()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_acquire_and_close_before_materialization_are_physically_inert(provider):
    acquired = await provider.acquire(context())
    assert not provider.root.exists()
    assert not provider.closure.is_closed(acquired.resource.paths)
    result = await provider.close(acquired, "discard")
    assert result.disposition == "discarded" and not provider.root.exists()
    assert not provider.closure.is_closed(acquired.resource.paths)
    with pytest.raises(ContractViolation, match="locally closed"):
        await acquired.materialize()
    assert not provider.root.exists()


async def test_incompatible_posture_is_refused_without_allocation(provider):
    with pytest.raises(ContractViolation, match="posture"):
        await provider.acquire(context(posture=Posture.WRITE))
    assert not provider.root.exists()


async def test_crash_helper_graph_is_admissible_without_a_linux_host(provider, tmp_path):
    from constructicon.api.system import Constructicon
    from constructicon.core.control import RunSubmission
    from constructicon.runtime.registry import CapabilityDescriptor
    from constructicon.substrate.journal.sqlite import SqliteJournal
    from tests.api.test_control_response_loss import RUN_ACTOR, _fresh_control, _PassiveHost
    from tests.substrate._lease_owner import register_read

    journal = SqliteJournal(tmp_path / "portable.sqlite")
    system = Constructicon(journal=journal, capabilities={"snapshot": provider}, catalog={
        "snapshot": CapabilityDescriptor(
            capability_id="snapshot", kind="workspace.snapshot", leased=True,
            revision="test-snapshot", requires_posture=Posture.READ,
        ),
    })
    control = _fresh_control(system, journal, "portable", run_host=_PassiveHost())
    await control.startup()
    try:
        graph = await register_read(control)
        submitted = await control.runs_start(
            RUN_ACTOR, proposal=graph, inputs={"issue": {"title": "physical lease"}},
            idempotency_key="portable-admission",
        )
        assert isinstance(submitted, RunSubmission), submitted
        assert not provider.root.exists()  # Admission is not materialization.
    finally:
        await control.shutdown()


@LINUX
async def test_recorded_never_started_acquisition_is_fenced_without_current_base(provider):
    old = context()
    acquired = await provider.acquire(old)
    provider.authority._run("update-ref", "-d", "refs/heads/main")
    await provider.reconcile(context(epoch=2), (stale_row(acquired, old),))
    assert provider.closure.is_closed(acquired.resource.paths)
    assert acquired.resource.paths.guard.is_file()
    assert not acquired.resource.paths.payload.exists()
    with pytest.raises(ContractViolation, match="permanently closed"):
        await acquired.materialize()
    assert not acquired.resource.paths.payload.exists()


@LINUX
async def test_waiting_materializer_cannot_recreate_disposed_payload(provider):
    old = context()
    acquired = await provider.acquire(old)
    paths = acquired.resource.paths
    fresh = AcquisitionPaths(provider.root, acquisition_id_for(acquired.lease_id, 2))
    fresh.payload.mkdir(parents=True)
    (fresh.payload / "sentinel").write_text("current")
    async with acquisition_guard(paths):
        producer = asyncio.create_task(acquired.materialize())
        await asyncio.sleep(.02)
        assert acquired.resource.entered and not paths.payload.exists()
        recovery = asyncio.create_task(provider.reconcile(
            context(epoch=2), (stale_row(acquired, old),),
        ))
        async with asyncio.timeout(5):
            while not provider.closure.is_closed(paths):
                await asyncio.sleep(.01)
        assert not recovery.done()
    with pytest.raises(ContractViolation, match="permanently closed"):
        await producer
    await recovery
    assert not paths.payload.exists()
    assert (fresh.payload / "sentinel").read_text() == "current"


@LINUX
async def test_reconciliation_commits_revocation_before_waiting_for_physical_quiescence(provider):
    old = context()
    acquired = await provider.acquire(old)
    await acquired.materialize()
    paths = acquired.resource.paths
    recovery = None
    try:
        async with acquisition_guard(paths):
            # Exercise the actual kernel lock directly. Observing an unfinished
            # recovery task can race its still-running metadata thread even if
            # the guard was removed, and therefore cannot prove exclusion.
            import fcntl

            with paths.guard.open("rb") as contender, pytest.raises(BlockingIOError):
                fcntl.flock(contender.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            recovery = asyncio.create_task(provider.reconcile(
                context(epoch=2), (stale_row(acquired, old),),
            ))
            # The marker must commit while the producer's guard is still held.
            # A bound on this observation is not a wait for the blocked operation.
            for _ in range(100):
                if provider.closure.is_closed(paths):
                    break
                await asyncio.sleep(.01)
            assert provider.closure.is_closed(paths), "revocation waited behind physical use"
            assert not recovery.done(), "disposal passed a live producer's guard"
            assert paths.payload.exists()
    finally:
        if recovery is not None:
            await recovery
    assert not paths.payload.exists() and paths.guard.is_file()


@LINUX
async def test_recovery_waits_for_started_materialization_then_removes_it(provider):
    old = context()
    acquired = await provider.acquire(old)
    entered, finish = asyncio.Event(), asyncio.Event()
    populate = provider.populate

    async def pause(workspace, guard):
        entered.set()
        await finish.wait()
        await populate(workspace, guard)

    provider.populate = pause
    producer = asyncio.create_task(acquired.materialize())
    await entered.wait()
    recovery = asyncio.create_task(provider.reconcile(
        context(epoch=2), (stale_row(acquired, old),),
    ))
    async with asyncio.timeout(5):
        while not provider.closure.is_closed(acquired.resource.paths):
            await asyncio.sleep(.01)
    assert not recovery.done()
    finish.set()
    await producer
    await recovery
    assert not acquired.resource.paths.payload.exists()
    with pytest.raises(ContractViolation, match="permanently closed"):
        async with acquired.resource.use():
            pytest.fail("a stale view reacquired authority after disposal")


@LINUX
@pytest.mark.parametrize("mismatch", [
    "none", "path", "forged", "relocated", "provider", "epoch", "run", "posture", "closed",
])
async def test_mount_authority_comes_from_the_provider_and_exact_invocation(provider, mismatch):
    ctx = context()
    acquired = await provider.acquire(ctx)
    await acquired.materialize()
    view = acquired.resource
    call = context(binding="executor")
    assert provider.owned_view(view, call) is view
    if mismatch == "none":
        view = None
    elif mismatch == "path":
        view = SimpleNamespace(path=acquired.resource.path, git_ref=acquired.resource.git_ref)
    elif mismatch == "forged":
        view = copy.copy(view)
    elif mismatch == "relocated":
        view = replace(view, paths=AcquisitionPaths(
            provider.root / "other", view.paths.acquisition_id,
        ))
    elif mismatch == "provider":
        view = replace(view, provider=object())
    elif mismatch == "epoch":
        call = context(epoch=2, binding="executor")
    elif mismatch == "run":
        call = context(run_id="another-run", binding="executor")
    elif mismatch == "posture":
        call = context(posture=Posture.WRITE, binding="executor")
    else:
        await provider.close(acquired, "release")
    with pytest.raises(ContractViolation, match=r"provider|invocation"):
        provider.owned_view(view, call)


@LINUX
async def test_recovery_cannot_close_the_current_or_an_unrelated_epoch(provider):
    acquired = await provider.acquire(context())
    row = stale_row(acquired, context())
    for current in (context(), context(run_id="another"), context(binding="other")):
        with pytest.raises(ContractViolation, match="stale invocation"):
            await provider.reconcile(current, (row,))
    bad = replace(row, lease=row.lease.model_copy(update={"resource_ref": "{}"}))
    with pytest.raises(ValueError):
        await provider.reconcile(context(epoch=2), (bad,))
    assert not provider.closure.is_closed(acquired.resource.paths)


_GIT_PHASES = ("init", "index-pack", "update-ref", "checkout")
_PRIVATE_DIAGNOSTIC = "credential-like-marker"
_PORTABLE_STAGING = r"""
import subprocess
import sys

run = subprocess.run
program, executable, failure_phase, reason, private, *arguments = sys.argv[1:]

def launch_git(args, **kwargs):
    assert args[0] == "/usr/bin/git"
    if args[1] == failure_phase:
        print(private, file=sys.stderr)
        if reason == "spawn-failed":
            return run(["./missing-test-git", *args[1:]], **kwargs)
        return run([executable, "--fixture-forced-error", *args[1:]], **kwargs)
    return run([executable, *args[1:]], **kwargs)

subprocess.run = launch_git
sys.argv = [sys.argv[0], *arguments]
exec(program)
"""


async def test_write_population_publishes_checkout_receipt_with_exact_tree(read_export):
    provider = read_export
    provider.posture = Posture.WRITE
    raw_run = _portable_staging_run(provider, "", "")

    async def run(*args, **kwargs):
        result = await raw_run(*args, **kwargs)
        assert result.stdout == b"checkout:completed\n", result.stderr
        assert result.payload_returncode == 0
        return result

    provider.launcher.run = run
    acquired = await provider.acquire(context(posture=Posture.WRITE))
    await acquired.materialize()

    view = acquired.resource
    stage = Path(view.path)
    assert view.ready
    assert (stage / "calc.py").read_text() == SEED_CALC
    head = subprocess.run(
        [provider.git, "rev-parse", "HEAD"], cwd=stage, capture_output=True, check=True,
    )
    assert head.stdout.decode().strip() == view.base


@pytest.mark.parametrize("phase", _GIT_PHASES)
@pytest.mark.parametrize("reason", ["git-failed", "spawn-failed"])
async def test_write_population_names_git_failure_and_keeps_raw_detail_private(
    read_export, phase, reason,
):
    provider = read_export
    provider.posture = Posture.WRITE
    provider.launcher.run = _portable_staging_run(provider, phase, reason)
    acquired = await provider.acquire(context(posture=Posture.WRITE))

    with pytest.raises(ContractViolation) as raised:
        await acquired.materialize()

    view = acquired.resource
    assert str(raised.value) == (
        f"contained staging initialization failed [phase={phase}; reason={reason}]"
    )
    assert not view.ready
    assert not (Path(view.path) / "calc.py").exists()


def _portable_staging_run(provider, phase, reason):
    # Substitute the Linux launcher, retaining the actual trusted Python setup
    # and Git. Each injected subprocess fault occurs at a real invocation.
    async def run(command, *, workspace, stdin, **kwargs):
        assert command[:3] == ("/usr/bin/python3", "-I", "-c")
        assert kwargs["input_kind"] == "artifact"
        assert kwargs["posture"] is Posture.WRITE
        os.fstat(kwargs["guard_fds"][0])
        private = f"{_PRIVATE_DIAGNOSTIC} {workspace}"
        environment = {
            key: os.environ[key] for key in ("PATH", "SystemRoot") if key in os.environ
        }
        environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        git = shutil.which(provider.git)
        assert git is not None
        child = await asyncio.to_thread(
            subprocess.run, [
                sys.executable, "-I", "-c", _PORTABLE_STAGING,
                command[3], git, phase, reason, private, *command[4:],
            ], input=stdin, cwd=workspace, env=environment,
            timeout=10, capture_output=True, check=False,
        )
        if phase:
            assert private.encode() in child.stderr, child.stderr
            assert child.stdout == f"{phase}:{reason}\n".encode()
        return ProcessResult(
            child.returncode, child.stdout, child.stderr, 0,
            payload_returncode=child.returncode,
        )

    return run


@pytest.mark.parametrize(("result", "reason"), [
    (ProcessResult(0, b"checkout:completed\n", b"", 0, timed_out=True), "timeout"),
    (ProcessResult(0, b"checkout:completed\n", b"", 0, bound_exceeded="stdout"), "output-bound"),
    (ProcessResult(0, b"checkout:completed\n", b"", 0), "aborted"),
    (ProcessResult(0, b"checkout:completed\n", b"", 0, payload_returncode=1), "aborted"),
    (ProcessResult(1, b"init:git-failed\n", b"", 0), "aborted"),
    (ProcessResult(1, b"init:git-failed\n", b"", 0, payload_returncode=0), "aborted"),
    (ProcessResult(0, b"", b"", 0, payload_returncode=None), "aborted"),
    (ProcessResult(0, b"", b"", 0, payload_returncode=0), "aborted"),
    (ProcessResult(1, b"checkout:completed\n", b"", 0, payload_returncode=1), "aborted"),
    (ProcessResult(1, b"init:unknown\n", b"", 0, payload_returncode=1), "aborted"),
])
async def test_write_population_refuses_incomplete_launcher_evidence(read_export, result, reason):
    provider = read_export
    provider.posture = Posture.WRITE

    async def run(*args, **kwargs):
        return replace(result, stderr=f"{_PRIVATE_DIAGNOSTIC} {kwargs['workspace']}".encode())

    provider.launcher.run = run
    acquired = await provider.acquire(context(posture=Posture.WRITE))
    with pytest.raises(ContractViolation) as raised:
        await acquired.materialize()

    assert str(raised.value) == (
        f"contained staging initialization failed [phase=setup; reason={reason}]"
    )
    assert not acquired.resource.ready


@pytest.mark.parametrize(("error", "reason"), [(OSError, "aborted"), (TimeoutError, "timeout")])
async def test_write_population_bounds_raised_launcher_errors(read_export, error, reason):
    provider = read_export
    provider.posture = Posture.WRITE

    async def run(*args, **kwargs):
        raise error(f"{_PRIVATE_DIAGNOSTIC} {kwargs['workspace']}")

    provider.launcher.run = run
    acquired = await provider.acquire(context(posture=Posture.WRITE))
    with pytest.raises(ContractViolation) as raised:
        await acquired.materialize()

    assert str(raised.value) == (
        f"contained staging initialization failed [phase=setup; reason={reason}]"
    )
    assert not acquired.resource.ready


@pytest.mark.parametrize(("error", "reason"), [
    (ContractViolation, "failed"), (OSError, "failed"), (TimeoutError, "timeout"),
])
async def test_write_population_bounds_pack_export_errors(read_export, monkeypatch, error, reason):
    provider = read_export
    provider.posture = Posture.WRITE

    async def export(_process, *args, **kwargs):
        assert args[0] == "pack-objects"
        raise error(f"{_PRIVATE_DIAGNOSTIC} {kwargs['cwd']}")

    async def run(*args, **kwargs):
        pytest.fail("staging ran after pack export failed")

    monkeypatch.setattr(GitProcess, "run", export)
    provider.launcher.run = run
    acquired = await provider.acquire(context(posture=Posture.WRITE))
    with pytest.raises(ContractViolation) as raised:
        await acquired.materialize()

    assert str(raised.value) == (
        f"contained staging initialization failed [phase=pack-objects; reason={reason}]"
    )
    assert not acquired.resource.ready


async def test_write_population_preserves_owner_cancellation(read_export):
    provider = read_export
    provider.posture = Posture.WRITE
    launched = asyncio.Event()

    async def run(*args, **kwargs):
        launched.set()
        await asyncio.Event().wait()
        pytest.fail("the blocked launcher resumed")

    provider.launcher.run = run
    acquired = await provider.acquire(context(posture=Posture.WRITE))
    task = asyncio.create_task(acquired.materialize())
    try:
        async with asyncio.timeout(5):
            await launched.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not acquired.resource.ready
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_staging_is_initialized_through_the_actual_contained_launcher(provider, launcher):
    provider.posture = Posture.WRITE
    provider.launcher = launcher
    ctx = context(posture=Posture.WRITE)
    acquired = await provider.acquire(ctx)
    assert not provider.root.exists()
    await acquired.materialize()
    view = acquired.resource
    assert Path(view.path, ".git").is_dir()
    assert Path(view.path, "calc.py").read_text().startswith("def add")
    # This view cannot accidentally call the historical, host-executing API.
    assert not hasattr(view, "commit_all") and not hasattr(view, "reset_to")
    before = provider.authority.resolve_ref("refs/heads/main")
    async with view.use() as guard:
        result = await launcher.run(
            ("/usr/bin/git", "rev-parse", "HEAD"), workspace=Path(view.path),
            posture=Posture.WRITE, guard_fds=(guard,), timeout_s=5,
        )
    assert result.returncode == 0, result.stderr
    assert result.stdout.decode().strip() == before
    await provider.close(acquired, "discard")
    assert not view.paths.payload.exists() and provider.closure.is_closed(view.paths)
    assert provider.authority.resolve_ref("refs/heads/main") == before


@pytest.fixture
def large_repository(provider):
    # Incompressible enough that both the tar and Git pack exceed TaskSpec's
    # 1 MiB, while fitting the separately declared artifact bound.
    content = random.Random(8).randbytes(2 * 1024 * 1024).hex()
    push_to_main(Path(provider.authority.repository_id), {"large.txt": content}, "large fixture")
    return content


async def test_export_has_an_artifact_bound_not_the_task_input_bound(provider, large_repository):
    base = provider.authority.resolve_ref("refs/heads/main")
    for args, stdin in (
        (("archive", "--format=tar", base), b""),
        (("pack-objects", "--stdout", "--revs"), f"{base}\n".encode()),
    ):
        try:
            content = await provider._export(*args, stdin=stdin)
        except ContractViolation as exc:
            if "materialization bound" not in str(exc):
                raise
            pytest.fail("a valid artifact was refused at the task-input boundary")
        assert provider.launcher.limits.input_bytes < len(content)
        assert len(content) <= provider.launcher.limits.artifact_bytes
    provider.launcher.limits = ProcessLimits(artifact_bytes=8192)
    with pytest.raises(ContractViolation, match="materialization bound"):
        async with asyncio.timeout(5):
            await provider._export("archive", "--format=tar", base)


@pytest.mark.parametrize("posture", [Posture.READ, Posture.WRITE])
async def test_large_materialization_keeps_artifact_and_task_limits_separate(
    provider, launcher, large_repository, posture,
):
    provider.launcher = launcher
    provider.posture = posture
    acquired = await provider.acquire(context(posture=posture))
    try:
        await acquired.materialize()
        assert Path(acquired.resource.path, "large.txt").read_text() == large_repository
        async with acquired.resource.use() as guard:
            with pytest.raises(ContractViolation, match="input/deadline"):
                await launcher.run(
                    ("/usr/bin/python3", "-c", "print('should not start')"),
                    workspace=Path(acquired.resource.path), posture=posture,
                    guard_fds=(guard,), stdin=b"x" * (launcher.limits.input_bytes + 1), timeout_s=5,
                )
    finally:
        await provider.close(acquired, "discard")


@LINUX
async def test_read_extraction_yields_and_retains_its_guard_until_writes_finish(
    provider, monkeypatch,
):
    acquired = await provider.acquire(context())
    entered, release, finished = (threading.Event() for _ in range(3))
    extract = tarfile.TarFile.extractall

    def blocked_extract(archive, *args, **kwargs):
        entered.set()
        try:
            release.wait(5)
            extract(archive, *args, **kwargs)
        finally:
            finished.set()

    monkeypatch.setattr(tarfile.TarFile, "extractall", blocked_extract)
    producer = asyncio.create_task(acquired.materialize())
    waiting = None

    async def next_guard():
        async with acquisition_guard(acquired.resource.paths):
            return "quiescent"

    try:
        try:
            async with asyncio.timeout(2):
                while not entered.is_set():
                    await asyncio.sleep(.001)
        except TimeoutError:
            pytest.fail("the event loop could not observe extraction entry within its deadline")
        assert not finished.is_set(), "extraction monopolized the event loop"
        waiting = asyncio.create_task(next_guard())
        for _ in range(2):
            producer.cancel()
            await asyncio.sleep(.02)
            assert not producer.done() and not waiting.done(), "extraction abandoned its guard"
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await producer
        assert finished.is_set() and not acquired.resource.ready
        assert await waiting == "quiescent"
        assert not (acquired.resource.paths.payload / "snapshot.tar").exists()
        assert Path(acquired.resource.path, "calc.py").read_text().startswith("def add")
    finally:
        release.set()
        await asyncio.gather(producer, *(t for t in (waiting,) if t), return_exceptions=True)
        if entered.is_set() and not await asyncio.to_thread(finished.wait, 5):
            raise RuntimeError("extraction test worker did not finish")
        await provider.close(acquired, "discard")


@pytest.mark.parametrize("phase", [
    "acquire", pytest.param("materialize", marks=LINUX),
    pytest.param("use", marks=LINUX), pytest.param("close", marks=LINUX),
])
async def test_trusted_metadata_yields_and_remains_owned_through_cancellation(
    provider, monkeypatch, phase,
):
    acquired = None if phase == "acquire" else await provider.acquire(context())
    if phase in {"use", "close"}:
        await acquired.materialize()
    owner = provider.authority if phase == "acquire" else provider.closure
    method = {"acquire": "resolve_ref", "close": "commit"}.get(phase, "require_open")
    operation = getattr(owner, method)
    entered, release, finished = (threading.Event() for _ in range(3))

    def blocked_operation(*args, **kwargs):
        entered.set()
        try:
            release.wait(5)
            return operation(*args, **kwargs)
        finally:
            finished.set()

    monkeypatch.setattr(owner, method, blocked_operation)

    async def use():
        async with acquired.resource.use():
            pytest.fail("cancelled metadata validation yielded workspace authority")

    action = {
        "acquire": lambda: provider.acquire(context()),
        "materialize": lambda: acquired.materialize(),
        "use": use,
        "close": lambda: provider.close(acquired, "discard"),
    }[phase]
    call = asyncio.create_task(action())
    waiting = None

    async def next_guard():
        async with acquisition_guard(acquired.resource.paths):
            return "quiescent"

    try:
        try:
            async with asyncio.timeout(2):
                while not entered.is_set():
                    await asyncio.sleep(.001)
        except TimeoutError:
            pytest.fail("the event loop could not observe metadata entry within its deadline")
        assert not finished.is_set(), "metadata operation monopolized the event loop"
        if phase in {"materialize", "use"}:
            waiting = asyncio.create_task(next_guard())
        for _ in range(2):
            call.cancel()
            await asyncio.sleep(.02)
            assert not call.done(), "metadata operation outlived its owner"
            assert waiting is None or not waiting.done(), "metadata check abandoned its guard"
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await call
        assert finished.is_set()
        if waiting is not None:
            assert await waiting == "quiescent"
        if phase == "acquire":
            assert not provider.root.exists()
        elif phase == "materialize":
            assert not acquired.resource.paths.payload.exists()
        elif phase == "close":
            assert provider.closure.is_closed(acquired.resource.paths)
    finally:
        release.set()
        await asyncio.gather(call, *(t for t in (waiting,) if t), return_exceptions=True)
        if entered.is_set() and not await asyncio.to_thread(finished.wait, 5):
            raise RuntimeError("metadata test worker did not finish")
        if acquired is not None:
            await provider.close(acquired, "discard")


@LINUX
async def test_deletion_yields_but_keeps_its_guard_through_repeated_cancellation(
    provider, monkeypatch,
):
    from constructicon.substrate.git import acquisition

    acquired = await provider.acquire(context())
    await acquired.materialize()
    started, finish = threading.Event(), threading.Event()
    remove = acquisition.shutil.rmtree

    def blocked_remove(path, **kwargs):
        started.set()
        finish.wait(5)  # A watchdog, not the event-loop synchronization mechanism.
        remove(path, **kwargs)

    blocked_remove.avoids_symlink_attacks = remove.avoids_symlink_attacks
    monkeypatch.setattr(acquisition.shutil, "rmtree", blocked_remove)
    closing = asyncio.create_task(provider.close(acquired, "discard"))
    waiting = None

    async def next_guard():
        async with acquisition_guard(acquired.resource.paths):
            return "quiescent"

    try:
        try:
            async with asyncio.timeout(2):
                while not started.is_set():
                    await asyncio.sleep(.001)
        except TimeoutError:
            # The worker's watchdog has returned, but the loop was unable to
            # observe entry while deletion owned it. This is the latency law,
            # not a harness timeout or an incidental process failure.
            pytest.fail("the event loop could not observe deletion entry within its deadline")
        assert not closing.done(), "deletion monopolized the event loop until completion"
        waiting = asyncio.create_task(next_guard())
        for _ in range(2):
            closing.cancel()
            await asyncio.sleep(.02)
            assert not closing.done() and not waiting.done(), "deletion abandoned its guard"
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await closing
        assert await waiting == "quiescent"
        assert not acquired.resource.paths.payload.exists()
        assert provider.closure.is_closed(acquired.resource.paths)
    finally:
        finish.set()
        await asyncio.gather(closing, *(t for t in (waiting,) if t), return_exceptions=True)
