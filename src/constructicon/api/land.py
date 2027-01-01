"""``constructicon-land``: land a branch only if the exact merge passes your tests.

Two branches can each pass alone, merge without a conflict, and break together. This
command prepares the merge in a private bare repository, runs one check command in a
real checkout of exactly that merge commit, and records it only when the check passes.
It does not move the developer's branch or edit their folder. They get the tested commit
under ``refs/constructicon/`` and the fast-forward to type, and under ``refs/proofs/`` what the
check said of it, for every other clone.

A landing is an ordinary journaled run, and a repository has one lane of them. Every
command starts a new run and checks for itself. It never resumes one that died, because
a package or a variable may have changed since. Exit code 0 always means that this check
passed now, on the named commit, also when the branch had landed before.

A landed commit stays the base of the next check until the developer's branch
contains it. When that branch gets other commits first, they are checked together
with it like any candidate, and only a failure asks for a person.

The branch can be one of a remote, such as ``origin/main``. Each command then fetches it first, and
lands on exactly that commit. It pushes nothing: the developer gets the push to type. A target is
the full name of a Git reference everywhere, and people read and type its short name.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import functools
import hashlib
import itertools
import json
import os
import re
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, cast

from pydantic import BaseModel, ConfigDict

from constructicon.api.system import DEFAULT_ROOT_GRANTS, Constructicon, GitWorld, git_world
from constructicon.core.address import GitSha, RunId
from constructicon.core.component import CapabilityRequirement
from constructicon.core.control import RunRecord
from constructicon.core.effect import MergeSubject
from constructicon.core.errors import AdmissionError, ConstructiconError, ContractViolation
from constructicon.core.gates import MergeEvaluation
from constructicon.core.grants import Posture
from constructicon.core.graph import Graph
from constructicon.core.manifest import parse_manifest_json
from constructicon.core.run import RunStatus
from constructicon.runtime.context import NodeContext
from constructicon.sdk import flow, port_type, task
from constructicon.substrate.gates.environment import by_uv
from constructicon.substrate.gates.runner import (
    NEW,
    BoundGateRunner,
    CheckSpec,
    _text,
    reason,
    with_suppress_kill,
)
from constructicon.substrate.git.authority import _remove_tree, lock_file
from constructicon.substrate.git.checkout import TAGS, short_name
from constructicon.substrate.journal.sqlite import SqliteJournal

CHECK_TIMEOUT_S = 3600.0  # The README names it.
FETCH_TIMEOUT_S = 120.0
REMOTE = "refs/remotes/"  # How a target that is the branch of a remote begins.
RUNS = 30  # The most that --why starts the command. The README names it.
NEWEST = 20  # Of the commits that --list shows of a target. The README names it.
# The folders of a path of this computer. One with a space is known only between quotes.
_FOLDERS = re.compile(r"""(?<=["'])(?:[A-Za-z]:)?[\\/][^"'\n]*[\\/]|"""
                      r"""(?<![^\s"'=:(,])(?:[A-Za-z]:)?[\\/]\S*[\\/]""")


class Landing(BaseModel):
    """What one finished run decided."""

    model_config = ConfigDict(frozen=True)

    outcome: Literal["landed", "already landed", "refused"]
    commit: str | None = None
    checks: tuple[tuple[str, str, str], ...] = ()  # name, status, detail

    @property
    def undecided(self) -> bool:
        """Whether a check gave no answer, which says nothing about the merge."""
        return any(status in ("infrastructure_error", "timeout") for _, status, _ in self.checks)


class Unready(Exception):
    """Why nothing could be decided, for the developer to read."""


@task("land/gate", output="evaluation",
      capabilities=(CapabilityRequirement(alias="gates", kind="gates"),))
async def gate(
    candidate: Annotated[str, port_type("land/Candidate")],
    tags: Annotated[str, port_type("land/Tags")], ctx: NodeContext,
) -> Annotated[MergeEvaluation, port_type("land/Evaluation")]:
    gates = ctx.capability("gates")
    assert isinstance(gates, BoundGateRunner)
    evaluation = gates.verify(GitSha(candidate), tags)
    if evaluation.subject is None and all(check.ok for check in evaluation.checks):
        # Nothing to merge: it landed before, perhaps with another check than this one.
        return evaluation.model_copy(update={"checks": gates.check_target(tags)})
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
    if receipt.status != "committed":  # Only this command moves the target, one at a time.
        raise ContractViolation(f"the private repository was changed: {receipt.observed_state}")
    return Landing(outcome="landed", commit=str(evaluation.subject.merge_commit), checks=checks)


def _git(folder: Path, *argv: str, no: str | None = None, given: str = "") -> str:
    """What Git printed. ``no`` is the answer for the exit code 1."""
    # As bytes, because Windows would write each new line as two characters.
    done = subprocess.run(["git", *argv], cwd=folder, input=given.encode(), capture_output=True,
                          check=False)
    if done.returncode == 1 and no is not None:
        return no
    if done.returncode:
        raise Unready(f"git {argv[0]}: {done.stderr.decode('utf-8', 'replace').strip()[-500:]}")
    return done.stdout.decode("utf-8", "replace").strip("\n")


def _refs(folder: Path, *names: str) -> dict[str, str]:
    return dict(line.split(" ") for line in _git(
        folder, "for-each-ref", "--format=%(refname) %(objectname)", *names).split("\n") if line)


def _tags(folder: Path) -> str:
    """Every tag, as a checkout wants them. _git takes the last new line away."""
    return "".join(f"{line}\n" for line in _git(
        folder, "for-each-ref", f"--format={TAGS}", "refs/tags").split("\n") if line)


def _typed(*argv: str) -> str:
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


# GitHub takes only commits outside of branches and tags. The first proofs were tags, without "v2".
PROOFS = "refs/proofs/v2"


def _commit(repo: Path, branch: str) -> str:
    for name in (f"refs/heads/{branch}", branch):
        if commit := _git(repo, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}", no=""):
            return commit
    raise Unready(f"there is no branch {branch!r}")


def _remotes(repo: Path, target: str) -> list[tuple[str, str]]:
    """The remote that has this target, and its branch there. The name a/b/c can fit two."""
    return [(remote, target.removeprefix(own)) for remote in _git(repo, "remote").split("\n")
            if target.startswith(own := f"{REMOTE}{remote}/") and target != own]


def _target(repo: Path, onto: str) -> str:
    """The full name of what to land on."""
    here, there = f"refs/heads/{onto}", f"{REMOTE}{onto}"
    remotes = _remotes(repo, there)
    # Exactly this name. Windows and macOS find main as Main too, where no landing waits.
    fits = [*[f"the branch {onto} of this repository"] * (here in _refs(repo, here)),
            *(f"the branch {branch} of the remote {remote}" for remote, branch in remotes)]
    if not fits:
        raise Unready(f"there is no branch {onto!r} to land on. Name it with --onto")
    if len(fits) > 1:
        raise Unready(f"{onto} can mean {' and '.join(fits)}. Give one of them another name")
    return there if remotes else here


def _base(repo: Path, onto: str) -> tuple[str, str]:
    """What to land on, and its commit. That of a remote is fetched now, and what was fetched
    before never counts in its place."""
    target = _target(repo, onto)
    for remote, branch in _remotes(repo, target):
        with tempfile.TemporaryFile() as out:  # A helper that stays could keep a pipe open.
            fetch = subprocess.Popen(
                ["git", "fetch", "-q", "--no-tags", "--no-write-fetch-head", remote,
                 f"+refs/heads/{branch}:{target}"], cwd=repo, stdin=subprocess.DEVNULL, stdout=out,
                stderr=out, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, start_new_session=True)
            try:
                code = fetch.wait(FETCH_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                code = None
            finally:
                if fetch.returncode is None:
                    with_suppress_kill(fetch.pid)
            out.seek(0)
            said = _text(out.read()).strip()[-500:]
        if code != 0:
            raise Unready(f"{onto} cannot be fetched now, so nothing was tested. " + (
                f"Git gave no answer in {FETCH_TIMEOUT_S:g} seconds. " * (code is None))
                + f"Its last words:\n{said or '(none)'}")
    if base := _refs(repo, target).get(target):
        return target, base
    raise Unready(f"there is no branch {onto!r} to land on. Name it with --onto")


def _contains(repo: Path, new: str, old: str) -> bool:
    return _git(repo, "merge-base", "--is-ancestor", old, new, no="no") != "no"


def _deliver(repo: Path, authority: Path, target: str, newest: str, why: bool = False) -> None:
    """Give the developer the newest landing, which contains the others and keeps them all, and
    the proofs. With ``why`` no reference moves, but the commits that the answer names are there."""
    # The settings can say --prune, which takes away the proofs of other computers.
    _git(repo, "fetch", "-q", "--no-tags", "--no-prune", "--no-write-fetch-head", str(authority),
         newest, *([] if why else [f"{PROOFS}/*:{PROOFS}/*"]))
    if not why:
        _git(repo, "update-ref", "--no-deref",
             f"refs/constructicon/{short_name(target)}", newest)


def _doubt(authority: Path, target: str, command: str, commit: str, passed: bool) -> None:
    """Keep the newest landing that did not pass a later command, until something that contains
    it passes that command. The tag has the command as its text."""
    name = f"refs/doubts/{short_name(target)}/" + hashlib.sha256(
        command.encode()).hexdigest()[:16]
    if not passed:
        _git(authority, "update-ref", name, _git(
            authority, "mktag", given=f"object {commit}\ntype commit\ntag doubt\n"
            f"tagger constructicon <> 0 +0000\n\n{command}\n"))
    elif _refs(authority, name) and _contains(authority, commit, name):
        _git(authority, "update-ref", "-d", name)


def _public(text: str) -> str:
    """Without the folders of this computer. They can name a person, and a proof is for all."""
    for home in {str(Path.home()), Path.home().as_posix()} - {"/"}:
        text = text.replace(home, "/~")
    return _FOLDERS.sub("", text)


def _prove(authority: Path, landing: Landing) -> None:
    """Keep what the check said of a landing in a commit on top of it, with the same files."""
    if landing.outcome != "landed" and (landing.commit in _proofs(authority) or not _git(
            authority, "for-each-ref", f"--points-at={landing.commit}",
            "refs/constructicon/effects")):
        return  # It has one from when it landed, or it is a commit of the developer.
    made = [detail for check, _, detail in landing.checks if check == "environment"]
    first, *packages = next((detail for detail in made if detail.startswith(NEW)), (
        "This ran in the developer's own environment." if made else
        "Nothing says in which environment this ran.")).split("\n")
    # Only the first sentence. The others say what the developer has.
    lines = (_short(*map(_public, landing.checks[0])), "",
             f"Command: {_public(landing.checks[0][0])}",
             _public(re.split(r"\. (?=[A-Z])", first)[0]), *packages)
    tree = _git(authority, "rev-parse", f"{landing.commit}^{{tree}}")
    who = f"constructicon <> {int(time.time())} +0000"
    proof = _git(authority, "hash-object", "-t", "commit", "-w", "--stdin", given=(
        f"tree {tree}\nparent {landing.commit}\nauthor {who}\ncommitter {who}\n\n"
        + "".join(f"{_plain(line)}\n" for line in lines)))
    _git(authority, "update-ref", f"{PROOFS}/{proof}", proof)


def _proofs(repo: Path) -> dict[str, tuple[str, ...]]:
    """What the newest proof here of each landing says, the newest last: the target, when, and what
    the check said. Then the tree of the landed commit, its base, and what landed with it."""
    # Anybody can have written one, so read with care: its own name, one parent, and its files.
    made = [proof for line in _git(
        repo, "for-each-ref", "--sort=refname", "--sort=committerdate", "--format="
        "%(refname:lstrip=3) %(objectname) %(parent) %(tree) %(committerdate:unix) "
        "%(contents:subject)", PROOFS,
    ).split("\n") if (proof := re.fullmatch(r"(\w+) \1 (\w+) (\w+) (\d{1,10}) (.*)", line))]
    landings = {landing[1]: landing for line in _fixed(
        repo, "rev-list", "--no-walk", "--ignore-missing", "--no-commit-header",
        "--format=%H %T %P %s", "--stdin", given="\n".join(proof[2] for proof in made),
    ).split("\n") if (landing := re.fullmatch(
        r"(\w+) (\w+) (\w+) (\w+) constructicon: verified merge of \4 into "
        r"(refs/(?:heads|remotes)/\S+)", line))}
    proofs: dict[str, tuple[str, ...]] = {}
    for _, commit, tree, at, why in (proof.groups() for proof in made):
        if (landing := landings.get(commit)) and landing[2] == tree:
            proofs.pop(commit, None)  # The newer one goes to the end.
            proofs[commit] = landing[5], at, why, tree, landing[3], landing[4]
    return proofs


def _landed(authority: Path, target: str, new: str, old: str) -> list[str]:
    """The landings on this very branch that ``new`` has and ``old`` does not."""
    return [line.split()[0] for line in _git(
        authority, "for-each-ref", "--format=%(objectname) %(contents:subject)",
        f"--merged={new}", f"--no-merged={old}", "refs/constructicon/effects",
    ).splitlines() if line.endswith(f" into {target}")]


def _prepare(state: Path, common: Path, target: str, base: str, candidate: str,
             tags: str = "", drop: bool = False, why: bool = False) -> str:
    """Bring both commits, what the tags name, and the target branch to the private
    repository. Returns the commit to merge into: the developer's own, or the landing that
    waits for them."""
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
    # Git merges with the attributes of the branch it merges into, such as "merge=union".
    _git(authority, "config", "attr.tree", target)
    # Git may tidy up now, and a --why or a crew at work needs commits that no branch has.
    _git(authority, "-c", "gc.pruneExpire=2.weeks.ago", "fetch", "-q", "--no-tags",
         "--no-write-fetch-head", "--stdin", str(common),
         given="\n".join((base, candidate, *(
             line.partition(" ")[0] for line in tags.split("\n") if line))))
    ours = _git(authority, "rev-parse", "--verify", "--quiet", target, no="")
    # They wait only when the newest is our target. Else it followed a branch that had them and
    # was changed since.
    landed = _landed(authority, target, ours, base) if ours else []
    waits = ours in landed
    if waits and target.startswith(REMOTE):
        # A push has to keep the remote's own line of commits, so they wait only on exactly the
        # commit that it has now. A branch can bring an older landing too, which is not on the line.
        line = _git(authority, "rev-list", "--first-parent", ours, f"^{base}").split()
        waits = {*line} <= {*landed} and base == _git(
            authority, "rev-parse", "--verify", "--quiet", f"{ours}~{len(line)}", no="")
    if waits and not drop:
        _deliver(common, authority, target, ours, why)
        return ours
    branch = short_name(target)
    if ours in landed:
        print(f"Dropped. These are no longer on their way to {branch}. To have one, land it again:"
              if drop else f"{branch} has moved, and not to one of these landings. What it does "
              "not have yet has to land again:")
        print(_git(authority, "log", "--no-walk", "--format=    %h %s",
                   *(f"{commit}^2" for commit in landed)))
    elif drop:
        print(f"Nothing waits for {branch}.")
    # In this order: after a kill between two of them, the next run delivers it again.
    if not why or ours in landed:
        _git(common, "update-ref", "--no-deref", "-d", f"refs/constructicon/{branch}")
    _git(authority, "update-ref", target, base, ours or "0" * len(base))
    if drop:
        for doubt in _refs(authority, f"refs/doubts/{branch}/*"):
            _git(authority, "update-ref", "-d", doubt)
    return base


@contextlib.contextmanager
def _place(state: Path) -> Iterator[Path]:
    """The folder for the checkouts. It is neither hidden nor temporary, because some tests
    leave such folders out. The authority empties what a killed run left there."""
    _remove_tree(state / "ws", best_effort=True)  # An older release had its copies there.
    place = (Path.home() / "constructicon-land" / state.name).resolve()
    try:
        yield place
    finally:
        if os.name == "nt":  # It finds a path of more than 260 characters only when it begins so.
            place = Path(f"\\\\?\\{place}")
        else:  # The command may have closed a folder, even to itself.
            for folder, inner, _ in os.walk(place):
                for path in (Path(folder, name) for name in inner):
                    with contextlib.suppress(OSError):
                        if not path.is_symlink():
                            path.chmod(0o700)
        _remove_tree(place, best_effort=True)
        with contextlib.suppress(OSError):  # Another repository has a checkout there.
            place.parent.rmdir()


@contextlib.contextmanager
def _room(state: Path) -> Iterator[Path]:
    """A folder of its own for each crew and each --why at work, to go away as a whole."""
    for number in itertools.count(1):
        if held := lock_file(state / f"repair-{number}.lock"):
            name = f"{state.name}-repair" + f"-{number}" * (number > 1)
            with held, _place(state.with_name(name)) as place:
                yield place
            return


async def _land(state: Path, authority: Path, target: str, candidate: str, tags: str,
                check: CheckSpec, place: Path) -> Landing:
    journal = SqliteJournal(state / "journal.db")
    world = git_world(
        journal=journal, repo_path=authority, workspaces_root=place, target_ref=target,
        checks=(check,), checkout=True)
    system = Constructicon(
        journal=journal, capabilities=world.capabilities, catalog=world.catalog,
        effects=world.effects,
        root_grants=DEFAULT_ROOT_GRANTS.model_copy(update={"posture": Posture.WRITE}))
    # Exact versions: a newer release of this command uses the same journal.
    graph = flow(
        "land/branch",
        gate.ref(version=str(system._register(gate)), bind={"gates": "git-gates"}),
        merge.ref(version=str(system._register(merge))),
        inputs=gate.definition.inputs, outputs=merge.definition.outputs).definition.body
    assert isinstance(graph, Graph)
    tested = str(world.authority.resolve_ref(target))  # When the target has it all already.
    # The tags are an input, so the journal keeps the names that the check could see.
    result = await system._start_direct(graph, {"candidate": candidate, "tags": tags})
    if result.status is not RunStatus.SUCCEEDED:
        raise Unready(f"{result.run_id} {result.status}: {'; '.join(result.failures.values())}")
    landing = Landing.model_validate(result.outputs["landing"])
    if landing.commit and landing.commit != str(world.authority.resolve_ref(target)):
        # The same merge landed before and was dropped, so the journal answered and Git stayed as
        # it was. The check of this run passed on it too. It goes only where its own base stands.
        _git(authority, "update-ref", target, landing.commit, f"{landing.commit}^")
    if landing.outcome == "already landed" and all(
            status == "passed" for _, status, _ in landing.checks):
        landing = landing.model_copy(update={"commit": tested})
    if landing.commit:
        _prove(authority, landing)
    return landing


def _cut(text: str, width: int) -> str:
    return text if len(text) <= width else f"{text[:width - 3]}..."


def _short(name: str, status: str, detail: str) -> str:
    """A check in one line. The last line of one that passed says how many tests it skipped."""
    last = reason(detail) if status != "passed" else detail.strip("=\n ").rpartition("\n")[2]
    last = last.strip("= ")  # pytest makes its line as wide as the terminal.
    return ": ".join(filter(None, (_cut(name, 40), status, last)))


def _plain(text: str) -> str:
    return "".join(char if char.isprintable() else " " for char in text)


def _row(text: str) -> None:
    """Print one line of the terminal, whatever a name or an output contains."""
    print(_cut(_plain(text), shutil.get_terminal_size((100, 24)).columns), flush=True)


TOOK = re.compile(r"It took (no time|[\d. hmins]+ for (your|its) .*)\.\s*")  # What _show says.


def _parts(spent: Mapping[str, float], took: float | None = None) -> str:
    """Where the time of a landing went, the longest first. ``took`` is all of it, if known."""
    runs = int(spent.get("runs", 1)) - 1
    said = {"command": "your command", "environment": "its environment", "files": "its files",
            "more": f"your command {runs} more time{'s' * (runs != 1)}", "rest": "its record"}
    parts = {part: seconds for part, seconds in spent.items() if part in said}
    if took is not None:
        parts["rest"] = took - sum(parts.values())
    return ", ".join(
        f"{_long(seconds) if seconds >= 10 else f'{seconds:.1f} s'} for {said[part]}"
        for part, seconds in sorted(parts.items(), key=lambda each: -each[1])
        if seconds >= 0.05) or "no time"


def _show(landing: Landing) -> None:
    """Say what the checks found."""
    # Until the command itself passes, what the other checks after it say helps nobody.
    passed = landing.checks[0][1] == "passed"
    for number, (name, status, detail) in enumerate(landing.checks):
        if name == "environment":  # Its packages come after the first line, for the record.
            print(f"\nNote: {detail.splitlines()[0]}")
        elif number and not passed and name != "time":
            continue
        elif status != "passed":
            print(f"\n{name}: {status}\n{detail.strip()}")
        elif number and name == "time":  # The first one is the command, whatever its name is.
            print(f"\nIt took {_parts(json.loads(detail))}.")
        elif name != "changed-files":
            print()
            _row(_short(name, status, detail))
        elif detail:
            print(f"\nNote: {detail.strip()}")


def _report(repo: Path, authority: Path, target: str, landing: Landing, merge: str) -> int:
    _show(landing)
    if landing.commit is None:
        name, status, _ = landing.checks[0]  # The command, or what kept it from running.
        print("\nNothing was decided." if landing.undecided else
              "\nNot landed." if landing.outcome == "refused" else
              "\nIt had landed before, and what is there now does not pass this check.",
              "This command changed none of your branches or files.")
        if status == "timeout":
            print(f"The command was stopped, because it took longer than {CHECK_TIMEOUT_S / 60:g} "
                  "minutes. That says nothing about the merge.\nTo go on, type a command that "
                  "takes less time, for example with fewer tests.")
        if landing.undecided:
            return 2
        repair = "fix what is named above, commit"
        if name == "packages":  # Before the merge, uv would install the old ones.
            repair = "install exactly its locked packages (with uv: uv sync)"
        elif status == "failed" and name != "install":
            print("The command ran in a new checkout of the merge, which has only committed "
                  "files.")
        elif status == "passed" and "left-out" in (each[0] for each in landing.checks):
            repair = "make the command run what is named above there, or turn it off there, commit"
        elif status == "passed" and "snapshot-integrity" in (each[0] for each in landing.checks):
            repair = ("run uv lock in the folder of uv.lock, commit"
                      if any(name == "snapshot-integrity" and re.search(r"['/]uv\.lock'", detail)
                             for name, _, detail in landing.checks) else
                      "let the command change no committed file, and name in .gitignore what it "
                      "makes in the project's folder, commit")
        if merge and landing.outcome == "refused" and status == "failed" and name != "packages":
            print("To look for the other change that it fails with, type the same command with "
                  "--why after the branch.")
        # An agent does what this line says.
        print(f"To go on, {merge}{repair}, and type the same command again.")
        return 1
    branch, commit = short_name(target), landing.commit
    _deliver(repo, authority, target, commit)
    print(f"\n{landing.outcome.capitalize()} on refs/constructicon/{branch}: {commit}")
    if landing.outcome == "landed":
        print("Note: a pass does not prove that the tests cover what is new.")
    print(_take(repo, authority, target, commit)[1], end="")
    return 0


def _why(world: GitWorld, onto: str, branch: str, base: str, tip: GitSha, candidate: GitSha,
         tags: str, repair: str) -> int:
    """Name the other changes of a refused merge without which it passes. A change is the step from
    one commit to the next on the first-parent line up to ``tip``. This lands nothing, so others
    land meanwhile. It asks only for commits, and never where a branch is now."""
    authority, target = world.authority, world.gates.target_ref

    def git(*argv: str) -> str:
        return authority._run(*argv).stdout.strip()

    line = [GitSha(commit) for commit in git(
        "rev-list", "--first-parent", "--reverse", tip, f"^{candidate}").split()]
    # It begins with the newest commit that the branch has too.
    line = [*authority.parents_of(line[0])[:1], *line] if line else [tip]
    n, left = len(line) - 1, RUNS
    seen: dict[tuple[GitSha, bool], tuple[str, str]] = {}

    def merged(ours: str, theirs: str, about: str, *parents: str, old: str = "") -> GitSha:
        if old:  # What changed from there to theirs. Git 2.38 takes it only as their common parent.
            common = authority.commit_tree(f"{old}^{{tree}}", "old")
            ours, theirs = (authority.commit_tree(f"{side}^{{tree}}", "new", common)
                            for side in (ours, theirs))
        # With the attributes that are left, which can lack those of a change that is taken out.
        done = authority._run("-c", f"attr.tree={ours}", "merge-tree", "--write-tree", ours, theirs,
                              check=False)
        if done.returncode:
            raise ContractViolation(done.stderr.strip()[-500:] or "these changes conflict")
        return authority.commit_tree(done.stdout.split("\n")[0], about, *parents)

    def test(upto: int, *ways: int, what: str = "", mine: bool = True) -> tuple[str, str]:
        """Run the command on the merge of the branch and the line up to a commit. Each way adds
        one later change to that commit first, or takes one out if it is negative."""
        nonlocal left
        have = ", ".join([*[f"1-{upto}" if upto > 1 else "1"][:upto], *map(str, ways)])
        what = what or (f"{branch} with only change{'s' * (not have.isdecimal())} {have}"
                        if have else f"{branch} alone")
        at, began, status = line[upto], time.monotonic(), "no answer"
        try:
            for k in ways:
                old, new = (line[k - 1], line[k]) if k > 0 else (line[-k], line[-k - 1])
                at = new if at == old else merged(
                    at, new, f"constructicon: from {old} to {new}", at, old=old)
            if (at, mine) in seen:
                return seen[at, mine]
            merge = merged(at, candidate, f"constructicon: verified merge of {candidate} into "
                           f"{target}", at, candidate) if mine else at  # As a landing makes it.
            ran = world.gates.runs
            checks = world.gates._check(merge, MergeSubject(
                repository=authority.repository_id, target_ref=target, candidate=candidate,
                expected_base=at, merge_commit=merge, tested_tree=authority.tree_of(merge),
            ) if mine else None, tags, again=bool(seen))
            left -= world.gates.runs - ran  # The first can need more than one.
            first = next((check for check in checks if not check.ok), checks[0])
            if all(check.status in ("passed", "failed") and check.name != "packages"
                   for check in checks):
                status = first.status
            seen[at, mine] = status, said = status, first.detail
        except (ContractViolation, OSError) as exc:  # Such as files that cannot be here.
            said = str(exc)
        _row(f"  {status:<9} {time.monotonic() - began:5.0f} s  {what}"
             + f": {said}" * (status == "no answer"))
        return status, said

    def end(said: str) -> str:
        lines = [text for text in said.splitlines() if text.strip()][-10:]
        return "\n\n    " + "\n    ".join(lines or ["(it printed nothing)"])

    def show(k: int) -> None:
        about = "rev-list", "--no-walk", "--no-commit-header", "--format=%s"
        old, new = line[k - 1], line[k]
        if git(*about, new).startswith("constructicon: verified merge of "):
            new = (*authority.parents_of(new)[1:2], new)[0]  # The branch, if nobody picked it.
        where = ("is in " if authority.is_ancestor(new, base) else "waits for ") + onto
        _row(f"    change {k}  {new[:12]}  {where:<{len(onto) + 10}}  {git(*about, new)}")
        if (count := git("rev-list", "--count", f"{old}..{new}")) != "1":
            _row(f"{'':14}the last of {count} commits: git log {old[:12]}..{new[:12]}")

    print(f"The merge has {branch} and {n or 'no'} other change{'s' * (n != 1)}{'.:'[n > 0]}\n")
    for k in range(1, n + 1):
        show(k)
    print("\n" * (n > 0) + "Your command runs on it again. If it fails, it runs on parts of it, at "
          f"most {min(RUNS, 2 ** n + n + 4)} times in all. Nothing lands, and other landings need "
          "not wait for it.\n", flush=True)
    status, said = test(n, what="the whole merge")
    if status == "passed":
        print("\nThe whole merge passes now. This landed nothing.")
        if not authority.is_ancestor(candidate, tip):
            print("To land it, type the same command without --why.")
        return 0
    reason = "the command gave no answer on the whole merge"
    if status == "failed":
        status, said = test(n, what=f"the merge without {branch}", mine=False)
        reason = f"{tip[:12]} does not pass the command without {branch} either"
    if status != "passed":
        print(f"\nThis names no change, because {reason}:{end(said)}")
        return 2
    status, said = test(0)
    if status == "failed":
        print(f"\n{branch} alone, without the other changes, fails too:{end(said)}")
        return 1
    named, high = list[int](), n
    while high and status == "passed":  # The branch passes with only what is named.
        low, todo = 0, [*range(1, high)]
        while todo and left > 2:
            at = todo.pop(len(todo) // 2)
            status, _ = test(at, *named)
            low, high = at if status == "passed" else low, at if status == "failed" else high
            todo = [at for at in todo if low < at < high]
        if high - low > 1 or left < 2 or test(
                n, -high, what=f"the whole merge without change {high}")[0] != "passed":
            break
        named.insert(0, high)
        high -= 1
        status = test(0, *named)[0] if left > 1 else ""
    seen.clear()  # The last run must not answer from memory.
    status, said = test(n, what="the whole merge again") if named else ("", "")
    if status != "failed":
        print(f"\nNo single change is proven to be the reason{f' in {RUNS} runs' * (left < 3)}.")
        return 2
    print("\nThe whole merge fails, and passes when you leave out "
          + (f"any one of these {len(named)} changes" if named[1:] else "this change") + ":\n")
    for k in named:
        show(k)
    print(f"\nThe whole merge ends with:{end(said)}\n\nThis is right if your command always gives "
          f"the same result.\nTo go on, {repair}fix what is named above, commit, and type the same "
          "command without --why.")
    return 1


def _take(repo: Path, authority: Path, target: str, commit: str) -> tuple[str, str]:
    """If a landing waits, the commands that show it and bring it to the branch.
    Both name the commit, because the reference can move while a person looks.
    Before them "take" if it can be taken, or "doubt" if it must not be."""
    branch, at = short_name(target), _refs(repo, target).get(target, target)
    if _contains(repo, at, commit):
        return "", ""
    if not _contains(repo, commit, at):  # Git would refuse the command.
        return "", f"\n{branch} got other commits" + (
            f", so Git would refuse to push {commit[:12]}. What {branch} does not have of it yet "
            "has to land again.\n" if target.startswith(REMOTE) else
            f". The next landing checks them together with {commit[:12]}.\n")
    still = (f"{branch} was at {at[:12]} when it was last fetched, and does not have this landing "
             "yet." if target.startswith(REMOTE) else f"{branch} has not moved.")
    if doubt := _git(  # Not about what the owner took nevertheless.
            authority, "for-each-ref", "--count=1", "--format=%(*objectname) %(contents)",
            f"--merged={commit}",
            f"--no-merged={at}", f"refs/doubts/{branch}/*"):
        failed, _, command = doubt.partition(" ")
        has = "It" if failed == commit else f"It has {failed[:12]}, which"
        return "doubt", (
            f"\n{still} Do not take {commit[:12]} yet. {has} later did not pass "
            f"this one:\n\n    {command}\n\nRepair it in a branch, and "
            "land that with this command. If it is repaired already, land any branch that landed "
            "again with this command. If the command is the mistake, start with --drop, and land "
            "what it names again.\n")
    if target.startswith(REMOTE):
        return next((("take", f"\n{still} {_push(repo, branch, *remote, commit)}")
                     for remote in _remotes(repo, target)), ("", ""))
    # Git moves a branch only from the folder that has it, if there is one.
    folder = _git(repo, "for-each-ref", "--format=%(worktreepath)", target)
    why = "" if folder else " No folder has it checked out, so git merge cannot move it."
    there = f'-C "{folder}" ' if folder and Path(folder) != repo else ""
    return "take", (
            f"\n{still}{why} Its owner looks at what is new, and takes exactly "
            f"that tested commit:\n\n    git diff {branch}..{commit}\n    "
            + (f"git {there}merge --ff-only {commit}\n" if folder else
               f"git fetch . {commit}:{branch}\n"))


def _push(repo: Path, onto: str, remote: str, there: str, commit: str) -> str:
    """The commands that show a landing and bring it to a remote. Without any force, Git refuses
    when the remote has something that the landing does not."""
    own = f"{REMOTE}{remote}/"
    # The branch that landed is the second parent. Where it is pushed to says what its name is
    # there. It is named only when nothing else fits, and when Git can bring the landing to it.
    first, *others = _git(repo, "for-each-ref", f"--points-at={commit}^2", "--format=%(if)%(push)"
                          f"%(then)%(push)%(else){own}%(refname:lstrip=2)%(end)",
                          "refs/heads").split("\n")
    mine = first.removeprefix(own)
    if others or first != own + mine or mine == there or shlex.quote(mine) != mine or not all(
            _contains(repo, commit, old) for old in _refs(repo, first).values()):
        mine = "BRANCH"
    fetched, pushed = (_git(repo, "remote", "get-url", *way, remote)
                       for way in ((), ("--push", "--all")))
    return (
        "Who may push there looks at what is new, and pushes exactly that tested commit:\n\n    "
        + _typed("git", "diff", f"{onto}..{commit}") + "\n    "
        + _typed("git", "push", remote, f"{commit}:refs/heads/{there}")
        + "\n\nIf Git refuses the push, somebody was faster. Then type the same landing again.\n"
        f"If {onto} takes only pull requests, make one from a branch that has the landing. It "
        "brings all that git diff shows:\n\n    "
        + _typed("git", "push", remote, f"{commit}:refs/heads/{mine}") + "\n"
        + "\nTake a new name for BRANCH.\n" * (mine == "BRANCH")
        + f"\nNote: {remote} pushes to another address than it fetches from, or to more than one.\n"
        * (fetched != pushed))


def _program(authority: Path, merged: tuple[str, ...], name: str, *rest: str) -> str:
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
        if any(_git(authority, "ls-tree", "--name-only", commit, "--", "pyproject.toml",
                    "setup.py", "requirements.txt") for commit in merged):
            return name  # The new environment of the merge can have it.
        raise Unready(f"there is no program {name!r} here. Activate the environment that has "
                      "it, or add it to your project's packages, and type the same command again")
    if Path(found).stem.lower() == "uv":
        if rest[:1] != ("run",):  # It would work in the environment of the developer.
            raise Unready("after the --, start with uv run or with the program itself, as in: "
                          "-- uv run pytest -q")
        return os.path.abspath(found)  # The check does not have the environment it may be in.
    return found if os.path.dirname(name) else name


def _places() -> tuple[Path, Path, Path]:
    """The developer's folder, the Git folder of its repository, and our state for that."""
    repo = Path(_git(Path.cwd(), "rev-parse", "--show-toplevel"))
    # The worktrees of a repository share its branches, so they share the lane too.
    common = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    name = common.parent.name if common.name == ".git" else common.stem
    return repo, common, Path.home() / ".constructicon" / "land" / (
        f"{name[:24]}-{hashlib.sha256(str(common).encode()).hexdigest()[:8]}")


@dataclass(frozen=True)
class Entry:
    """One landing, or a process that waits for the lane, as --list and --page show it."""

    state: str
    commit: str
    began: datetime
    subject: str
    branches: tuple[str, ...]  # Those that are at this commit now.
    why: str = ""
    took: float | None = None  # Seconds, if the journal has its end.
    command: str = ""  # As it was typed, if it ran.
    target: str = ""
    spent: Mapping[str, float] = field(default_factory=dict)  # Seconds, by what they went to.


# It checks all its runs when it opens. There are two: of the landings, and of the crews.
_journal = functools.lru_cache(maxsize=2)(SqliteJournal)
_has = functools.lru_cache(maxsize=999)(_contains)  # For two commits, this never changes.


@functools.lru_cache(maxsize=16)
def _fixed(folder: Path, *argv: str, given: str = "", now: object = None) -> str:
    """What Git says for as long as ``now`` stays the same. A commit always does."""
    return _git(folder, *argv, given=given)


def _held(folder: Path, clean: bool = False) -> list[tuple[float, str]]:
    """The files that a living process holds, each with its time. A dead one has no lock."""
    held = []
    for path in folder.glob("*-*"):
        with contextlib.suppress(OSError):  # It can go at any moment.
            since = path.stat().st_mtime
            if claim := lock_file(path, create=False):
                with claim:
                    # POSIX allows unlink under the lock. A previous sweep may already
                    # have unlinked this inode before we acquired its lock.
                    if clean and os.name != "nt" and os.fstat(claim.fileno()).st_nlink:
                        path.unlink()
                if clean and os.name == "nt":  # An open handle prevents unlink on Windows.
                    path.unlink()
            else:
                held.append((since, path.name))
    return sorted(held)


def _waits(state: Path, clean: bool = False) -> list[tuple[float, str]]:
    """Since when each process waits for the lane, and with which commit."""
    return [(since, name.partition("-")[0]) for since, name in _held(state / "waiting", clean)]


@dataclass(frozen=True)
class Crew:
    """A crew at work on a branch, as --list and --page show it."""

    branch: str
    doing: str
    command: str
    began: datetime  # Of what it does now.

    @property
    def names(self) -> tuple[str, str]:  # Its own branch is its to change until it ends.
        return self.branch, f"{self.branch}-repair"


# By the name of the task that runs. A task that is not here shows its own name.
_DOING = {"fix/test": "writes or proves a test", "repair/mend": "repairs it",
          "repair/land": "is tested or waits"}


LOST = "The crews cannot be read: repair.db in the state folder is damaged."


def _crews(state: Path) -> tuple[list[Crew], str]:
    """The crews at work, or why they cannot be read. That must not hide the landings."""
    try:
        return _at_work(state), ""
    except (ConstructiconError, sqlite3.Error):
        return [], LOST


def _at_work(state: Path) -> list[Crew]:
    """A command with a crew holds the file of its run for as long as it lives. This changes
    nothing, and opens repair.db only when there is such a command."""
    crews = []
    for _, run in _held(state / "crews"):
        journal = _journal(state / "repair.db")
        inputs = journal.run_inputs(RunId(run))
        steps = [event for event in journal.events(RunId(run), limit=sys.maxsize)
                 if event.kind == "NodeStarted"] if inputs else []
        if not inputs or not steps or not (path := steps[-1].path):
            continue  # It starts.
        sealed = journal.run_manifest_hash(RunId(run))
        assert sealed
        manifest = parse_manifest_json(journal.load_manifest_json(sealed) or "")
        task = next(part.component for part in manifest.resolved_components
                    if part.scope == path.scope)
        doing = _DOING.get(task, task)
        if path.iterations:
            turn = path.iterations[-1]
            rounds = next(loop.max_iterations for loop in manifest.resolved_loops
                          if loop.scope == turn.loop)
            doing += f", round {turn.index + 1} of {rounds}"
        work = inputs["work"]
        crew = work["test" if task == "fix/test" else "crew"]
        crews.append(Crew(work["branch"], doing, _cut(_plain(crew), 100),
                          steps[-1].created_at.astimezone()))
    return crews


@dataclass(frozen=True)
class Repair:
    """A finished run with crews, as --page shows it."""

    branch: str
    began: datetime
    landed: bool
    took: float
    waited: float
    shifts: tuple[Mapping[str, Any], ...]  # As ``repair.Shift``, one for each crew that worked.
    test_first: bool = False
    complete: bool = True

    @property
    def used(self) -> str:
        """Where its time went, and its tokens."""
        if not self.shifts or not self.complete:
            return "Incomplete crew record. Attempts, tokens and cost unknown."
        crews, read, cached, wrote = (sum(shift[part] or 0 for shift in self.shifts)
                                      for part in ("seconds", "read", "cached", "wrote"))
        known = self.complete and all(shift["read"] is not None for shift in self.shifts)
        attempts = len(self.shifts) - int(self.test_first)
        cost, _, _ = _reported_cost([self], 1)
        parts = []
        for index, shift in enumerate(self.shifts, 1 - int(self.test_first)):
            label = f"repair {index}" if index else "test"
            amount = shift.get("reported_usd")
            parts.append(f"{label} " + ("unknown" if amount is None else f"${amount:,.6f}"))
        detail = f" ({', '.join(parts)})" if len(parts) > 1 else ""
        return (f"{_long(crews)} for {len(self.shifts)} crew{'s' * (len(self.shifts) != 1)}, "
                f"{_long(self.took - crews - self.waited)} for checks and coordination" + (
                    f", {_long(self.waited)} of waiting for other landings"
                    if self.waited >= 1 else "") + (
                    f". They read {read:,} tokens, {cached:,} of these from a cache, and wrote "
                    f"{wrote:,}" if known else ". Token total unknown") +
                f". Repair attempts: {attempts}. Crew-reported cost: {cost}{detail}")


def _reported_cost(runs: list[Repair], divisor: int) -> tuple[str, int, int]:
    """Only a complete set of crew reports supports a total or an average."""
    amounts = [shift.get("reported_usd") for run in runs for shift in run.shifts]
    known = [amount for amount in amounts if amount is not None]
    total = sum(known)
    complete = (len(known) == len(amounts) and total <= sys.float_info.max
                and all(run.complete and run.shifts for run in runs))
    cost = f"${total / divisor:,.6f}" if complete and divisor else "unknown"
    return cost, len(known), len(amounts)


def _repairs(state: Path, known: dict[str, Any]) -> list[Repair]:
    """Every run with crews that ended, the newest last. ``known`` keeps them."""
    if not (state / "repair.db").exists():
        return []
    journal = _journal(state / "repair.db")
    with journal.reading():
        for run in journal.run_records(limit=sys.maxsize):
            if run.run_id in known or run.status in (RunStatus.PENDING, RunStatus.RUNNING):
                continue
            work, ended = (journal.run_inputs(run.run_id) or {}).get("work", {}), run.created_at
            for event in journal.events(run.run_id, limit=sys.maxsize):
                ended = event.created_at
                if event.kind == "NodeCompleted" and event.path and (
                        done := journal.checkpoint(run.run_id, event.path)):
                    work = next((it.payload for it in done.outputs.values()
                                 if isinstance(it.payload, dict) and "branch" in it.payload), work)
            known[run.run_id] = Repair(
                work.get("branch", "(unknown)"), run.created_at.astimezone(),
                work.get("code") == 0 and run.status is RunStatus.SUCCEEDED,
                (ended - run.created_at).total_seconds(), work.get("waited", 0.0),
                tuple(work.get("shifts") or ()), bool(work.get("test")),
                run.status is RunStatus.SUCCEEDED,
            )
    return [each for each in known.values() if isinstance(each, Repair)]


def _long(seconds: float) -> str:
    whole = max(int(seconds), 0)
    return (f"{whole} s" if whole < 60 else f"{whole // 60} min" if whole < 3600 else
            f"{whole // 3600} h {whole % 3600 // 60} min")


def _entries(repo: Path, state: Path, known: dict[str, Any],
             ) -> tuple[list[Entry], dict[str, tuple[str, str]], float | None, dict[str, str]]:
    """Every landing, the newest last, then what waits for the lane. With them the words of
    _take, since when somebody has the lane, and the references. This changes nothing, except
    that ``known`` keeps what the journal says of finished runs."""
    looked, held, runs, found = time.time(), None, list[RunRecord](), list[dict[str, Any]]()
    if (state / "lane.lock").exists():
        if lane := lock_file(state / "lane.lock"):
            lane.close()
        else:
            held = (state / "lane.lock").stat().st_mtime

    def recorded(run: RunRecord) -> dict[str, Any]:
        """The inputs and outputs of a run by their names, when it ended, and why it failed."""
        if run.run_id in known:
            return cast(dict[str, Any], known[run.run_id])
        made = dict(journal.run_inputs(run.run_id) or {})
        made.pop("tags", None)  # They can be many.
        for event in journal.events(run.run_id, limit=sys.maxsize):
            made["ended"] = event.created_at
            if event.kind == "NodeFailed" and event.payload:
                made["failure"] = _short("the run", "failed", str(event.payload.get("error")))
            elif event.kind == "NodeCompleted" and event.path and (
                    done := journal.checkpoint(run.run_id, event.path)):
                made |= {name: output.payload for name, output in done.outputs.items()}
        if run.status not in (RunStatus.PENDING, RunStatus.RUNNING):
            known[run.run_id] = made
        return made

    if (state / "journal.db").exists():
        journal = _journal(state / "journal.db")
        with journal.reading():  # To prove the whole journal takes seconds, so do it once.
            runs = journal.run_records(limit=sys.maxsize)
            found = [recorded(run) for run in runs]
    begun = [run for run in runs if run.status in (RunStatus.PENDING, RunStatus.RUNNING)]
    # Only the lane says that somebody works, and since when. What began before that is dead.
    current = runs[-1] if runs and runs[-1].created_at.timestamp() >= (
        looked if held is None else held) else None
    waits = _waits(state)
    refs = _refs(repo, "refs/heads", "refs/remotes", "refs/constructicon")
    tested = _refs(state / "authority.git", "refs/heads", "refs/remotes") if runs else {}
    proofs = _proofs(repo)

    @functools.cache
    def squashed(target: str) -> Sequence[str]:
        """The landings that a branch got by their files. Those below such a one came with it."""
        line = _fixed(repo, "rev-list", "--first-parent", "--no-commit-header", "--format=%H %T",
                      refs[target]) if target in refs else ""

        def since(base: str) -> str:
            """What the branch got after the base of a landing, or of those that it waited with."""
            while base not in line and base in proofs:
                base = proofs[base][4]
            return line.partition(base)[0] if base in line else ""

        like = [commit for commit, (onto, _, _, tree, base, _) in proofs.items()
                if onto == target and tree in since(base)]
        return like and _fixed(repo, "rev-list", "--merges", "--stdin", given="\n".join(like))

    def where(target: str, commit: str, gone: str = "landed, dropped") -> str:
        branch, tip = short_name(target), refs.get(target)
        if tip and commit in _fixed(repo, "rev-list", "--merges", tip):
            return f"landed, in {branch}"
        if commit in squashed(target):
            return f"landed, in {branch} by its files"
        for folder, at, said in (
                (repo, refs.get(f"refs/constructicon/{branch}"), f"landed, waits for {branch}"),
                (state / "authority.git", tested.get(target), "interrupted")):  # Not delivered.
            if at and commit in _fixed(folder, "rev-list", "--merges", at):
                return said
        return gone

    subjects = dict(line.partition(" ")[::2] for line in _fixed(
        repo, "rev-list", "--no-walk", "--ignore-missing", "--no-commit-header",
        "--format=%H %s", "--stdin", given="\n".join((
            *(str(made["candidate"]) for made in found), *(commit for _, commit in waits),
            *(candidate for *_, candidate in proofs.values()))),
        ).split("\n"))

    def entry(verdict: str, commit: str, began: datetime, **more: Any) -> Entry:
        return Entry(verdict, commit, began.astimezone(), subjects.get(commit, ""), tuple(
            ref.removeprefix("refs/heads/") for ref, at in refs.items()
            if at == commit and ref.startswith("refs/heads/")), **more)

    entries, landed = [], dict[str, str]()  # What landed, and on which target.
    for run, made in zip(runs, found, strict=True):
        verdict, why, command, target = "nothing decided", made.get("failure", ""), "", ""
        spent: dict[str, float] = {}
        if run in begun:
            verdict = "interrupted"
        elif "landing" in made:
            landing = Landing.model_validate(made["landing"])
            bad = [check for check in landing.checks if check[1] != "passed"]
            why = "".join(_short(*check) for check in (bad or landing.checks)[:1])
            spent = next((json.loads(it[2]) for it in landing.checks[1:] if it[0] == "time"), {})
            target = (made["evaluation"]["subject"] or {}).get("target_ref", "")
            command = "".join(name for name, *_ in landing.checks[:1] if name not in (
                "already-integrated", "merge-conflict", "packages", "install"))
            if landing.commit:
                landed[landing.commit] = target
                verdict = where(target, landing.commit)
            elif bad and not landing.undecided:
                verdict = "refused"
            elif not bad and landing.outcome == "already landed":
                verdict = landing.outcome
        if run is current and verdict == "interrupted":
            verdict = "running"
        entries.append(entry(
            verdict, str(made["candidate"]), run.created_at, why=why, command=command,
            target=target, spent=spent, took=None if run in begun else (
                made["ended"] - run.created_at).total_seconds()))
    # In a new clone only the proofs know what landed. Nobody dropped what is not there yet.
    for commit, (target, at, why, *_, candidate) in proofs.items():
        if commit not in landed:
            entries.append(entry(
                where(target, commit, f"landed, not in {short_name(target)}"), candidate,
                datetime.fromtimestamp(int(at)), why=why, target=target))
            if tested:  # Only here are the doubts known.
                landed[commit] = target
    entries.sort(key=lambda each: each.began)
    entries += [entry("waiting", commit, datetime.fromtimestamp(since))
                for since, commit in waits]
    authority = state / "authority.git"
    return entries, {
        branch: _take(repo, authority, landed[commit], commit)
        for ref, commit in refs.items()
        if (branch := ref.removeprefix("refs/constructicon/")) != ref
        and landed.get(commit) in refs and short_name(landed[commit]) == branch}, held, refs


def _lines(entries: list[Entry]) -> Iterator[str]:
    wide = max((len(entry.state) for entry in entries), default=0)
    for entry in entries:
        names = _cut(", ".join(entry.branches), 30)
        yield (f"{entry.began:%d %b %H:%M}  {entry.state:<{wide}}  {entry.commit[:12]} "
               f"{f'({names}) ' if names else ''}{entry.subject}")
        if entry.why:
            yield f"{'':14}{entry.why}"


def _tested(repo: Path, target: str, tip: str, proofs: Mapping[str, tuple[str, ...]],
            waits: bool) -> None:
    """Say what was tested of each commit that a branch got since the first one with files that
    were, and of a tested one with which command: a proof can be of a lint alone."""
    trees = {proof[3] for proof in proofs.values()}

    def row(tree: str, commit: str, subject: str) -> tuple[str, str, str]:
        if commit in proofs:
            return "tested", commit, proofs[commit][2]
        return "same files" if tree in trees else "no proof", commit, subject

    rows = [row(*line.split(" ", 2)) for line in _git(
        repo, "rev-list", "--first-parent", "--reverse", "--no-commit-header",
        "--format=%T %H %s", tip).split("\n")]
    rows = [*itertools.dropwhile(lambda row: row[0] == "no proof", rows)]
    name, fetched = short_name(target), ", as last fetched" * target.startswith(REMOTE)
    if not rows:
        if not waits:
            print(f"\n{name} is {tip[:12]}{fetched}. No proof here names it, or a commit with the "
                  "same files.")
        return
    count = Counter(said for said, *_ in rows)
    print(f"\n{name}{fetched}: {len(rows)} commit{'s' * (len(rows) != 1)} since the first one with "
          f"tested files. Tested exactly: {count['tested']}. Only the files of a tested one: "
          f"{count['same files']}. No proof: {count['no proof']}.")
    if len(rows) > NEWEST:
        print(f"    {len(rows) - NEWEST} older, and then:")
    for said, commit, what in rows[-NEWEST:]:
        _row(f"    {commit[:12]}  {said:<10}  {what}")


def _list() -> int:
    """Show every landing of this repository, the newest last. This changes nothing."""
    repo, _, state = _places()
    (entries, takes, _, refs), proofs = _entries(repo, state, {}), _proofs(repo)
    if not entries:
        print("Nothing has landed here.")
    for line in _lines(entries):
        _row(line)
    for target in sorted({proof[0] for proof in proofs.values()} & refs.keys()):
        _tested(repo, target, refs[target], proofs, bool(takes.get(short_name(target), ("",))[0]))
    print("".join(text for _, text in takes.values()), end="")
    crews, lost = _crews(state)
    if (takes or proofs) and (crews or lost):
        print()
    for crew in crews:
        _row(f"{crew.began:%d %b %H:%M}  A crew works on {_cut(crew.branch, 30)}: {crew.doing}")
        _row(f"{'':14}for {_long(time.time() - crew.began.timestamp())}: {crew.command}")
    if lost:
        _row(lost)
    return 0


WAITS = "Waiting for another landing in this repository."


def _run(branch: str | None, onto: str, check: tuple[str, ...], why: bool = False) -> int:
    """Land the branch, or only look ``why`` it fails. Without one, drop what waits."""
    repo, common, state = _places()
    state.mkdir(parents=True, exist_ok=True)
    _waits(state, clean=True)
    lane, mine, claim = lock_file(state / "lane.lock"), state / "waiting", None
    if lane is None:
        print(WAITS, flush=True)
        mine.mkdir(exist_ok=True)
        mine /= f"{_commit(repo, branch) if branch else ''}-{os.getpid()}"
    while lane is None:
        # A reader can have its lock for a moment, or another command can take the file away.
        if branch and (claim is None or not mine.exists()):
            claim = lock_file(mine)
        time.sleep(0.5)
        lane = lock_file(state / "lane.lock")
    if claim:
        claim.close()
    with lane:
        os.utime(state / "lane.lock")  # So that --list knows which run is not dead.
        target, base = _base(repo, onto)
        if branch is None:
            _prepare(state, common, target, base, base, drop=True)
            return 0
        candidate = _commit(repo, branch)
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
        # Conda starts every terminal in "base", which says nothing about this project. Uv needs
        # no environment of the developer, because it makes the merge's own.
        if not (by_uv(check) or os.environ.get("VIRTUAL_ENV") or (os.environ.get("CONDA_PREFIX")
                and os.environ.get("CONDA_DEFAULT_ENV") != "base")):
            own = repo / ".venv"
            programs = own / ("Scripts" if os.name == "nt" else "bin")
            # One that WSL made has nothing that Windows can start, and the reverse.
            if (own / "pyvenv.cfg").is_file() and (
                    programs / ("python.exe" if os.name == "nt" else "python")).is_file():
                os.environ["VIRTUAL_ENV"] = str(own)
                os.environ["PATH"] = os.pathsep.join(
                    (str(programs), os.environ.get("PATH", os.defpath)))
                print(f"No environment is active, so this looks at {own}.")
        # Without the option, a look at the state may rewrite the developer's index.
        if _git(repo, "--no-optional-locks", "status", "--porcelain", "--untracked-files=no"):
            print("Your uncommitted changes are not part of this check.")
        upstream, _, apart = _git(repo, "for-each-ref", "--format=%(upstream) %(upstream:track)",
                                  target).partition(" ")
        if upstream.startswith(REMOTE) and (behind := re.search(r"behind (\d+)", apart)):
            print(f"{onto} is {behind[1]} commit{'s' * (behind[1] != '1')} behind "
                  f"{short_name(upstream)}, as last fetched. To land on what that has now, use "
                  f"--onto {short_name(upstream)}.")
        now = f", which is {base[:12]} now" * target.startswith(REMOTE)
        print(f"Checking the merge of {branch} ({candidate[:12]}) into {onto}{now}. First this "
              "checks out the merge, which can take a minute. Then your command runs there, as "
              "you, with no sandbox. Its output comes at the end.", flush=True)
        authority = state / "authority.git"
        tags = _tags(common)
        tip = _prepare(state, common, target, base, candidate, tags, why=why)
        command = CheckSpec(  # Its name is what was typed. People read it in every answer.
            _typed(*check), (_program(authority, (candidate, tip, base), *check), *check[1:]),
            CHECK_TIMEOUT_S)

        def land(commit: str) -> Landing:
            with _place(state) as place:
                return asyncio.run(_land(
                    state, authority, target, commit, tags, command, place))

        if not _contains(authority, tip, base):
            if why:
                raise Unready(f"{onto} has new commits, and {tip[:12]}, which landed earlier, does "
                              "not have them. Type the same command without --why first. It checks "
                              "the two together")
            print(f"{onto} has new commits, and {tip[:12]}, which landed earlier, does not have "
                  "them. Checking the two together first.", flush=True)
            both = land(base)
            if both.undecided:
                return _report(repo, authority, target, both, "")
            if both.commit is None:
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
            _doubt(authority, target, command.name, tip, True)
            print(f"They pass together, as {tip[:12]}. The merge contains both.", flush=True)
        elif tip != base:
            print(f"{tip[:12]} landed earlier and is not in {onto} yet, so the merge contains it "
                  "too.", flush=True)
        # A branch can have merged a landing, and somebody took that back since.
        if gone := [f"{landing}^2" for landing in _landed(authority, target, candidate, tip)
                    if not _contains(authority, tip, f"{landing}^2")]:
            raise Unready(
                f"{branch} has work that landed and was dropped, or taken out of {onto}. It would "
                "bring this back:\n" + _git(
                    authority, "log", "--no-walk", "--format=    %h %s", *gone)
                + f"\nTo have that too, land it first. If not, take it out of {branch}.")

        def advice() -> str:
            # Only refusal advice needs to know whether the branch is the whole merge.
            tree = _git(authority, "merge-tree", "--write-tree", tip, candidate, no="")
            if tree == _git(authority, "rev-parse", f"{candidate}^{{tree}}"):
                return ""
            source = onto if tip == base else f"{tip} ({onto} and what landed on it)"
            return f"merge {source} into {branch}, "

        if why:
            merge = advice()
            journal = SqliteJournal(state / "journal.db")  # Only one at a time may make it.
            lane.close()
            with _room(state) as place:
                return _why(git_world(
                    journal=journal, repo_path=authority, workspaces_root=place,
                    target_ref=target, checks=(command,), checkout=True,
                ), onto, branch, base, GitSha(tip), GitSha(candidate), tags, merge)
        landing = land(candidate)
        if landing.commit or (landing.outcome == "already landed" and not landing.undecided):
            _doubt(authority, target, command.name, landing.commit or tip, bool(landing.commit))
        merge = advice() if landing.commit is None and not landing.undecided else ""
        return _report(repo, authority, target, landing, merge)


def _interrupt(number: int, _: object) -> None:
    # The handler of asyncio would wait for the check to end and then cancel the run.
    if number != signal.SIGINT:  # Some send it twice, and the second would stop the cleaning up.
        signal.signal(number, signal.SIG_IGN)
    raise KeyboardInterrupt(number)


def main() -> None:
    # A Git alias or hook sets these, and each would name the developer's repository.
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                 "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE",
                 "GIT_PREFIX"):
        os.environ.pop(name, None)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError):
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(
        prog="constructicon-land", allow_abbrev=False,
        usage="constructicon-land BRANCH [--why | --repair CREW [--focus CHECK]] "
        "[--onto main] -- COMMAND ...\n"
        "       constructicon-land BRANCH --fix REPORT --test CREW --repair CREW [--onto main] "
        "-- COMMAND ...\n"
        "       constructicon-land --drop [--onto main]\n"
        "       constructicon-land --list\n"
        "       constructicon-land --page FILE",
        description="Land a branch only if the exact merge passes your tests.",
        epilog="The command runs as you, with no sandbox. Exit codes: 0 landed, 1 refused, "
               "2 nothing decided. With --why: 0 the merge passes now, 1 a change is named, or "
               "the branch fails alone, 2 nothing is proven.")
    parser.add_argument("branch", nargs="?")
    parser.add_argument("--onto", help="the branch to land on (default: main), here or of a "
                        "remote, such as origin/main")
    parser.add_argument("--why", action="store_true",
                        help="land nothing, and look for the change that the branch fails with")
    parser.add_argument("--repair", metavar="CREW",
                        help="when the branch is refused, let this command line of an agent repair "
                             "it, and land BRANCH-repair")
    parser.add_argument("--focus", metavar="CHECK",
                        help="try this quick check before the first repair's full check")
    parser.add_argument("--fix", metavar="REPORT",
                        help="make the new BRANCH from this text file about a fault, with a test "
                             "that shows it, and let the crew of --repair repair the program")
    parser.add_argument("--test", metavar="CREW", help="the agent that writes the test for --fix")
    parser.add_argument("--drop", action="store_true",
                        help="give up the landings that the --onto branch does not have yet")
    parser.add_argument("--list", action="store_true",
                        help="show every landing of this repository, and where it is now")
    parser.add_argument("--page", metavar="FILE", type=Path,
                        help="write a web page about all branches, again and again until Ctrl+C")
    argv = sys.argv[1:]
    mark = argv.index("--") if "--" in argv else len(argv)
    options, more = parser.parse_known_args(argv[:mark])
    check = tuple(argv[mark + 1:])
    if more and check:
        parser.error(f"unknown: {' '.join(more)}")
    check = check or tuple(more)  # "poetry run" takes the -- away.
    if options.focus is not None:
        try:
            diagnostic = shlex.split(options.focus)
        except ValueError as exc:
            parser.error(f"--focus: {exc}")
        if not options.repair or not diagnostic or not diagnostic[0]:
            parser.error("--focus needs a diagnostic command and --repair")
    crews = options.test, options.repair
    if (options.fix, options.test) != (None, None) and (
            None in (options.fix, *crews) or not all(map(str.strip, crews))):
        parser.error("--fix takes a file about a fault, and needs both --test and --repair, each "
                     "with the command line of an agent")
    if options.repair is not None and (
            options.why or options.drop or options.list or options.page
            or not options.repair.strip()):
        parser.error("--repair takes the command line of an agent, and goes only with --onto, or "
                     "with --fix and --test")
    if options.drop and (options.branch or check or options.why):
        parser.error("--drop takes no branch and no command")
    if (options.list or options.page) and (
            options.drop or options.onto is not None or options.branch or check or options.why
            or (options.list and options.page)):
        parser.error("--page takes a file and nothing else" if options.page else
                     "--list takes nothing else. It shows every landing of this repository")
    if not (options.drop or options.list or options.page) and not (options.branch and check):
        parser.error("say which branch, and how to test the merge, for example: "
                     "my-branch -- python -m pytest -q")
    signal.signal(signal.SIGINT, _interrupt)
    onto = "main" if options.onto is None else options.onto
    try:
        if options.page:
            from constructicon.api.land_page import watch
            watch(options.page)
            sys.exit(0)
        if options.fix is not None:
            from constructicon.api import fix
            sys.exit(fix.run(
                options.branch, onto, check, options.repair, options.fix, options.test,
                focus=options.focus or ""))
        if options.repair is not None:
            from constructicon.api import repair  # It needs this module.
            sys.exit(repair.run(options.branch, onto, check, options.repair,
                                focus=options.focus or ""))
        sys.exit(_list() if options.list else _run(options.branch, onto, check, options.why))
    except (Unready, ContractViolation, AdmissionError, OSError) as exc:
        sys.stdout.flush()  # In a log, the reason comes before the advice.
        print(f"constructicon-land: {exc}", file=sys.stderr)
        sys.exit(2)
    except Exception:  # Python would exit with 1, which means that a check refused.
        traceback.print_exc()
        sys.exit(2)
    except KeyboardInterrupt:
        print("\nInterrupted. To check again, type the same command again.", file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    # Run as the importable module, never as ``__main__``: the graph names its steps by it.
    from constructicon.api import land

    land.main()
