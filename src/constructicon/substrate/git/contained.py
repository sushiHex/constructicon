"""Deferred Git workspace views owned by the existing invocation lease.

READ exports an exact tree. WRITE initializes a separate repository through
the concrete Linux launcher; it deliberately exposes no legacy commit_all.
Safe async capture is PR C, not an uncontained escape on this view.
"""

from __future__ import annotations

import asyncio
import sys
import weakref
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from constructicon.core.address import GitSha
from constructicon.core.envelope import GitRef
from constructicon.core.errors import ContractViolation
from constructicon.core.grants import Posture
from constructicon.core.identity import canonical_json, parse_json_value
from constructicon.core.workspace import (
    AcquiredCapability,
    Disposition,
    LeaseClosure,
    LeaseContext,
    LeaseReconciliation,
    StaleAcquisition,
    WorkspaceView,
    acquisition_id_for,
    lease_id_for,
)
from constructicon.substrate._lifetime import finish_owned
from constructicon.substrate.executors.linux import LinuxLauncher, require_fixed_artifact
from constructicon.substrate.git.acquisition import (
    AcquisitionClosure,
    AcquisitionPaths,
    acquisition_guard,
    dispose_acquisition,
)
from constructicon.substrate.git.authority import GitAuthority
from constructicon.substrate.git.process import GitProcess
from constructicon.substrate.git.review_custody import SourceReviewCustody

_POPULATION_FAILURE = "contained staging initialization failed"
_SETUP_PHASES = ("init", "index-pack", "update-ref", "checkout")
_SETUP_FAILURES = {
    f"{phase}:{reason}\n".encode(): (phase, reason)
    for phase in _SETUP_PHASES
    for reason in ("spawn-failed", "git-failed")
}
_SETUP_COMPLETED = b"checkout:completed\n"

# Stdout belongs solely to the trusted bootstrap. Git diagnostics cannot
# masquerade as phase markers, even when they describe repository data.
_SETUP = """
import subprocess
import sys

git = '/usr/bin/git'
object_format, base = sys.argv[1:]
for args in (
    ('init', '--template=', '--initial-branch=work', '--object-format=' + object_format),
    ('index-pack', '--stdin'),
    ('update-ref', 'refs/heads/work', base),
    ('checkout', '--force'),
):
    data = sys.stdin.buffer.read() if args[0] == 'index-pack' else None
    try:
        subprocess.run([git, *args], check=True, stdout=subprocess.DEVNULL, input=data)
    except OSError:
        sys.stdout.buffer.write(args[0].encode('ascii') + b':spawn-failed\\n')
        sys.exit(1)
    except subprocess.CalledProcessError:
        sys.stdout.buffer.write(args[0].encode('ascii') + b':git-failed\\n')
        sys.exit(1)
sys.stdout.buffer.write(b'checkout:completed\\n')
"""

def _population_failure(phase: str, reason: str) -> ContractViolation:
    return ContractViolation(f"{_POPULATION_FAILURE} [phase={phase}; reason={reason}]")


