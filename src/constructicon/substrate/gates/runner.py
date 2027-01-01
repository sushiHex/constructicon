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

import bisect
import contextlib
import dataclasses
import functools
import io
import itertools
import json
import locale
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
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
from constructicon.substrate.gates import environment, left_out, renewed
from constructicon.substrate.git.authority import (
    AlreadyIntegrated,
    GitAuthority,
    MergeConflict,
    ReadSnapshot,
)
from constructicon.substrate.git.checkout import Checkout, _git, check_out

DETAIL_CAP = 8_000  # bytes of inline check output before truncation
SIDES = 6  # So many of the commits that a branch merged run alone to show what they bring.
SEARCH_S = 3600.0  # For all the runs that find which packages the commit before needs.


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


# A new environment with this besides what the merge declares, or None for the caller's own.
Which = renewed.Which | None


@dataclass(frozen=True)
class _Said:
    """What the checks said about one commit."""

    checks: tuple[CheckResult, ...]
    new: bool  # Whether they had a new environment, or could not get one.
    more: tuple[renewed.Place, ...] = ()  # What it lacks, and the caller can have installed.
    has: Mapping[str, str] | None = None  # What it has. None when it could not be made.
    # What they used of the caller's packages: what the project's files name, and all of it.
    used: tuple[Mapping[str, str], Mapping[str, str]] = ({}, {})
    ran: left_out.Ran = frozenset()
    unfit: frozenset[str] = frozenset()  # What was lent to it against what it declares.

    @property
    def ok(self) -> bool:
        return all(check.ok for check in self.checks)

    @property
    def stopped(self) -> bool:
        return any(check.status == "timeout" for check in self.checks)

    @property
    def uninstallable(self) -> bool:
        return any(check.name == "install" and not check.ok for check in self.checks)

    @property
    def reason(self) -> str:
        return reason(next(check.detail for check in self.checks if not check.ok))[:200]


# What tox says of an environment, such as ".pkg: _exit> python ..." and "py: commands[0]> pytest".
_TOX = (r"\S+: ((exit -?\d+|FAIL code -?\d+|OK|SKIP) \([\d.]+[^ ]* seconds\)|\w*(_\w+|\[\d+\])> |"
        r"(FAIL|OK|SKIP) \S+ in [\d.]+ |skipped because could not find )")


