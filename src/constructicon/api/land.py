"""``constructicon-land``: land a branch only if the exact merge passes your tests.

Two branches can each pass alone, merge without a conflict, and break together.
This command prepares the merge in a private bare repository, runs one check
command on exactly that merge commit, and records it only when the check passes.
It does not move the developer's branch or edit their folder. They get the tested
commit under ``refs/constructicon/`` and the fast-forward to type.

A landing is an ordinary journaled run, and a repository has one lane of them. The
same command line finds its unfinished run by name and finishes it, so a command
that was killed lands once. The name has the commit to land on, so an old run never
answers for a newer state. Exit code 0 always means that this check passed on the
named commit, also when the branch had landed before.

A landed commit stays the base of the next check until the developer's branch
contains it. When that branch gets other commits first, they are checked together
with it like any candidate, and only a failure asks for a person.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import functools
import hashlib
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict

from constructicon.api.system import DEFAULT_ROOT_GRANTS, Constructicon, git_world
from constructicon.core.address import GitSha, RunId
from constructicon.core.component import CapabilityRequirement
from constructicon.core.control import RunRecord
from constructicon.core.errors import AdmissionError, ContractViolation
from constructicon.core.gates import MergeEvaluation
from constructicon.core.grants import Posture
from constructicon.core.graph import Graph
from constructicon.core.identity import digest
from constructicon.core.run import OwnershipLost, RunStatus
from constructicon.runtime.context import NodeContext
from constructicon.sdk import flow, port_type, task
from constructicon.substrate.gates.runner import BoundGateRunner, CheckSpec
from constructicon.substrate.git.authority import lock_file
from constructicon.substrate.journal.sqlite import SqliteJournal

LEASE_TTL_S = 5.0  # The longest wait after a command that was killed.
CHECK_TIMEOUT_S = 3600.0


class Landing(BaseModel):
    """What one finished run decided."""

    model_config = ConfigDict(frozen=True)

    outcome: Literal["landed", "already landed", "refused", "moved"]
    commit: str | None = None
    checks: tuple[tuple[str, str, str], ...] = ()  # name, status, detail


class Unready(Exception):
    """Why nothing could be decided, for the developer to read."""


@task("land/gate", output="evaluation",
      capabilities=(CapabilityRequirement(alias="gates", kind="gates"),))
async def gate(
    candidate: Annotated[str, port_type("land/Candidate")], ctx: NodeContext,
) -> Annotated[MergeEvaluation, port_type("land/Evaluation")]:
    gates = ctx.capability("gates")
    assert isinstance(gates, BoundGateRunner)
    evaluation = gates.verify(GitSha(candidate))
    if evaluation.subject is None and all(check.ok for check in evaluation.checks):
        # Nothing to merge: it landed before, perhaps with another check than this one.
        return evaluation.model_copy(update={"checks": gates.check_target()})
    return evaluation


@task("land/merge", output="landing")
async def merge(
    evaluation: Annotated[MergeEvaluation, port_type("land/Evaluation")], ctx: NodeContext,
) -> Annotated[Landing, port_type("land/Landing")]:
    checks = tuple((check.name, check.status, check.detail) for check in evaluation.checks)
    if evaluation.subject is None and not any(
            check.name == "merge-conflict" for check in evaluation.checks):
        return Landing(outcome="already landed", checks=checks)
    if evaluation.subject is None or not evaluation.ok:
        return Landing(outcome="refused", checks=checks)
    receipt = await ctx.effect("merge_verified", evaluation.subject.model_dump(mode="json"),
                               attestation_id=evaluation.attestation_id)
    if receipt.status != "committed":
        return Landing(outcome="moved")
    return Landing(outcome="landed", commit=receipt.external_reference, checks=checks)


def _git(folder: Path, *argv: str, no: str | None = None, given: str = "") -> str:
    """What Git printed. ``no`` is the answer for the exit code 1."""
    done = subprocess.run(["git", *argv], cwd=folder, input=given,
                          capture_output=True, encoding="utf-8", errors="replace", check=False)
    if done.returncode == 1 and no is not None:
        return no
    if done.returncode:
        raise Unready(f"git {argv[0]}: {done.stderr.strip()[-500:]}")
    return done.stdout.strip()


def _commit(repo: Path, *names: str) -> str:
    for name in names:
        if commit := _git(repo, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}", no=""):
            return commit
    raise Unready(f"there is no branch {names[-1].removeprefix('refs/heads/')!r}" + (
        "" if names[1:] else " to land on. Name it with --onto"))


def _contains(repo: Path, new: str, old: str) -> bool:
    return _git(repo, "merge-base", "--is-ancestor", old, new, no="no") != "no"


def _deliver(repo: Path, authority: Path, target: str, newest: str) -> None:
    """Give the developer the newest landing. It contains the others and keeps them all."""
    _git(repo, "fetch", "-q", "--no-tags", "--no-write-fetch-head", str(authority), newest)
    _git(repo, "update-ref", "--no-deref",
         f"refs/constructicon/{target.removeprefix('refs/heads/')}", newest)


def _prepare(state: Path, common: Path, target: str, base: str, candidate: str,
             drop: bool = False) -> str:
    """Bring both commits and the target branch to the private repository. Returns the
    commit to merge into: the developer's own, or the landing that waits for them."""
    if _git(common, "rev-parse", "--is-shallow-repository") == "true":
        raise Unready("this is a shallow clone. Use: git fetch --unshallow")
    if " commit " in _git(common, "ls-tree", "-r", candidate):
        raise Unready("submodules are not supported")
    authority = state / "authority.git"
    object_format = _git(common, "rev-parse", "--show-object-format")
    if not (authority / "objects").exists():
        shutil.rmtree(authority, ignore_errors=True)
        _git(state, "init", "-q", "--bare", f"--object-format={object_format}", str(authority))
    for lock in authority.rglob("*.lock"):
        lock.unlink()  # A dead Git left it: this process holds the lane.
    _git(authority, "config", "core.longpaths", "true")  # Windows stops at 260 otherwise.
    _git(authority, "fetch", "-q", "--no-tags", "--no-write-fetch-head", str(common),
         base, candidate)
    ours = _git(authority, "rev-parse", "--verify", "--quiet", target, no="")
    waiting = ours and _git(  # Landed here, and not yet in the developer's branch.
        authority, "for-each-ref", "--format=%(objectname)", f"--merged={ours}",
        f"--no-merged={base}", "refs/constructicon/effects")
    branch = target.removeprefix("refs/heads/")
    if drop and waiting:
        print(f"Dropped. These are no longer on their way to {branch}. To have one, land it again:")
        print(_git(authority, "log", "--no-walk", "--format=    %h %s",
                   *(f"{landed}^2" for landed in waiting.split())))
    elif drop:
        print(f"Nothing waits for {branch}.")
    if drop or not waiting:
        _git(authority, "update-ref", target, base, ours or "0" * len(base))
        return base
    _deliver(common, authority, target, ours)
    return ours


