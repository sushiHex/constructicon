"""GateRunner — deterministic CheckResult production over a snapshot; the
runner mints the Attestation (I2). Gates in the graph are ordinary registered
components calling this capability; the kernel does not know what a gate is.

The runner is itself a ``LeasedCapability``: the walker binds it per node
with a ``LeaseContext``, so the run lease (fenced minting) and the sealed
manifest hash arrive from the walker — provenance is never caller-supplied.

Checks run inside the **exported read-only snapshot of the prepared merge
commit** — the read-only snapshot's real consumer: a gate cannot go green by
mutating what it tests (content-verified after the run, regardless of
platform permission semantics), nor by testing something else: the checks' Python
environment has the merge where the caller's has a link to a working folder
(``environment.py``). With ``checkout`` they run in a real, writable Git checkout
instead, which is only verified when they have ended (``git/checkout.py``).
Timeouts kill the whole process group; damaged, hung, or missing-executable
outcomes map to their honest statuses, never clean success (I4). Output is
bounded inline with a truncation marker (a content-addressed artifact store is
future work).
"""

from __future__ import annotations

import contextlib
import locale
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from constructicon.core.address import GitSha
from constructicon.core.effect import AttestationDraft, CheckResult, MergeSubject
from constructicon.core.errors import ContractViolation
from constructicon.core.gates import MergeEvaluation as MergeEvaluation
from constructicon.core.identity import Digest, digest
from constructicon.core.journal import Journal
from constructicon.core.workspace import (
    AcquiredCapability,
    Disposition,
    LeaseClosure,
    LeaseContext,
    LeaseReconciliation,
    StaleAcquisition,
)
from constructicon.substrate.gates import environment
from constructicon.substrate.git.authority import (
    AlreadyIntegrated,
    GitAuthority,
    MergeConflict,
    ReadSnapshot,
)
from constructicon.substrate.git.checkout import Checkout, check_out

DETAIL_CAP = 8_000  # bytes of inline check output before truncation


@dataclass(frozen=True)
class CheckSpec:
    name: str
    argv: tuple[str, ...]
    timeout_s: float = 120.0