def reason(detail: str) -> str:
    """The last line of the form "what: why" of a check that failed, or else its last line."""
    lines = [line.strip() for line in detail.splitlines() if line.strip()] or [""]
    # Not a time of day, not a headline of pytest, and not what tox says of an environment.
    return [*lines[-1:], *(line for line in lines if re.search(
        rf"^(?![!=]|{_TOX}).*[^\d\s]:\s*\S", line))][-1]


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
        self.runs = 0  # How often the checks ran.
        self._spent = defaultdict[str, float](float)  # Seconds, by what they went to.
        self._which: Which = renewed.Which()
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
                if self._checkout and not shutil.which(spec.argv[0]):
                    versions[spec.name] = "only a new environment can have it"
                    continue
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
                "env": {"PYTHONDONTWRITEBYTECODE": "" if self._checkout else "1",
                        "isolated_tmp": True,
                        "caches_in_tmp": True,
                        "merge_environment": environment.RULE},
                "changes_must_run": self._checkout,  # Only there it is known.
                **({"checkout": True} if self._checkout else {}),
                **({"by_uv": 1} if any(map(self._by_uv, self._checks)) else {}),
                **({"renewed": 3} if self._checkout else {}),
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
        environments: dict[Path, environment.GateEnvironment], older: tuple[GitSha, ...],
        which: Which, more: list[tuple[renewed.Place, ...]],
    ) -> CheckResult:
        started = time.monotonic()
        merge = Path(snapshot.path).absolute()
        try:
            with self._clock("environment"):
                argv, env = start(self._authority, spec.argv, merge, environments, older, which,
                                  more, checkout=self._checkout)
        except renewed.NoInstall as exc:
            return CheckResult(name="install", status="failed", detail=_bounded(
                f"uv cannot install what the merge declares:\n{exc}"),
                elapsed_s=time.monotonic() - started)
        except environment.OtherPackages as exc:
            return CheckResult(name="packages", status="failed", detail=_bounded(str(exc)),
                               elapsed_s=time.monotonic() - started)
        except UNPROVEN as exc:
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
        if self._checkout:
            roots = self._authority._run("rev-list", "--max-parents=0", snapshot.commit).stdout
            renewed.watch(merge, merge.parent / "start", roots.split(), env)
        env.update(
            PWD=os.path.abspath(snapshot.path),  # The caller's names the caller's folder.
            # In a clone Python writes its cache, and a test can find that.
            **({} if self._checkout else {"PYTHONDONTWRITEBYTECODE": "1"}),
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
            with self._clock("command"):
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
        elapsed, said = time.monotonic() - started, _text(output)
        return CheckResult(
            name=spec.name,
            status="passed" if process.returncode == 0 else "failed",
            detail=_bounded(said),
            elapsed_s=elapsed,
        )

    def _changed_files(self, subject: MergeSubject, ran: left_out.Ran) -> CheckResult:
        """Name the changed Python files that were not seen running. It is a note: another
        Python, such as one that tox made, says nothing here."""
        changed = self._python_files(subject.expected_base, subject.merge_commit)
        idle = sorted(name for name in changed if (left_out.fold(name), "ran") not in ran)
        said = ("every new or changed Python file ran." if not idle else
                "these changed Python files were not seen running:" if len(idle) < len(changed) else
                "none of the changed Python files was seen running. The command may have tested "
                "another folder, or made an environment of its own, as tox does:")
        return CheckResult(
            name="changed-files",
            status="passed",
            detail=_bounded("\n".join((said, *idle)) if changed else ""),
            elapsed_s=0.0,
        )

    def _python_files(self, old: str, new: str) -> list[str]:
        return [name for name in self._authority.changed_files(GitSha(old), GitSha(new))
                if name.endswith(".py") and "\n" not in name]

    def _texts(self, commit: str, files: list[str]) -> dict[str, str]:
        """These files of a commit, as far as it has them."""
        said, found = io.BytesIO(_git(
            self._authority, Path(self._authority.repository_id), "cat-file", "--batch",
            given="".join(f"{commit}:{file}\n" for file in files).encode())), dict[str, str]()
        for file in files:
            if not (about := said.readline()).endswith(b" missing\n"):
                found[file] = _text(said.read(int(about.split()[-1])))
                said.read(1)
        return found

    def _left_out(self, said: _Said, subject: MergeSubject,
                  alone: Callable[[GitSha, GitSha], _Said]) -> tuple[CheckResult, ...]:
        """Refuse a merge that passes, but leaves out a test that passed on one side alone."""
        if not self._checkout or not said.ok or not said.ran:
            return ()
        git, merge, lost, unclear = self._authority, subject.merge_commit, set[str](), set[str]()
        main, mine = subject.expected_base, subject.candidate
        who = {main: f"{self.target_ref.removeprefix('refs/heads/')} alone",
               mine: "the branch alone"}
        # A merge in the branch can have left out something too, so to merge main repairs nothing.
        merges = [[merge, main, mine], *([*map(GitSha, line.split())] for line in git._run(
            "rev-list", "--merges", "--parents", f"{main}..{mine}").stdout.splitlines())]
        asked = 0
        for commit, side, others in ((commit, side, {*sides} - {side})
                                     for commit, *sides in merges for side in sides):
            old = git._run("merge-base", side, *others, check=False).stdout.split()[:1]
            if not old or git.tree_of(side) == subject.tested_tree:
                continue
            files, new = (self._python_files(*pair) for pair in ((old[0], side), (side, merge)))
            moved = {*new} - self._texts(side, new).keys()
            its, before, now = (self._texts(side, files), self._texts(old[0], files),
                                self._texts(merge, [*files, *moved]))
            lost |= {f"{test}: another test in the merge has the same name, and only that one runs"
                     for test in left_out.hidden(its, before, now, said.ran)}
            doubts = left_out.doubtful(its, before, now, moved, said.ran, functools.partial(
                self._named, side), as_it_was=commit != merge)
            missing = set[str]()
            if doubts and (asked := asked + 1) <= SIDES:
                ran = alone(side, GitSha(old[0]))
                missing = left_out.missing(doubts, ran.ran, ran.ok, said.ran)
                if missing and commit != merge:  # What ran after that, the branch turned off later.
                    then = alone(commit, GitSha(old[0]))
                    missing &= left_out.missing(doubts, ran.ran, ran.ok, then.ran)
                lost |= {f"{test}: ran on {who.get(side, f'commit {side:.12} alone')}, but not in "
                         "the merge" for test in missing}
            if doubts and not missing and (asked > SIDES or not ran.ok):
                unclear |= {"::".join(filter(None, place)) for place in doubts
                            if not place[1] or left_out.is_test(place[1])}
        if lost:
            return (CheckResult(name="left-out", status="failed", elapsed_s=0.0, detail=_bounded(
                "The merge passes, but it leaves out tests, because one side changed which tests "
                "the command runs:\n" + "\n".join(sorted(lost)))),)
        return (CheckResult(name="changed-files", status="passed", elapsed_s=0.0, detail=_bounded(
            "these did not run in the merge, and no side passes alone to show if they should:\n"
            + "\n".join(sorted(unclear)))),) * bool(unclear)

    def _named(self, commit: GitSha, words: set[str]) -> set[str]:
        """Those of these words that the code of the commit names."""
        files = self._authority._run(
            "grep", "-lwFz", *(part for word in sorted(words) for part in ("-e", word)), commit,
            "--", "*.py", check=False).stdout.split("\0")[:-1]
        return words & set[str]().union(*map(left_out.names, self._texts(commit, [
            name.partition(":")[2] for name in files]).values()))

    @contextlib.contextmanager
    def _clock(self, part: str) -> Iterator[None]:
        began = time.monotonic()
        try:
            yield
        finally:
            self._spent[part] += time.monotonic() - began

    def _verify(self, context: LeaseContext, candidate: GitSha,
                tags: str = "") -> MergeEvaluation:
        began, ran, self._spent = time.monotonic(), self.runs, defaultdict(float)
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
        if self._checkout:  # The rest is work with files: the merge, its checkout and a look at it.
            took = time.monotonic() - began
            parts = {**self._spent, "files": took - sum(self._spent.values())}
            checks += (CheckResult(name="time", status="passed", elapsed_s=took, detail=json.dumps(
                {part: round(seconds, 3) for part, seconds in parts.items()}
                | {"runs": self.runs - ran})),)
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

    def _check(self, commit: GitSha, subject: MergeSubject | None, tags: str,
               again: bool = False) -> tuple[CheckResult, ...]:
        """What the checks say about one commit, first in a new environment. That is a guess at
        how the project is installed. When the commit fails there, and the one before it does too,
        that one can need something that no file declares. Then the commit gets this, and nothing
        else of the caller's. When it passes, but the caller can have installed more, it has to
        pass with that too. With ``again``, only the commit is another one: the environment is made
        as the last call found it right."""
        # The developer installed what one of these declares.
        older = (subject.expected_base, subject.candidate) if subject else (commit,)
        before = subject.expected_base if subject else next(
            iter(self._authority.parents_of(commit)), commit)

        @functools.cache
        def base(which: Which) -> _Said:
            return self._once(before, None, tags, older, which)

        def this(which: Which) -> _Said:
            return self._once(commit, subject, tags, older, which)

        def alone(side: GitSha, since: GitSha) -> _Said:
            return self._once(side, None, tags, older, self._which, since)

        if not again:
            self._which = renewed.Which()
        said, notes = this(self._which), list[str]()
        if again or not said.new or said.stopped:
            return *said.checks, *(self._left_out(said, subject, alone) if subject else ())
        if not said.ok:
            said, about = self._with_yours(said, this, base, f"{before:.12}", before != commit)
            notes.append(about)
        if said.ok and said.more:
            assert self._which is not None
            more, parts = dataclasses.replace(
                self._which, more=said.more, unfit=None), _words(said.more)
            if (wide := this(both := _fair(more, base))).ok:
                notes.append(f"It passes with {parts} too.")
            elif wide.uninstallable and base(more).uninstallable:
                notes.append(f"uv cannot install {parts} for it, and not for {before:.12} either.")
            else:
                notes.append(f"It does not pass with {parts}, which you can have installed.")
                self._which, said = both, wide
        return *said.checks, *(CheckResult(
            name="environment", status="passed", elapsed_s=0.0, detail=_bounded(about))
            for about in notes), *(self._left_out(said, subject, alone) if subject else ())

    def _with_yours(
        self, said: _Said, this: Callable[[Which], _Said], base: Callable[[Which], _Said],
        before: str, changed: bool,
    ) -> tuple[_Said, str]:
        """Ask the commit before one that fails in a new environment if that is to blame. It is when
        that one needs a few of the caller's packages. Then this one gets those, and that one can
        spare none of them. Returns what the checks say then, and why."""
        until = time.monotonic() + SEARCH_S
        new = base(renewed.Which())
        if new.ok and new.new:
            return said, ("Without this change, " * changed
                          + f"{before} passes in such an environment.")
        if new.ok and not any(new.used):  # It declares nothing, so it had the caller's.
            return said, ("Without this change, " * changed
                          + f"{before} passes, and it uses no package.")
        if new.new and (new.has is None or new.stopped):
            return said, (f"{before} gets no answer in such an environment either: {new.reason}. "
                          f"To use your own packages, {_OWN}.")
        own = base(None) if new.new else new
        if not own.ok:
            return said, (f"{before} does not pass either, also not with your own packages: "
                          f"{own.reason}.{_differs(said.has, *own.used)}")
        has, (named, loaded) = new.has or {}, own.used
        maybe: list[tuple[str, str, str]] = []

        def lent(parts: Iterable[tuple[str, str, str]]) -> renewed.Which:
            return renewed.Which(yours=tuple(sorted(parts)))

        def enough(parts: Iterable[tuple[str, str, str]]) -> bool:
            return time.monotonic() < until and base(lent(parts)).ok

        # Only packages that a new environment does not have at all, and at last those of which it
        # has another version.
        for used, versions in ((named, False), (loaded, False), (loaded, True)):
            known = len(maybe)
            maybe += sorted({
                (name, has.get(name, ""), need) for name, need in used.items()
                if (name in has) == versions and has.get(name) != need} - {*maybe})
            if len(maybe) == known or not enough(maybe):
                continue
            needs: list[tuple[str, str, str]] = []
            while maybe and not (needs and enough(needs)):
                # It needs the last one of the shortest list with which it passes.
                last = bisect.bisect_left(range(1, len(maybe)), True, key=lambda size: enough(
                    [*maybe[:size], *needs]))
                needs, maybe = [maybe[last], *needs], maybe[:last]
            if not enough(needs):
                break
            self._which = which = _fair(lent(needs), base)
            words = ", ".join(need for *_, need in which.yours)
            more = this(which)
            # An advice to declare one of these would contradict what the merge declares.
            wrong = ", ".join(need for name, _, need in which.yours
                              if name in more.unfit - (which.unfit or set()))
            if more.ok and not wrong:
                return more, (f"{before} needs {words} too, and has it {YOURS}. Declare that, and "
                              "a new clone has it as well.")
            return more, (f"{before} passes in such an environment with {words}, which it does "
                          f"not declare, and has {YOURS}." + (
                              f" The merge ran without {wrong}, because that does not fit what it "
                              "declares now.") * bool(wrong))
        return said, (f"{before} does not pass in such an environment either"
                      + ("" if new.ok else f": {new.reason}") + ". It "
                      "passes with your own packages, and it is not clear which of them it needs."
                      f"{_differs(said.has, named, loaded)} Declare what it needs. Or, to use "
                      f"your own packages, {_OWN}.")

    def _once(self, commit: GitSha, subject: MergeSubject | None, tags: str,
              older: tuple[GitSha, ...], which: Which, since: GitSha | None = None) -> _Said:
        """The checks in a copy that they must leave as it is. There the target branch is at the
        commit that this one is compared with."""
        self.runs += 1
        began, spent, self._spent = time.monotonic(), self._spent, defaultdict(float)
        more: list[tuple[renewed.Place, ...]] = []  # One for each new environment.
        snapshot = check_out(
            self._authority, commit, self.target_ref.removeprefix("refs/heads/"),
            subject.expected_base if subject else since or commit, tags,
        ) if self._checkout else self._authority.read_snapshot(commit)
        checks: list[CheckResult] = []
        used: tuple[Mapping[str, str], Mapping[str, str]] = ({}, {})

        def copy() -> set[tuple[str, str]]:
            return {*self._authority.content_entries(snapshot.path)}

        try:
            before = set() if isinstance(snapshot, Checkout) else copy()
            environments: dict[Path, environment.GateEnvironment] = {}
            # A process that a check left behind can still hold a file here.
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
                for spec in self._checks:
                    checks.append(self._run_check(
                        spec, snapshot, tmp_dir, environments, older, which, more))
            by_uv = any(map(self._by_uv, self._checks))
            ran = environment.of_merge(itertools.chain(
                environment.noted(Path(snapshot.path).parent / "start/notes"),
                *(made.loaded() for made in environments.values())), Path(snapshot.path))
            if self._checkout and subject is None and since is None:
                used = next((renewed.used(python, made, Path(snapshot.path).absolute())
                             for python, made in environments.items() if not made.made_by),
                            used)
            if self._checkout:
                checks += [CheckResult(
                    name="environment", status="passed", elapsed_s=0.0,
                    detail=_bounded("\n".join((said, *made.packages))),
                ) for made in environments.values() if (said := _about(made))]
            if subject and self._checkout:
                checks.append(self._changed_files(subject, ran))
            by_uv = by_uv or any(made.made_by for made in environments.values())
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
            if spent:  # Of a run after the first one only the whole time is of interest.
                self._spent = spent
                spent["more"] += time.monotonic() - began
        return _Said(
            tuple(checks), bool(more), tuple(dict.fromkeys(itertools.chain(*more))),
            next((made.needs for made in environments.values() if made.made_by), None), used, ran,
            frozenset[str]().union(*(made.unfit for made in environments.values())))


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


NEW = "This ran in a new environment"
YOURS = "only from your own environment"
_OWN = "start the command with the path of your own Python, as in .venv/bin/python -m pytest"
UNPROVEN = (environment.Unprovable, ContractViolation, OSError, subprocess.SubprocessError)


def start(
    authority: GitAuthority, command: tuple[str, ...], merge: Path,
    environments: dict[Path, environment.GateEnvironment], older: tuple[GitSha, ...],
    which: Which, more: list[tuple[renewed.Place, ...]], *, checkout: bool = True,
) -> tuple[list[str], dict[str, str]]:
    """How to start a command so that it uses this folder's project, and not the caller's."""
    argv, env = list(command), dict(os.environ)
    # Windows would start a relative program from this process's folder.
    if os.path.dirname(argv[0]) and (own := merge / argv[0]).is_file():
        argv[0] = str(own)
    shares_history, place = authority.shares_history, merge.parent / f"env{len(environments)}"
    if checkout:
        env["PATH"] = renewed.path_of(merge, env.get("PATH", ""), shares_history)
        if environment.by_uv(command):
            return argv, environment.for_uv(
                tuple(argv), env, merge, shares_history=shares_history)
    python = environment.python_of(tuple(argv))
    if checkout and which is not None and (uv := renewed.maker(
            tuple(argv), python, merge, declares=bool(which.yours))):
        more.append(())
        made = environments[Path(" ".join(command))] = renewed.make(
            uv, tuple(argv), python, merge, place, shares_history=shares_history,
            which=which, older=[functools.partial(
                lambda commit, name: authority._run("show", f"{commit}:{name}", check=False).stdout,
                commit) for commit in older])
        more[-1] = made.more
    elif python is None:
        return argv, env
    else:
        made = environments[python] = environments.get(python) or environment.build(
            python, merge, place, shares_history=shares_history, read_only=not checkout)
    return made.start(tuple(argv), env)


def _about(made: environment.GateEnvironment) -> str:
    if not made.made_by:
        own = min(made.pythons)
        return "" if not (own.parent / "pyvenv.cfg").is_file() else (
            f"This ran with the packages of your own environment, {own}. The tests can still fail "
            "in a new clone.")
    return f"{NEW}, from: {made.made_by}" + (
        f". It is not clear if you installed {_words(made.more)}, so that is left out"
        if made.more else "") + (
        f". Only your own has: {', '.join(made.left_out)}" if made.left_out else "")


def _fair(which: renewed.Which, base: Callable[[Which], _Said]) -> renewed.Which:
    """The merge is not to blame for what does not fit the commit before it either."""
    return dataclasses.replace(which, unfit=base(which).unfit) if which.yours else which


def _differs(has: Mapping[str, str] | None, named: Mapping[str, str],
             loaded: Mapping[str, str]) -> str:
    """What a run ``loaded`` that the merge's environment does not have, or not in the same
    version. An address is not shown, because it can be private."""
    if has is None:
        return ""
    gone = ", ".join(sorted(loaded.keys() - has.keys()))
    others = {name for name in loaded.keys() & has.keys() if has[name] != loaded[name]}
    words = []
    for name in sorted(others & named.keys())[:20]:  # The note says more after them.
        (new, _, version), (own, _, yours) = (each[name].partition("==") for each in (has, loaded))
        words.append(f"{name} {version} (yours: {yours})" if new == own == name
                     and re.fullmatch(r"[\w.!+-]+", version + yours) else
                     f"{name} (not the same as yours)")
    if rest := len(others) - len(words):
        words.append(f"{'and ' * bool(words)}{rest}{' more' * bool(words)} not the same as yours")
    parts = [*filter(None, (gone and f"no {gone}", ", ".join(words)))]
    return (" Of your packages that it loaded, the new environment of the merge has "
            f"{'. It has '.join(parts)}.") if parts else ""


def _words(places: Iterable[renewed.Place]) -> str:
    return " ".join(itertools.chain(*places))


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
    """Keep valid UTF-8 and use the local encoding only for undecodable runs."""
    raw = output or b""
    text = raw.decode(errors="surrogateescape")

    if re.search(r"[\udc80-\udcff]", text):
        encoding = locale.getencoding()

        def local(match: re.Match[str]) -> str:
            raw = match[0].encode(errors="surrogateescape")
            return raw.decode(encoding, errors="replace")

        # Byte pairs across adjacent local characters can look like UTF-8.
        # Prefer an intact multibyte stream. Single-byte codecs accept almost
        # anything, so they only fill gaps around valid UTF-8.
        try:
            decoded = raw.decode(encoding)
        except UnicodeDecodeError:
            decoded = ""
        if decoded and len(decoded) < len(raw):
            text = decoded
        else:
            text = re.sub(r"[\x00-\x7f\udc80-\udcff]+", local, text)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _bounded(text: str) -> str:
    encoded = text.encode()
    if len(encoded) <= DETAIL_CAP:
        return text
    half = DETAIL_CAP // 2  # A test run says at its end what failed.
    return (encoded[:half].decode(errors="replace") + "\n[truncated]\n"
            + encoded[-half:].decode(errors="replace"))