async def _land(state: Path, authority: Path, target: str, candidate: str,
                check: CheckSpec) -> Landing:
    journal = SqliteJournal(state / "journal.db")
    world = git_world(
        journal=journal, repo_path=authority, workspaces_root=state / "ws", target_ref=target,
        checks=(check,), changes_must_run=True)
    system = Constructicon(
        journal=journal, capabilities=world.capabilities, catalog=world.catalog,
        effects=world.effects, lease_ttl_s=LEASE_TTL_S, heartbeat_interval_s=1.0,
        root_grants=DEFAULT_ROOT_GRANTS.model_copy(update={"posture": Posture.WRITE}))
    # Exact versions: a newer release of this command uses the same journal.
    graph = flow(
        "land/branch",
        gate.ref(version=str(system._register(gate)), bind={"gates": "git-gates"}),
        merge.ref(version=str(system._register(merge))),
        inputs=gate.definition.inputs, outputs=merge.definition.outputs).definition.body
    assert isinstance(graph, Graph)
    onto = _git(authority, "rev-parse", target)
    request = str(digest("land", 1, {
        "target": target, "onto": onto, "candidate": candidate,
        "graph": graph.model_dump(mode="json"),
        "gates": str(world.gates.check_set_hash)}))
    number = 1
    while (found := system.run_state(run := RunId(f"land-{request[-16:]}-{number}"))) and (
            found.status not in (RunStatus.PENDING, RunStatus.RUNNING)):
        number += 1
    if found is None:
        result = await system._start_direct(graph, {"candidate": candidate}, run_id=run)
    else:
        print("Finishing the run that was interrupted.", flush=True)
        # Its owner is dead, because this process holds the lane. Its lease lapses soon.
        deadline = time.monotonic() + 4 * LEASE_TTL_S
        while True:
            try:
                result = await system._resume_direct(run)
                break
            except OwnershipLost as exc:
                if time.monotonic() > deadline:
                    raise Unready(f"run {run} still has an owner: {exc}") from exc
                time.sleep(0.2)
    if result.status is not RunStatus.SUCCEEDED:
        raise Unready(f"run {run} {result.status}: {'; '.join(result.failures.values())}")
    landing = Landing.model_validate(result.outputs["landing"])
    now = str(world.authority.resolve_ref(target))
    if landing.outcome != "refused" and now != (landing.commit or onto):
        return Landing(outcome="moved")  # The developer dropped it after the run died.
    if landing.outcome == "already landed" and all(
            status == "passed" for _, status, _ in landing.checks):
        return landing.model_copy(update={"commit": now})
    return landing