def default_check_specs() -> tuple[CheckSpec, ...]:
    return (
        CheckSpec("ruff", (sys.executable, "-m", "ruff", "check", "--no-cache", ".")),
        CheckSpec(
            "pytest", (sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider")
        ),
    )


class GateRunner:
    """Constructed at L4 with journal + authority + check specs; implements
    ``LeasedCapability`` so the walker binds it per node."""

    def __init__(
        self,
        *,
        journal: Journal,
        authority: GitAuthority,
        target_ref: str,
        checks: tuple[CheckSpec, ...] | None = None,
        checkout: bool = False,
    ) -> None:
        self._journal = journal
        self._authority = authority
        self.target_ref = target_ref
        self._checks = checks if checks is not None else default_check_specs()
        self._checkout = checkout
        self.check_set_hash = self._compute_check_set_hash()

    def _compute_check_set_hash(self) -> Digest:
        """Binds what actually runs: names, argv, timeouts, env policy, the
        import rule, and resolved tool versions — the tested tree binds
        pyproject.toml, not which binaries ran."""
        versions: dict[str, str] = {}
        for spec in self._checks:
            if os.path.dirname(spec.argv[0]) and not os.path.isabs(spec.argv[0]):
                versions[spec.name] = "a file of the merge"  # The tested tree binds it.
                continue
            # Not in the caller's folder: a module there may be the whole test run.
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as empty:
                probe = subprocess.run(
                    _command([*spec.argv[:3 if spec.argv[1:2] == ("-m",) else 1], "--version"]),
                    capture_output=True,
                    check=False,
                    timeout=30,
                    cwd=empty,
                )
            versions[spec.name] = (
                _text(probe.stdout).strip()[:200] or _text(probe.stderr).strip()[:200])
        return digest(
            "check-set",
            2,
            {
                "checks": [
                    {"name": s.name, "argv": list(s.argv), "timeout_s": s.timeout_s}
                    for s in self._checks
                ],
                "env": {"PYTHONDONTWRITEBYTECODE": "1", "isolated_tmp": True,
                        "caches_in_tmp": True,
                        "merge_environment": environment.RULE},
                "changes_must_run": False,  # Runs from before the checkout have this digest.
                **({"checkout": True} if self._checkout else {}),
                **({"by_uv": 1} if any(map(self._by_uv, self._checks)) else {}),
                "versions": versions,
                "git": self._authority.environment.model_dump(mode="json"),
            },
        )

    # -- LeasedCapability (stateless: closures are trivial, uniform) ---------

    async def acquire(self, context: LeaseContext) -> AcquiredCapability:
        from constructicon.core.workspace import acquisition_id_for, lease_id_for

        lease_id = lease_id_for(
            context.run_lease.run_id, context.path, context.binding.binding
        )
        acquisition_id = acquisition_id_for(lease_id, context.run_lease.epoch)
        return AcquiredCapability(
            resource=BoundGateRunner(self, context),
            lease_id=lease_id,
            acquisition_id=acquisition_id,
            resource_ref="gates",
        )

    async def close(
        self, acquisition: AcquiredCapability, disposition: Disposition
    ) -> LeaseClosure:
        return LeaseClosure(
            disposition="discarded" if disposition == "discard" else "released"
        )

    async def reconcile(
        self, context: LeaseContext, stale: tuple[StaleAcquisition, ...]
    ) -> LeaseReconciliation:
        # Snapshots are transient within verify(). The next one empties what a
        # killed process left; no lease row knows whether its check still runs.
        return LeaseReconciliation()

    # -- the check run --------------------------------------------------------

    def _by_uv(self, spec: CheckSpec) -> bool:
        """Whether uv makes the environment of this check. It writes that into the project."""
        return self._checkout and environment.by_uv(spec.argv)

    def _run_check(
        self, spec: CheckSpec, snapshot: ReadSnapshot, tmp_dir: str,
        environments: dict[Path, environment.GateEnvironment],
    ) -> CheckResult:
        started = time.monotonic()
        argv, env = list(spec.argv), dict(os.environ)
        # Windows would start a relative program from this process's folder.
        if os.path.dirname(argv[0]) and (own := Path(snapshot.path, argv[0])).is_file():
            argv[0] = str(own.absolute())
        by_uv, merge = self._by_uv(spec), Path(snapshot.path).absolute()
        python = None if by_uv else environment.python_of(tuple(argv))
        if by_uv or python is not None:
            try:
                if python is None:
                    env = environment.for_uv(tuple(argv), os.environ, merge,
                                             shares_history=self._authority.shares_history)
                else:
                    if python not in environments:
                        environments[python] = environment.build(
                            python, merge, merge.parent / f"env{len(environments)}",
                            shares_history=self._authority.shares_history,
                        )
                    argv, env = environments[python].start(tuple(argv), os.environ)
            except environment.OtherPackages as exc:
                return CheckResult(name="packages", status="failed", detail=_bounded(str(exc)),
                                   elapsed_s=time.monotonic() - started)
            except (environment.Unprovable, ContractViolation, OSError,
                    subprocess.SubprocessError) as exc:
                return CheckResult(
                    name=spec.name,
                    status="infrastructure_error",
                    detail=_bounded(f"refused: these checks would not test the merge: {exc}"),
                    elapsed_s=time.monotonic() - started,
                )
        if os.path.dirname(argv[0]) and not os.path.isabs(argv[0]):
            return CheckResult(name=spec.name, status="infrastructure_error",
                               detail=f"the merge has no program {argv[0]!r}",
                               elapsed_s=time.monotonic() - started)
        env.update(
            PWD=os.path.abspath(snapshot.path),  # The caller's names the caller's folder.
            PYTHONDONTWRITEBYTECODE="1",
            TMPDIR=tmp_dir,
            # What the usual tools would write into the tree, which no check may change.
            RUFF_CACHE_DIR=os.path.join(tmp_dir, "ruff"),
            HYPOTHESIS_STORAGE_DIRECTORY=os.path.join(tmp_dir, "hypothesis"),
            MYPY_CACHE_DIR=os.path.join(tmp_dir, "mypy"),
            COVERAGE_FILE=os.path.join(tmp_dir, "coverage"),
            TOX_ENV_DIR=tmp_dir,  # Pytest puts its cache there. A strict project refuses options.
        )
        try:
            process = subprocess.Popen(
                _command(argv, env.get("PATH")),
                cwd=snapshot.path,
                env=env,
                # A check that outlives a killed gate keeps the snapshot it uses.
                pass_fds=() if os.name == "nt" else (snapshot.claim.fileno(),),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,  # the whole gate process tree is ours
            )
        except (FileNotFoundError, ContractViolation) as exc:
            return CheckResult(
                name=spec.name,
                status="infrastructure_error",
                detail=_bounded(f"the command cannot start: {exc}"),
                elapsed_s=time.monotonic() - started,
            )
        try:
            output, _ = process.communicate(timeout=spec.timeout_s)
        except subprocess.TimeoutExpired:
            with_suppress_kill(process.pid)
            partial, _ = process.communicate()
            return CheckResult(
                name=spec.name,
                status="timeout",
                detail=_bounded(f"timed out after {spec.timeout_s}s\n{_text(partial)}"),
                elapsed_s=time.monotonic() - started,
            )
        except BaseException:  # An interrupted gate does not leave its check behind.
            with_suppress_kill(process.pid)
            raise
        elapsed = time.monotonic() - started
        return CheckResult(
            name=spec.name,
            status="passed" if process.returncode == 0 else "failed",
            detail=_bounded(_text(output)),
            elapsed_s=elapsed,
        )

    def _changed_files(
        self, subject: MergeSubject, snapshot: ReadSnapshot,
        environments: dict[Path, environment.GateEnvironment],
    ) -> CheckResult:
        """Name the changed Python files that were not seen running. It is a note: another
        Python, such as one that tox made, says nothing here."""
        changed = {name for name in self._authority.changed_files(
            subject.expected_base, subject.merge_commit) if name.endswith(".py")}
        ran = {os.path.normcase(name) for made in environments.values()
               for name in made.ran(Path(snapshot.path))}
        idle = sorted(name for name in changed if os.path.normcase(name) not in {
            os.path.normcase(Path(name)) for name in ran})
        said = ("every new or changed Python file ran." if not idle else
                "these changed Python files were not seen running:" if len(idle) < len(changed) else
                "the command ran none of the changed Python files. It may have tested another "
                "folder:")
        return CheckResult(
            name="changed-files",
            status="passed",
            detail=_bounded("\n".join((said, *idle)) if changed else ""),
            elapsed_s=0.0,
        )

    def _verify(self, context: LeaseContext, candidate: GitSha,
                tags: str = "") -> MergeEvaluation:
        prepared = self._authority.prepare_merge(candidate, self.target_ref)
        if isinstance(prepared, AlreadyIntegrated):
            return MergeEvaluation(
                subject=None,
                attestation_id=None,
                checks=(
                    CheckResult(
                        name="already-integrated",
                        status="passed",
                        detail=(
                            f"candidate {candidate} is already reachable from "
                            f"{prepared.target_ref} — nothing to merge"
                        ),
                        elapsed_s=0.0,
                    ),
                ),
            )
        if isinstance(prepared, MergeConflict):
            return MergeEvaluation(
                subject=None,
                attestation_id=None,
                checks=(
                    CheckResult(
                        name="merge-conflict",
                        status="conflict",
                        detail=_bounded(prepared.detail),
                        elapsed_s=0.0,
                    ),
                ),
            )
        subject = prepared.subject
        checks = self._check(subject.merge_commit, subject, tags)
        draft = AttestationDraft(
            action="merge",
            subject=subject,
            checks=checks,
            check_set_hash=self.check_set_hash,
            manifest_hash=context.manifest_hash,  # the invoking sealed world
            workspace_id=None,
        )
        attestation = self._journal.mint_attestation(context.run_lease, draft)
        return MergeEvaluation(
            subject=subject,
            attestation_id=attestation.attestation_id,
            checks=checks,
        )

    def _check(self, commit: GitSha, subject: MergeSubject | None,
               tags: str) -> tuple[CheckResult, ...]:
        """What the checks say about one commit, in a copy that they must leave as it is."""
        snapshot = check_out(
            self._authority, commit, self.target_ref.removeprefix("refs/heads/"),
            subject.expected_base if subject else commit, tags,
        ) if self._checkout else self._authority.read_snapshot(commit)
        checks: list[CheckResult] = []

        def copy() -> set[tuple[str, str]]:
            return {*self._authority.content_entries(snapshot.path)}

        try:
            before = set() if isinstance(snapshot, Checkout) else copy()
            environments: dict[Path, environment.GateEnvironment] = {}
            # A process that a check left behind can still hold a file here.
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
                for spec in self._checks:
                    checks.append(self._run_check(spec, snapshot, tmp_dir, environments))
            by_uv = any(map(self._by_uv, self._checks))
            if subject and self._checkout and not by_uv:  # Nothing notes what ran with uv.
                checks.append(self._changed_files(subject, snapshot, environments))
            if changed := (snapshot.changed(by_uv) if isinstance(snapshot, Checkout) else
                           {Path(name).as_posix() for name, _ in before ^ copy()}):
                named = ", ".join(map(repr, sorted(changed)[:5])) + ", ..." * (len(changed) > 5)
                checks.append(
                    CheckResult(
                        name="snapshot-integrity",
                        status="failed",
                        detail=_bounded(f"the gate run mutated the tree it tested: {named}"),
                        elapsed_s=0.0,
                    )
                )
        finally:
            self._authority.discard_snapshot(snapshot)
        return tuple(checks)


class BoundGateRunner:
    """What a node actually holds: verify against one run's sealed world."""

    def __init__(self, runner: GateRunner, context: LeaseContext) -> None:
        self._runner = runner
        self._context = context

    @property
    def target_ref(self) -> str:
        return self._runner.target_ref

    def verify(self, candidate: GitSha, tags: str = "") -> MergeEvaluation:
        """Test the merge. Only a checkout can have ``tags`` (``git/checkout.py``)."""
        return self._runner._verify(self._context, candidate, tags)

    def check_target(self, tags: str = "") -> tuple[CheckResult, ...]:
        """Run the checks on the target as it is. This merges nothing and attests nothing."""
        target = self._runner._authority.resolve_ref(self.target_ref)
        return self._runner._check(target, None, tags)


def _command(argv: list[str], path: str | None = None) -> list[str] | str:
    """A command as the operating system starts it. Every program of a check starts so.

    Windows starts a batch file, such as npm.cmd, with cmd.exe. That finds operators in an
    argument without quotes: a check of ``add|sort`` would end with the exit code of ``sort``.
    A plain argument stays plain, because a batch file sees the quotes and may compare it.
    """
    # Windows itself finds a bare name only when it is an .exe.
    first = (shutil.which(argv[0], path=path) if os.name == "nt" else None) or argv[0]
    if os.name != "nt" or Path(first).suffix.lower() not in (".cmd", ".bat"):
        return argv
    for part in (first, *argv[1:]):
        if not {*'"%\r\n'}.isdisjoint(part):
            raise ContractViolation(
                f"{Path(first).name} is a batch file, and Windows cannot give it {part!r} "
                "unchanged. Leave out the quotation marks, % and line breaks, or name the "
                "program that the batch file starts")
    return " ".join(  # A backslash before the last quotation mark would hide it.
        '"' + re.sub(r"(\\+)$", r"\1\1", part) + '"' if not part or re.search(r"[\s&|<>^()]", part)
        else part for part in (first, *argv[1:]))


def with_suppress_kill(pid: int) -> None:
    """Stop the group that this process began, also when only its helpers are left. On Windows
    nothing finds those once the process itself has ended."""
    if os.name == "nt":
        with contextlib.suppress(OSError):
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                check=False,
            )
        return
    killpg = cast(Callable[[int, int], None], os.__dict__["killpg"])
    sigkill = cast(int, signal.__dict__["SIGKILL"])
    with contextlib.suppress(ProcessLookupError, PermissionError):
        killpg(pid, sigkill)


def _text(output: bytes | None) -> str:
    """What a program wrote. It does not name its encoding: UTF-8, or else the computer's."""
    output = output or b""  # On Windows, a pipe that breaks gives None.
    try:
        text = output.decode()
    except UnicodeDecodeError:
        text = output.decode(locale.getencoding(), errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _bounded(text: str) -> str:
    encoded = text.encode()
    if len(encoded) <= DETAIL_CAP:
        return text
    half = DETAIL_CAP // 2  # A test run says at its end what failed.
    return (encoded[:half].decode(errors="replace") + "\n[truncated]\n"
            + encoded[-half:].decode(errors="replace"))