class _WorkspaceReference(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    schema_version: Literal[1] = 1
    acquisition: str
    provider: str
    base: str


class _SourceReviewWorkspaceReference(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    schema_version: Literal[2] = 2
    acquisition: str
    provider: str
    base: str
    window: str


@dataclass
class _WorkspacePhase:
    entered: bool = False
    ready: bool = False
    closed: bool = False
    head: GitSha | None = None


@dataclass(frozen=True, eq=False)
class ContainedWorkspace:
    """A provider-minted WorkspaceView with immutable acquisition coordinates."""

    provider: ContainedWorkspaceProvider
    context: LeaseContext
    paths: AcquisitionPaths
    base: GitSha
    _phase: _WorkspacePhase = field(default_factory=_WorkspacePhase)

    @property
    def entered(self) -> bool:
        return self._phase.entered

    @property
    def ready(self) -> bool:
        return self._phase.ready

    @property
    def closed(self) -> bool:
        return self._phase.closed

    @property
    def path(self) -> str:
        return str(self.paths.payload / "workspace")

    def git_ref(self) -> GitRef:
        return GitRef(repository=self.provider.authority.repository_id, commit=self.base)

    async def materialize(self) -> None:
        if self.closed:
            raise ContractViolation("locally closed workspace cannot materialize")
        if self.entered:
            raise ContractViolation("workspace materialization already entered")
        self.provider.verify_source_review_window()
        self._phase.entered = True  # Before the first await or persistent operation.
        async with acquisition_guard(self.paths) as guard:
            await finish_owned(asyncio.create_task(asyncio.to_thread(
                self.provider.closure.require_open, self.paths,
            )))
            if self.provider.posture is Posture.WRITE:
                Path(self.path).mkdir(parents=True, exist_ok=False)
            await self.provider.populate(self, guard)
            self.provider.verify_source_review_window()
            self._phase.ready = True

    @asynccontextmanager
    async def use(self) -> AsyncIterator[int]:
        self.provider.owned_view(self, self.context)
        async with acquisition_guard(self.paths) as guard:
            self.provider.owned_view(self, self.context)
            await finish_owned(asyncio.create_task(asyncio.to_thread(
                self.provider.closure.require_open, self.paths,
            )))
            if Path(self.path).is_symlink() or not Path(self.path).is_dir():
                raise ContractViolation("workspace mount is no longer its owned directory")
            yield guard


class ContainedWorkspaceProvider:
    def __init__(
        self, authority: GitAuthority, *, root: Path, target_ref: str,
        provider_id: str, posture: Posture, launcher: LinuxLauncher,
        source_review_custody: SourceReviewCustody | None = None,
    ) -> None:
        self.authority = authority
        self.root = root
        self.target_ref = target_ref
        self.provider_id = provider_id
        self.posture = posture
        self.launcher = launcher
        self.closure = AcquisitionClosure(authority)
        if source_review_custody is not None and posture is not Posture.READ:
            raise ContractViolation("source review custody requires a READ workspace")
        self._source_review_custody = source_review_custody
        self.verify_source_review_window()
        self._views: weakref.WeakSet[ContainedWorkspace] = weakref.WeakSet()

    @property
    def source_review_custody(self) -> SourceReviewCustody | None:
        return self._source_review_custody

    def verify_source_review_window(self, *, executor_root: Path | None = None) -> str | None:
        custody = self.source_review_custody
        if custody is None:
            return None
        if (self.closure.authority is not self.authority
                or self.authority.repository_id != str(self.authority._repo)):
            raise ContractViolation("source review workspace authority changed")
        return custody.verify(authority=self.authority._repo, workspace_root=self.root,
                              executor_root=executor_root)

    @property
    def git(self) -> str:
        executable = self.authority.git_executable
        if sys.platform == "linux":
            require_fixed_artifact(Path(executable))
        return executable

    async def acquire(self, context: LeaseContext) -> AcquiredCapability:
        self.verify_source_review_window()
        if context.binding.effective_grants.posture is not self.posture:
            raise ContractViolation("workspace posture differs from its sealed acquisition")
        lease_id = lease_id_for(context.run_lease.run_id, context.path, context.binding.binding)
        acquisition = acquisition_id_for(lease_id, context.run_lease.epoch)
        paths = AcquisitionPaths(self.root, acquisition)
        base = await finish_owned(asyncio.create_task(asyncio.to_thread(
            self.authority.resolve_ref, self.target_ref,
        )))
        workspace = self._workspace(context, paths, base)
        self._views.add(workspace)
        window = self.verify_source_review_window()
        reference: _WorkspaceReference | _SourceReviewWorkspaceReference
        if window is None:
            reference = _WorkspaceReference(
                acquisition=acquisition, provider=self.provider_id, base=base,
            )
        else:
            reference = _SourceReviewWorkspaceReference(
                acquisition=acquisition, provider=self.provider_id, base=base, window=window,
            )
        return AcquiredCapability(
            resource=workspace, lease_id=lease_id, acquisition_id=acquisition,
            resource_ref=canonical_json(reference.model_dump(mode="json")),
            materialize=workspace.materialize,
        )

    def _workspace(
        self, context: LeaseContext, paths: AcquisitionPaths, base: GitSha,
    ) -> ContainedWorkspace:
        return ContainedWorkspace(self, context, paths, base)

    def owned_view(self, view: WorkspaceView | None, context: LeaseContext) -> ContainedWorkspace:
        self.verify_source_review_window()
        if (
            not isinstance(view, ContainedWorkspace)
            or view.provider is not self or view not in self._views
        ):
            raise ContractViolation("workspace must be minted by the assembled provider")
        actual = view.context
        logical = lease_id_for(actual.run_lease.run_id, actual.path, actual.binding.binding)
        expected = AcquisitionPaths(self.root, acquisition_id_for(logical, actual.run_lease.epoch))
        if (
            actual.run_lease.run_id != context.run_lease.run_id
            or actual.run_lease.epoch != context.run_lease.epoch
            or actual.path != context.path
            or actual.manifest_hash != context.manifest_hash
            or context.binding.effective_grants.posture is not self.posture
            or view.paths != expected
            or view.closed or not view.ready
        ):
            raise ContractViolation("workspace does not own this open invocation and epoch")
        return view

    async def close(
        self, acquisition: AcquiredCapability, disposition: Disposition,
    ) -> LeaseClosure:
        self.verify_source_review_window()
        workspace = acquisition.resource
        if (
            not isinstance(workspace, ContainedWorkspace)
            or workspace.provider is not self or workspace not in self._views
        ):
            raise ContractViolation("workspace close requires its provider's acquisition")
        workspace._phase.closed = True
        if workspace.entered:
            await self._dispose(workspace.paths, workspace.context.run_lease.run_id, disposition)
        self.verify_source_review_window()
        return LeaseClosure(disposition="released" if disposition == "release" else "discarded")

    async def _dispose(
        self, paths: AcquisitionPaths, run_id: str, disposition: Disposition,
    ) -> None:
        await dispose_acquisition(self.closure, paths)

    async def reconcile(
        self, context: LeaseContext, stale: tuple[StaleAcquisition, ...],
    ) -> LeaseReconciliation:
        window = self.verify_source_review_window()
        model = _WorkspaceReference if window is None else _SourceReviewWorkspaceReference
        pending = []
        for item in stale:
            row = item.lease
            logical = lease_id_for(context.run_lease.run_id, context.path, context.binding.binding)
            if (
                row.lease_id != logical or row.run_id != context.run_lease.run_id
                or row.path != context.path or row.binding_id != context.binding.binding
                or row.acquisition_epoch >= context.run_lease.epoch or row.resource_ref is None
            ):
                raise ContractViolation("workspace recovery row is not this stale invocation")
            reference = model.model_validate(parse_json_value(row.resource_ref))
            acquisition = acquisition_id_for(logical, row.acquisition_epoch)
            if (
                reference.acquisition != acquisition or reference.provider != self.provider_id
                or (isinstance(reference, _SourceReviewWorkspaceReference)
                    and reference.window != window)
                or canonical_json(reference.model_dump(mode="json")) != row.resource_ref
            ):
                raise ContractViolation("workspace recovery reference contradicts its durable row")
            pending.append((acquisition, item))
        reaped = []
        for acquisition, item in pending:
            self.verify_source_review_window()
            # No current base lookup: a never-started lease is fully recoverable.
            await self._dispose(
                AcquisitionPaths(self.root, acquisition), context.run_lease.run_id,
                item.disposition,
            )
            self.verify_source_review_window()
            assert item.lease.resource_ref is not None
            reaped.append(item.lease.resource_ref)
        return LeaseReconciliation(reaped=tuple(reaped))

    async def _export(self, *args: str, stdin: bytes = b"") -> bytes:
        """Bounded read of the trusted authority; it writes no acquisition path."""

        return await GitProcess(self.git, self.launcher.limits).run(
            *args, cwd=self.authority.repository_id, stdin=stdin,
        )

    async def populate(self, workspace: ContainedWorkspace, guard: int) -> None:
        if self.posture is Posture.READ:
            git = GitProcess(self.git, self.launcher.limits)
            inventory = await git.run(
                "ls-tree", "-r", "-z", "--full-tree", workspace.base,
                cwd=self.authority.repository_id, guard=guard,
            )
            workspace.paths.payload.mkdir(parents=True, exist_ok=True)
            archive = workspace.paths.payload / "snapshot.tar"
            # Trusted authority-side Git owns this guarded output, outside the
            # eventual READ mount. Only stdout uses artifact_bytes; the disk tar
            # retains GitProcess's existing Linux RLIMIT_FSIZE (128 MiB).
            archive.touch(mode=0o600, exist_ok=False)
            try:
                await git.run(
                    "archive", "--format=tar", f"--output={archive}", workspace.base,
                    cwd=self.authority.repository_id, guard=guard,
                )
                await finish_owned(asyncio.create_task(asyncio.to_thread(
                    self.authority.extract_exact, inventory, archive, Path(workspace.path),
                )))
            finally:
                # The child/extractor has joined before its claimed tar is removed.
                archive.unlink(missing_ok=True)
            return
        try:
            content = await self._export(
                "pack-objects", "--stdout", "--revs", stdin=f"{workspace.base}\n".encode(),
            )
        except TimeoutError:
            raise _population_failure("pack-objects", "timeout") from None
        except (ContractViolation, OSError):
            raise _population_failure("pack-objects", "failed") from None

        try:
            result = await self.launcher.run(
                ("/usr/bin/python3", "-I", "-c", _SETUP,
                 self.authority.environment.object_format, str(workspace.base)),
                workspace=Path(workspace.path), posture=Posture.WRITE, guard_fds=(guard,),
                stdin=content, timeout_s=30, input_kind="artifact",
            )
        except TimeoutError:
            raise _population_failure("setup", "timeout") from None
        except OSError:
            raise _population_failure("setup", "aborted") from None
        if result.timed_out:
            raise _population_failure("setup", "timeout")
        if result.bound_exceeded:
            raise _population_failure("setup", "output-bound")
        if (
            result.returncode == result.payload_returncode == 0
            and result.stdout == _SETUP_COMPLETED
        ):
            return
        failure = None
        if result.returncode == result.payload_returncode == 1:
            failure = _SETUP_FAILURES.get(result.stdout)
        raise _population_failure(*(failure or ("setup", "aborted")))