def _cut(text: str, width: int) -> str:
    return text if len(text) <= width else f"{text[:width - 3]}..."


def _short(name: str, status: str, detail: str) -> str:
    """A check in one line. Its last line says how many tests it skipped. For one that did
    not pass, that is the last line of the form "what: why"."""
    lines = [line.strip() for line in detail.splitlines() if line.strip()]
    told = [line for line in lines if status != "passed" and re.search(
        r"[^\d\s]:\s*\S", line)]  # Not a time of day.
    return ": ".join((_cut(name, 40), status, *(told or lines)[-1:]))


def _row(text: str) -> None:
    """Print one line of the terminal, whatever a name or an output contains."""
    text = "".join(char if char.isprintable() else " " for char in text)
    print(_cut(text, shutil.get_terminal_size((100, 24)).columns))


def _show(landing: Landing) -> None:
    """Say what the checks found."""
    # Until the command itself passes, what the checks after it say helps nobody.
    for name, status, detail in landing.checks[:None if landing.checks[0][1] == "passed" else 1]:
        if status != "passed":
            print(f"\n{name}: {status}\n{detail.strip()}")
        elif name != "changed-files":
            print()
            _row(_short(name, status, detail))
        elif detail:
            print(f"\nNote: these changed Python files were {detail.strip()}")


def _report(repo: Path, authority: Path, target: str, landing: Landing, merge: str) -> int:
    _show(landing)
    if landing.commit is None:
        print("\nNot landed." if landing.outcome == "refused" else
              "\nIt had landed before, and what is there now does not pass this check.",
              "This command changed none of your branches or files.")
        if any(status == "infrastructure_error" for _, status, _ in landing.checks):
            return 2
        name, status, _ = landing.checks[0]  # The command, or what kept it from running.
        repair = "fix what is named above, commit"
        if name == "packages":  # Before the merge, uv would install the old ones.
            repair = "install exactly its locked packages (with uv: uv sync)"
        elif status == "failed":
            print("The command ran in a copy that has only committed files, and it must leave "
                  "that copy as it is.")
        elif status == "passed" and landing.checks[-1][0] == "snapshot-integrity":
            repair = ("let the command write nothing into the project's folder (pytest's tmp_path "
                      "works), commit")
        # An agent does what this line says.
        print(f"To go on, {merge}{repair}, and type the same command again.")
        return 1
    branch, commit = target.removeprefix("refs/heads/"), landing.commit
    _deliver(repo, authority, target, commit)
    print(f"\n{landing.outcome.capitalize()} on refs/constructicon/{branch}: {commit}")
    if landing.outcome == "landed":
        print("Note: a pass does not prove that the tests cover what is new.")
    _take(repo, target, commit)
    return 0


def _take(repo: Path, target: str, commit: str) -> None:
    """Print the command that brings a landing to the developer's branch, if it waits."""
    branch = target.removeprefix("refs/heads/")
    if _contains(repo, target, commit):
        return
    if not _contains(repo, commit, target):  # Git would refuse the command.
        print(f"\n{branch} got other commits. The next landing checks them together with "
              f"{commit[:12]}.")
        return
    print(f"\n{branch} has not moved. Its owner takes exactly the tested commit with:\n")
    # Git moves a branch only from the folder that has it, if there is one.
    folder = _git(repo, "for-each-ref", "--format=%(worktreepath)", target)
    there = f'-C "{folder}" ' if folder and Path(folder) != repo else ""
    print(f"    git {there}merge --ff-only {commit}" if folder else
          f"    git fetch . {commit}:{branch}")


