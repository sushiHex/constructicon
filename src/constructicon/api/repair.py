"""``constructicon-land BRANCH --repair CREW``: an agent repairs a refused branch, and it lands.

The recipe is a graph that is the same for every crew, so ``repair.db`` can compare two of them.
A repair is tested as any branch is. It must not change what decides whether a merge passes, so a
person looks at every change of a file that is not program code by its name.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path, PurePosixPath
from typing import Annotated

from pydantic import BaseModel

from constructicon.api import land
from constructicon.api.system import Constructicon
from constructicon.core.address import GitSha, NodeId
from constructicon.core.graph import Graph, GraphNode
from constructicon.core.manifest import CONTINUE_TYPE
from constructicon.core.run import RunStatus
from constructicon.runtime.context import NodeContext
from constructicon.sdk import flow, loop, port_type, task
from constructicon.substrate.gates.runner import _bounded, _text, with_suppress_kill
from constructicon.substrate.git import authority as git
from constructicon.substrate.git.checkout import Checkout, check_out
from constructicon.substrate.journal.sqlite import SqliteJournal

CREW_TIMEOUT_S = 1800.0  # The README names it.
ROUNDS = 2
RULES = """\
This folder has the merge of a branch that was refused, because the command below failed on it.
Repair the cause here, by changing files. The smallest right change is the best one. You need not
commit. Your change is tested with the same command. The advice below to go on is not for you.
`git diff {onto}...HEAD` shows what the branch changed. A repair of the program lands when it
passes. When you change a test or a setting, a person looks at it first, so do that only when the
test itself is wrong. When you are done, say in two sentences what was wrong and what you changed.