def _program(authority: Path, merged: tuple[str, ...], name: str) -> str:
    """A program that one of the merged commits has is the merge's own; any other is the
    developer's."""
    if os.path.dirname(name) and not os.path.isabs(name):
        if ".." not in Path(name).parts and any(_git(
                authority, "ls-tree", "--full-tree", commit, "--", Path(name).as_posix())
                for commit in merged):
            return name
        name = os.path.abspath(name)
    if name == "python" and not shutil.which(name):
        name = "python3"  # All that Linux and macOS have outside an environment.
    if not (found := shutil.which(name) or shutil.which(f"{name}.exe")):
        raise Unready(f"there is no program {name!r} here. Activate the environment that has "
                      "it, or add it to your project's packages, and type the same command again")
    if Path(found).stem.lower() == "uv":  # It would install the project again in the merge.
        raise Unready("after the --, start with the program itself, as in: -- pytest -q. "
                      "It runs in the active environment, or else in your project's .venv")
    return found if os.path.dirname(name) else name


def _places() -> tuple[Path, Path, Path]:
    """The developer's folder, the Git folder of its repository, and our state for that."""
    repo = Path(_git(Path.cwd(), "rev-parse", "--show-toplevel"))
    # The worktrees of a repository share its branches, so they share the lane too.
    common = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    name = common.parent.name if common.name == ".git" else common.stem
    return repo, common, Path.home() / ".constructicon" / "land" / (
        f"{name[:24]}-{hashlib.sha256(str(common).encode()).hexdigest()[:8]}")


def _list() -> int:
    """Show every landing of this repository, the newest last. This changes nothing."""
    repo, _, state = _places()
    runs = []
    if (state / "journal.db").exists():
        journal = SqliteJournal(state / "journal.db")
        if lane := lock_file(state / "lane.lock"):
            lane.close()
        runs = journal.run_records(limit=sys.maxsize)
    if not runs:
        print("Nothing has landed here.")
        return 0
    # A check holds up the heartbeat of its run, so only the lane says that somebody works.
    begun = [run for run in runs if run.status in (RunStatus.PENDING, RunStatus.RUNNING)]
    current = None if lane or not begun else max(
        begun, key=lambda run: run.lease_expires_at or run.created_at)
    refs = dict(line.split() for line in _git(
        repo, "for-each-ref", "--format=%(refname) %(objectname)",
        "refs/heads", "refs/constructicon").splitlines())

    def recorded(run: RunRecord) -> dict[str, Any]:
        """The inputs and outputs of a run by their names, and why it failed."""
        made = dict(journal.run_inputs(run.run_id) or {})
        for event in journal.events(run.run_id, limit=sys.maxsize):
            if event.kind == "NodeFailed" and event.payload:
                made["failure"] = _short("the run", "failed", str(event.payload.get("error")))
            elif event.kind == "NodeCompleted" and event.path and (
                    done := journal.checkpoint(run.run_id, event.path)):
                made |= {name: output.payload for name, output in done.outputs.items()}
        return made

    @functools.cache
    def merges(folder: Path, at: str) -> set[str]:
        return set(_git(folder, "rev-list", "--merges", at).split())

    def where(target: str, commit: str) -> str:
        branch = target.removeprefix("refs/heads/")
        for folder, at, said in (
                (repo, refs.get(target), f"landed, in {branch}"),
                (repo, refs.get(f"refs/constructicon/{branch}"), f"landed, waits for {branch}"),
                (state / "authority.git", target, "interrupted")):  # Before its delivery.
            if at and commit in merges(folder, at):
                return said
        return "landed, dropped"

    rows, landed = [], set()
    with ThreadPoolExecutor() as pool:  # Each read opens the journal again, which is slow.
        for run, made in zip(runs, pool.map(recorded, runs), strict=True):
            verdict, why = "nothing decided", made.get("failure", "")
            if run in begun:
                verdict = "running" if run == current else "interrupted"
            elif "landing" in made:
                landing = Landing.model_validate(made["landing"])
                bad = [check for check in landing.checks if check[1] != "passed"]
                why = "".join(_short(*check) for check in (bad or landing.checks)[:1])
                if landing.commit:
                    landed.add(landing.commit)
                    verdict = where(made["evaluation"]["subject"]["target_ref"], landing.commit)
                elif bad and all(status != "infrastructure_error" for _, status, _ in bad):
                    verdict = "refused"
                elif not bad and landing.outcome == "already landed":
                    verdict = landing.outcome
            rows.append((run, verdict, why, str(made["candidate"])))
    subjects = dict(line.partition(" ")[::2] for line in _git(
        repo, "rev-list", "--no-walk", "--ignore-missing", "--no-commit-header",
        "--format=%H %s", "--stdin", given="\n".join(row[3] for row in rows)).split("\n"))
    wide = max(len(row[1]) for row in rows)
    for run, verdict, why, commit in rows:
        names = ", ".join(ref.removeprefix("refs/heads/") for ref, at in refs.items()
                          if at == commit and ref.startswith("refs/heads/"))
        _row(f"{run.created_at.astimezone():%d %b %H:%M}  {verdict:<{wide}}  {commit[:12]} "
             f"{f'({_cut(names, 30)}) ' if names else ''}{subjects.get(commit, '')}")
        if why:
            _row(f"{'':14}{why}")
    for ref, commit in refs.items():
        branch = ref.removeprefix("refs/constructicon/")
        if commit in landed and branch != ref and f"refs/heads/{branch}" in refs:
            _take(repo, f"refs/heads/{branch}", commit)
    return 0


def _run(branch: str | None, onto: str, check: tuple[str, ...]) -> int:
    """Land the branch. Without one, drop the landings that wait."""
    repo, common, state = _places()
    state.mkdir(parents=True, exist_ok=True)
    if (lane := lock_file(state / "lane.lock")) is None:
        print("Waiting for another landing in this repository.", flush=True)
        while (lane := lock_file(state / "lane.lock")) is None:
            time.sleep(0.5)
    with lane:
        target = f"refs/heads/{onto}"
        base = _commit(repo, target)
        if branch is None:
            # In this order: after a kill between the two, the next run delivers it again.
            _git(repo, "update-ref", "--no-deref", "-d", f"refs/constructicon/{onto}")
            _prepare(state, common, target, base, base, drop=True)
            return 0
        candidate = _commit(repo, f"refs/heads/{branch}", branch)
        # Uvx puts this command's own environment first on PATH. Uv made it for a tool: it is
        # in a cache, or has a receipt. Any other that has this command is the developer's.
        ours = Path(sys.prefix).resolve()
        if ours != Path(os.environ.get("VIRTUAL_ENV", "")).resolve() and (
                (ours / "uv-receipt.toml").exists()
                or any((folder / "CACHEDIR.TAG").exists() for folder in ours.parents)):
            programs = Path(sys.executable).parent.resolve()
            os.environ["PATH"] = os.pathsep.join(
                place for place in os.environ.get("PATH", os.defpath).split(os.pathsep)
                if Path(place).resolve() != programs)
        # Conda starts every terminal in "base", which says nothing about this project.
        if not (os.environ.get("VIRTUAL_ENV") or (os.environ.get("CONDA_PREFIX")
                and os.environ.get("CONDA_DEFAULT_ENV") != "base")):
            own = repo / ".venv"
            programs = own / ("Scripts" if os.name == "nt" else "bin")
            # One that WSL made has nothing that Windows can start, and the reverse.
            if (own / "pyvenv.cfg").is_file() and (
                    programs / ("python.exe" if os.name == "nt" else "python")).is_file():
                os.environ["VIRTUAL_ENV"] = str(own)
                os.environ["PATH"] = os.pathsep.join(
                    (str(programs), os.environ.get("PATH", os.defpath)))
                print(f"No environment is active, so this uses {own}.")
            elif (repo / "uv.lock").exists():
                raise Unready("this project uses uv, and has no .venv that works here. Run uv "
                              "sync, or activate its environment, and type the same command again")
            elif found := shutil.which("python") or shutil.which("python3"):
                print(f"No environment is active, so python is {found}.")
        # Without the option, a look at the state may rewrite the developer's index.
        if _git(repo, "--no-optional-locks", "status", "--porcelain", "--untracked-files=no"):
            print("Your uncommitted changes are not part of this check.")
        print(f"Checking the merge of {branch} ({candidate[:12]}) into {onto}. "
              "The command runs as you, with no sandbox. Its output comes at the end.", flush=True)
        authority = state / "authority.git"
        tip = _prepare(state, common, target, base, candidate)
        command = CheckSpec(  # Its name is what was typed. People read it in every answer.
            subprocess.list2cmdline(check) if os.name == "nt" else shlex.join(check),
            (_program(authority, (candidate, tip, base), check[0]), *check[1:]), CHECK_TIMEOUT_S)

        def land(commit: str) -> Landing:
            while (landing := asyncio.run(
                    _land(state, authority, target, commit, command))).outcome == "moved":
                print("The base moved after the interrupted check. Checking again.", flush=True)
            return landing

        if not _contains(authority, tip, base):
            print(f"{onto} has new commits, and {tip[:12]}, which landed earlier, does not have "
                  "them. Checking the two together first.", flush=True)
            if (both := land(base)).commit is None:
                _show(both)
                raise Unready(
                    f"Nothing can land until {onto} and {tip[:12]} pass together. "
                    f"The owner of {onto} merges the two and repairs the result there:\n"
                    f"    git merge {tip}\n"
                    f"or gives up every landing that {onto} does not have. Start this command "
                    "as you did now, with:\n"
                    f"    constructicon-land --drop{'' if onto == 'main' else f' --onto {onto}'}\n"
                    f"Then land {branch} with the same command again.")
            tip = both.commit
            _deliver(repo, authority, target, tip)
            print(f"They pass together, as {tip[:12]}. The merge contains both.", flush=True)
        elif tip != base:
            print(f"{tip[:12]} landed earlier and is not in {onto} yet, so the merge contains it "
                  "too.", flush=True)
        # A branch that has it all needs no merge, only the repair.
        merge = "" if _contains(authority, candidate, tip) else (
            f"merge {onto if tip == base else tip} into {branch}, ")
        return _report(repo, authority, target, land(candidate), merge)