"""
PROGRAM = re.compile(
    r"(?i)\.(py|[cm]?[jt]sx?|go|rs|java|kt|cc?|cpp|cxx|hh?|hpp|hxx|cs|rb|php|swift|scala)")
# A part of a path that looks like a test or a setting. The first words count in foo_test, FooTest
# and fooTest, the last ones only alone, because of names such as ToolTip. "Latest" is none.
JUDGE = re.compile(
    r"^\.|^Package\.swift$|[a-z](IT|E2E)\.|((?<![A-Za-z])|(?=[A-Z][a-z]))(?i:"
    r"[a-z]*tests|(py|unit|doc|run|self|smoke)?test(?!imon)[a-z]*|conftest|r?specs?|fixtures?|"
    r"mocks?|stubs?|fakes?|setup|teardown)(?![a-z])|(?<![A-Za-z])(?i:e2e|scripts?|tools?|ci|build|"
    r"conf|configs?|settings?|(nox|gulp|grunt|fab|mage|jake)file|(site|user)customize|cypress|"
    r"playwright)(?![A-Za-z])")


class Work(BaseModel, frozen=True):
    """What goes around: the task, the refused commit, and what was decided about it."""

    repo: str
    state: str
    branch: str
    onto: str
    check: tuple[str, ...]
    crew: str
    commit: str  # The branch as it was refused, or the last repair of it.
    refusal: str = ""
    seconds: float = 0.0
    printed: str = ""
    code: int | None = None  # The exit code, when nothing more is to do.

    @property
    def name(self) -> str:
        return f"{self.branch}-repair"

    @property
    def landing(self) -> str:
        """How a person lands the repair."""
        onto = () if self.onto == "main" else ("--onto", self.onto)
        argv = ["constructicon-land", self.name, *onto, "--", *self.check]
        return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)

    def land(self, what: str) -> tuple[int, str]:
        """Type the ordinary command. Its tests see the environment, so that is as it was."""
        process = subprocess.Popen(
            [sys.executable, "-P", "-m", "constructicon.api.land", what, "--onto", self.onto, "--",
             *self.check], stdout=subprocess.PIPE)
        said = ""
        try:
            for line in process.stdout or ():
                text = _text(line)
                if what != self.branch:  # It has the commit, and people want the name.
                    text = text.replace(what, self.name).replace(
                        "type the same command again.", f"type: {self.landing}")
                print(text, end="", flush=True)
                said += text
            return process.wait(), said
        except BaseException:  # In a terminal, Ctrl+C reached it too, and it stops its command.
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(5)
            if os.name == "nt":
                with_suppress_kill(process.pid)
            else:
                process.send_signal(signal.SIGINT)
            process.wait()
            raise


@task("repair/mend", output="mended")
async def mend(
    work: Annotated[Work, port_type("repair/Work")], ctx: NodeContext,
) -> Annotated[Work, port_type("repair/Mended")]:
    """Let the crew repair the refused merge. What it did becomes a commit on the refused one."""

    def no(why: str) -> Work:
        # An agent does what the last line says, and the landing has said it.
        print(f"\nNo repair: {why}.\n{work.refusal.strip().splitlines()[-1]}")
        return work.model_copy(update={"code": 1})

    with _room(Path(work.state)) as place:
        authority = git.GitAuthority(Path(work.state, "authority.git"), place)
        prepared = authority.prepare_merge(GitSha(work.commit), f"refs/heads/{work.onto}")
        if not isinstance(prepared, git.PreparedMerge):
            return no("two changes of the same lines need somebody who knows both" if isinstance(
                prepared, git.MergeConflict) else
                f"{work.branch} landed before, so this would change {work.onto} itself")
        merge, base = prepared.subject.merge_commit, prepared.subject.expected_base
        checkout = check_out(authority, merge, work.onto, base, tags="")
        with checkout.claim:
            work, why = _crew(work, checkout)
            if why:
                return no(why)
            tree = checkout.tree()
        if tree == prepared.subject.tested_tree:
            return no("the crew changed nothing")
        commit, looks = _on_top(authority, work, merge, base, tree)
        names = authority._run("diff-tree", "-r", "--name-only", "-z", merge, tree).stdout
        looks += _judges(names.split("\0")[:-1], work.check)
        repo, ref = Path(work.repo), f"refs/heads/{work.name}"
        land._git(repo, "-c", "protocol.version=2", "fetch", "-q", "--no-tags",
                  "--no-write-fetch-head", authority.repository_id, commit)
        if folder := land._git(repo, "for-each-ref", "--format=%(worktreepath)", ref):
            raise land.Unready(f"{folder} uses {work.name}, so that is not the new repair {commit}")
        first = ctx.path.iterations[-1].index == 0
        land._git(repo, "update-ref", ref, commit, "0" * len(commit) if first else work.commit)
        # For a merge, too, this shows only what the crew did.
        lines = authority._run(
            "show", "--remerge-diff", "--format=", commit).stdout.strip().splitlines()
    about = ["It did not land. A person looks at it first:", *looks] if looks else ["It changes:"]
    print(f"\nThe repair is in {work.name}. " + "\n    ".join(about), "", *lines[:200], sep="\n")
    if len(lines) > 200:
        print(f"That was the beginning. To see all: git show --remerge-diff {work.name}")
    print("\nAn agent stops here and tells a person. Only a person who has looked at this change "
          f"and wants it types: {work.landing}" if looks else "", flush=True)
    return work.model_copy(update={"commit": commit, "code": 1 if looks else None})


@task("repair/land", outputs={
    "work": Annotated[Work, port_type("repair/Work")],
    "again": Annotated[bool, port_type(CONTINUE_TYPE)]})
async def judge(
    mended: Annotated[Work, port_type("repair/Mended")], ctx: NodeContext,
) -> Mapping[str, object]:
    """Land the repair as any other branch. When it is refused, say whether a crew tries again."""
    if mended.code is not None:
        return {"work": mended, "again": False}
    code, said = mended.land(mended.commit)
    # A loop that ends while it wants to go on has no output.
    again = code == 1 and ctx.path.iterations[-1].index + 1 < ROUNDS
    if code == 0:
        print(f"\n{mended.name} is {mended.branch} with the repair. To go on with {mended.branch}, "
              f"type in its folder:\n\n    git merge --ff-only {mended.name}")
    elif code != 1:
        print(f"\nNothing was decided about {mended.name}. To test it, type: {mended.landing}")
    elif not again:
        print(f"\nThe repair in {mended.name} was refused too.\n{said.strip().splitlines()[-1]}")
    return {"work": mended.model_copy(update={"refusal": said, "code": None if again else code}),
            "again": again}


@contextlib.contextmanager
def _room(state: Path) -> Iterator[Path]:
    """A folder of its own for each crew at work, so that it can go away as a whole."""
    for number in itertools.count(1):
        if held := git.lock_file(state / f"repair-{number}.lock"):
            name = f"{state.name}-repair" + f"-{number}" * (number > 1)
            with held, land._place(state.with_name(name)) as place:
                yield place
            return


def _crew(work: Work, checkout: Checkout) -> tuple[Work, str]:
    """Run the crew in the checkout, and say why that gave no repair, if it did not."""
    print(f"\nThe crew repairs the merge now, as you, with no sandbox, for at most "
          f"{CREW_TIMEOUT_S / 60:g} minutes: {work.crew}", flush=True)
    # Files, because a process that the crew leaves can keep a pipe open.
    with tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as out:
        given.write((RULES.format(onto=work.onto) + work.refusal).encode("utf-8", "replace"))
        given.seek(0)
        began = time.monotonic()
        process = subprocess.Popen(
            work.crew, shell=True, cwd=checkout.path, stdin=given, stdout=out,
            stderr=subprocess.STDOUT, start_new_session=True,  # The whole process tree is ours.
            pass_fds=() if os.name == "nt" else (checkout.claim.fileno(),))
        try:  # Windows can interrupt a sleep, and not a wait for a process.
            while (code := process.poll()) is None and time.monotonic() - began < CREW_TIMEOUT_S:
                time.sleep(0.1)
        finally:
            if process.poll() is None:
                with_suppress_kill(process.pid)
                process.wait()
        seconds = time.monotonic() - began
        out.seek(0)
        printed = _bounded(_text(out.read()))
    lines = [line for line in printed.splitlines() if line.strip()][-15:] or ["(nothing)"]
    print(f"The crew worked for {seconds:.0f} s. Its last lines:", *lines, sep="\n    ", flush=True)
    return work.model_copy(update={"seconds": seconds, "printed": printed}), (
        f"the crew was stopped after {CREW_TIMEOUT_S / 60:g} minutes" if code is None else
        f"the crew ended with exit code {code}" if code else "")


def _on_top(authority: git.GitAuthority, work: Work, merge: GitSha, base: GitSha,
            tree: GitSha) -> tuple[GitSha, list[str]]:
    """The crew's change as one commit on the refused one, without what the merge had from others:
    a landing that somebody drops meanwhile must not come back with the repair. When that is not
    the same change, the commit has the base too, and a person looks at it."""

    def commit(tree: str, *parents: str) -> GitSha:
        return GitSha(authority._run(
            "commit-tree", tree, *(word for parent in parents for word in ("-p", parent)),
            input_text=f"Repair {work.branch}\n\nconstructicon-land refused {work.commit}.",
        ).stdout.strip())

    def merged(ours: str, theirs: str, *options: str) -> str:
        done = authority._run(*options, "merge-tree", "--write-tree", ours, theirs, check=False)
        return "" if done.returncode else done.stdout.split("\n")[0]

    # Git 2.38 takes the tree that both began with only as their common parent.
    common = commit(f"{merge}^{{tree}}")
    alone = merged(commit(f"{work.commit}^{{tree}}", common), commit(tree, common),
                   "-c", f"attr.tree={work.commit}")
    if alone and merged(base, repair := commit(alone, work.commit)) == tree:
        return repair, []
    return commit(tree, work.commit, base), [
        f"the crew changed what others wrote, so {work.name} contains their changes too"]


def _judges(changed: Iterable[str], check: tuple[str, ...]) -> Iterator[str]:
    """The changed files that can decide whether a merge passes, as far as names can tell."""
    words = {word.lower() for word in re.findall(r"\w[\w-]*", " ".join(check))}
    for path in map(PurePosixPath, sorted(changed)):
        module = path.parent.name if path.stem in ("__main__", "__init__") else path.stem
        if why := ("is not program code" if not PROGRAM.fullmatch(path.suffix) else
                   "looks like a test or a setting" if any(map(JUDGE.search, path.parts)) else
                   "is named by your command" if {*module.lower().split(".")} <= words else ""):
            yield f"{path} {why}"


def recipe(system: Constructicon) -> Graph:
    """The same graph for every crew, branch and repository."""
    steps = [step.ref(version=str(system._register(step))) for step in (mend, judge)]
    inputs, outputs = mend.definition.inputs, judge.definition.outputs
    once = flow("repair/round", *steps, inputs=inputs, outputs=outputs).definition.body
    assert isinstance(once, Graph)
    rounds = loop(once, feedback={"work": "work"}, continue_from="again", max_iterations=ROUNDS)
    return Graph(name="repair/branch", nodes=(GraphNode(id=NodeId("rounds"), body=rounds),),
                 inputs=inputs, outputs=outputs[:1])


def run(branch: str, onto: str, check: tuple[str, ...], crew: str) -> int:
    """Land the branch. When it is refused, let the crew repair it, and land the repair."""
    repo, _, state = land._places()
    ref = f"refs/heads/{branch}"
    refs = dict(line.split() for line in land._git(
        repo, "for-each-ref", "--format=%(refname) %(objectname)", ref, f"{ref}-repair",
    ).splitlines())
    if ref not in refs:
        raise land.Unready(f"there is no branch {branch!r}, and --repair needs the name of one")
    if taken := [name.removeprefix("refs/heads/") for name in refs if name != ref]:
        raise land.Unready(f"the repair needs the name {branch}-repair, and it is taken. If nobody "
                           f"needs what is there, type: git branch -D {' '.join(taken)}")
    work = Work(repo=str(repo), state=str(state), branch=branch, onto=onto, check=check, crew=crew,
                commit=refs[ref])
    code, said = work.land(branch)
    if code != 1:
        return code
    system = Constructicon(journal=SqliteJournal(state / "repair.db"))
    result = asyncio.run(system._start_direct(recipe(system), {
        "work": work.model_copy(update={"refusal": said}).model_dump(mode="json")}))
    if result.status is not RunStatus.SUCCEEDED:
        raise land.Unready(f"{result.run_id}: {'; '.join(result.failures.values())}")
    decided = Work.model_validate(result.outputs["work"]).code
    return 2 if decided is None else decided