def _interrupt(*_: object) -> None:
    # The handler of asyncio would wait for the check to end and then cancel the run.
    raise KeyboardInterrupt


def main() -> None:
    # A Git alias or hook sets these, and each would name the developer's repository.
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                 "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE", "GIT_PREFIX"):
        os.environ.pop(name, None)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError):
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(
        prog="constructicon-land", allow_abbrev=False,
        usage="constructicon-land BRANCH [--onto main] -- COMMAND ...\n"
        "       constructicon-land --drop [--onto main]\n"
        "       constructicon-land --list",
        description="Land a branch only if the exact merge passes your tests.",
        epilog="The command runs as you, with no sandbox. Exit codes: 0 landed, 1 refused, "
               "2 nothing decided.")
    parser.add_argument("branch", nargs="?")
    parser.add_argument("--onto", help="the branch to land on (default: main)")
    parser.add_argument("--drop", action="store_true",
                        help="give up the landings that the --onto branch does not have yet")
    parser.add_argument("--list", action="store_true",
                        help="show every landing of this repository, and where it is now")
    argv = sys.argv[1:]
    mark = argv.index("--") if "--" in argv else len(argv)
    options, more = parser.parse_known_args(argv[:mark])
    check = tuple(argv[mark + 1:])
    if more and check:
        parser.error(f"unknown: {' '.join(more)}")
    check = check or tuple(more)  # "poetry run" takes the -- away.
    if options.drop and (options.branch or check):
        parser.error("--drop takes no branch and no command")
    if options.list and (options.drop or options.onto is not None or options.branch or check):
        parser.error("--list takes nothing else. It shows every landing of this repository")
    if not (options.drop or options.list) and not (options.branch and check):
        parser.error("say which branch, and how to test the merge, for example: "
                     "my-branch -- python -m pytest -q")
    signal.signal(signal.SIGINT, _interrupt)
    try:
        sys.exit(_list() if options.list else _run(
            options.branch, "main" if options.onto is None else options.onto, check))
    except (Unready, ContractViolation, AdmissionError, OSError) as exc:
        sys.stdout.flush()  # In a log, the reason comes before the advice.
        print(f"constructicon-land: {exc}", file=sys.stderr)
        sys.exit(2)
    except Exception:  # Python would exit with 1, which means that a check refused.
        traceback.print_exc()
        sys.exit(2)
    except KeyboardInterrupt:
        print("\nInterrupted. The same command finishes this run.", file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    # Run as the importable module, never as ``__main__``: the graph names its steps by it.
    from constructicon.api import land

    land.main()
