"""``constructicon-land BRANCH --repair CREW``: an agent repairs a refused branch, and it lands.

The recipe is a graph that is the same for every crew, so ``repair.db`` can compare two of them.
A repair is tested as any branch is. It must not change what decides whether a merge passes, so a
person looks at every change of a file that is not program code by its name, or of a test in one.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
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
from constructicon.substrate.git.checkout import Checkout, _git, check_out
from constructicon.substrate.journal.sqlite import SqliteJournal

CREW_TIMEOUT_S = 1800.0  # The README names it.
ROUNDS = 2
RULES = """\
This folder has the merge of a branch that was refused, because the command below failed on it.
Repair the cause here, by changing files. The smallest right change is the best one. You need not
commit. Your change is tested with the same command. The advice below to go on is not for you.
`git diff {onto}...HEAD` shows what the branch changed. A repair of the program lands if it passes.
When the cause is in something else, such as a test, a setting or a document, repair it there, and a
person looks at it first. Do not change the program to please a wrong test, and change nothing that
this repair does not need. At the end, say in two sentences what was wrong and what you changed.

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
# Git shows a change with the whole block that it is in, such as a function or a module of tests.
BLOCK = "diff-tree", "-p", "-a", "-W", "-U0"
# A changed line that checks something, or any line of the block that says it is a test. The last
# line can be an attribute of the next block. Ordinary programs call .test( and .expect( too.
TESTED = re.compile(
    r"(?m)^[-+].*((?i:assert)|(?<![\w.])expect\(|\bpytest\b)|^[-+ ](assert|expect\()|"
    r"^[-+ ][ \t]*((describe|it|test|TEST\w*)(\.\w+)*\s*[(\"'`]|[^\w\n]*>>>|"
    r"(async )?def test[_A-Z]|#\[([\w:]*test|cfg\(test|should_panic|ignore).*\n[-+ ]|"
    r"[\[@](\w*Test|Fact|Theory)\b|func .*\btesting\.[TBF]\b)")
# How a landing speaks of itself, at the end of a line.
SAME = re.compile(r"(?i)(type|with) the same command( with --why after the branch)?( again)?\.?$")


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

    def typed(self, name: str, *options: str) -> str:
        """How a person lands a branch, with no crew."""
        onto = () if self.onto == "main" else ("--onto", self.onto)
        return land._typed("constructicon-land", name, *options, *onto, "--", *self.check)

    def land(self, name: str) -> tuple[int, str]:
        """Type the ordinary command. Its tests see the environment, so that is as it was."""
        process = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-P", "-m", "constructicon.api.land", self.commit,
             "--onto", self.onto, "--", *self.check],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        said = ""
        try:
            for line in process.stdout or ():
                # The name can be of a new commit soon, and people want to read it. The same
                # command would have a crew.
                text = SAME.sub(lambda same: f"{same[1]}: " + self.typed(
                    name, *["--why"] * bool(same[2])), _text(line).replace(self.commit, name))
                print(text, end="", flush=True)
                said += text
            code = process.wait()
        except BaseException:
            if os.name == "nt":  # There, Ctrl+C reached it too, and it stops its command.
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.communicate(timeout=5)
                with_suppress_kill(process.pid)
            else:
                process.send_signal(signal.SIGINT)
            process.communicate()  # It may have more to say than a pipe holds.
            raise
        if code not in (0, 2) and (code != 1 or "\nTo go on, " not in said):
            print(f"\nThe landing died with exit code {code}. Nothing was decided.")
            code = 2
        return code, said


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
        # Without those that are newer than the check: the authority does not have them.
        tags = re.sub(r"(?m)^\w+ missing\n", "", authority._run(
            "cat-file", "--batch-check=%(objectname) %(rest)",
            input_text=land._tags(Path(work.repo))).stdout)
        checkout = check_out(authority, merge, work.onto, base, tags)
        with checkout.claim:
            work, why = _crew(work, checkout)
            if why:
                return no(why)
            tree = checkout.tree()
        if tree == prepared.subject.tested_tree:
            return no("the crew changed nothing")
        commit, looks = _on_top(authority, work, merge, base, tree)
        names = authority._run("diff-tree", "-r", "--name-only", "-z", merge, tree).stdout
        looks += _judges(names.split("\0")[:-1], work.check, lambda name: authority._run(
            *BLOCK, merge, tree, "--", f":(literal){name}").stdout)
        repo, ref = Path(work.repo), f"refs/heads/{work.name}"
        land._git(repo, "-c", "protocol.version=2", "fetch", "-q", "--no-tags",
                  "--no-write-fetch-head", authority.repository_id, commit)
        if folder := land._git(repo, "for-each-ref", "--format=%(worktreepath)", ref):
            raise land.Unready(f"{folder} uses {work.name}, so that is not the new repair {commit}")
        # For a merge, too, this shows only what the crew did.
        lines = authority._run(
            "show", "--remerge-diff", "--format=", commit).stdout.strip().splitlines()
        first = ctx.path.iterations[-1].index == 0
        land._git(repo, "update-ref", ref, commit, "0" * len(commit) if first else work.commit)
    about = ["It did not land. A person looks at it first:", *looks] if looks else ["It changes:"]
    print(f"\nThe repair is in {work.name}. " + "\n    ".join(about), "", *lines[:200], sep="\n")
    if len(lines) > 200:
        print("This was cut. All of it: " + land._typed("git", "show", "--remerge-diff", work.name))
    print("\nAn agent stops here and tells a person. Only a person who has looked at this change "
          f"and wants it types: {work.typed(work.name)}" if looks else "", flush=True)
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
    code, said = mended.land(mended.name)
    # A loop that ends while it wants to go on has no output.
    again = code == 1 and ctx.path.iterations[-1].index + 1 < ROUNDS
    if code == 0:
        print(f"\n{mended.name} is {mended.branch} with the repair. To go on with {mended.branch}, "
              "type in its folder:\n\n    " + land._typed("git", "merge", "--ff-only", mended.name))
    elif code != 1:
        print(f"\nNothing was decided about {mended.name}. To test it, type: "
              + mended.typed(mended.name))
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
        finally:  # Also what the crew leaves at work, before anybody reads what it did.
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
        now = f"{int(time.time())} +0000"  # The authority's own commits all have the same date.
        return GitSha(_git(
            authority, Path(authority.repository_id), "commit-tree", tree,
            *(word for parent in parents for word in ("-p", parent)),
            given=f"Repair {work.branch}\n\nconstructicon-land refused {work.commit}.".encode(),
            GIT_AUTHOR_DATE=now, GIT_COMMITTER_DATE=now).decode().strip())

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


def _words(text: str) -> set[str]:  # One such as check+gate is one.
    return {word.strip("_-") for word in re.split(
        r"""[\s/\\.,:;=!?*$&|()<>{}\[\]"'`]+""", text.lower())} - {""}


def _judges(changed: Iterable[str], check: tuple[str, ...],
            lines: Callable[[str], str]) -> Iterator[str]:
    """The changed files that can decide whether a merge passes, as far as this can tell."""
    words = _words(" ".join(check))
    for path in map(PurePosixPath, sorted(changed)):
        module = path.parent.name if path.stem in ("__main__", "__init__") else path.stem
        if why := ("is not program code" if not PROGRAM.fullmatch(path.suffix) else
                   "looks like a test or a setting" if any(map(JUDGE.search, path.parts)) else
                   "is named by your command" if set() < _words(module) <= words else
                   "has a change that looks like one of a test" if TESTED.search(lines(str(path)))
                   else ""):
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
    if not (commit := land._refs(repo, f"refs/heads/{branch}").get(f"refs/heads/{branch}")):
        raise land.Unready(f"there is no branch {branch!r}, and --repair needs the name of one")
    work = Work(repo=str(repo), state=str(state), branch=branch, onto=onto, check=check, crew=crew,
                commit=commit)
    for number in (signal.SIGTERM, getattr(signal, "SIGHUP", signal.SIGTERM)):
        if signal.getsignal(number) != signal.SIG_IGN:  # As nohup has it.
            signal.signal(number, land._interrupt)
    ours = False
    try:
        code, said = work.land(branch)
        if code != 1:
            return code
        if old := land._refs(repo, f"refs/heads/{work.name}"):
            names = [name.removeprefix("refs/heads/") for name in old]
            if land._git(repo, "rev-list", "-1", *old, "--not", *land._refs(
                    repo, f"refs/heads/{onto}", f"refs/constructicon/{onto}"), commit):
                raise land.Unready(
                    f"the repair needs the name {work.name}, and it is taken. If nobody needs what "
                    f"is there, type: {land._typed('git', 'branch', '-D', *names)}")
            # The others have it all. Git names the commits, for one who drops a landing later.
            print("\n" + land._git(repo, "branch", "-D", *names))
        ours = True  # From here on, only this command makes that branch.
        system = Constructicon(journal=SqliteJournal(state / "repair.db"))
        result = asyncio.run(system._start_direct(recipe(system), {
            "work": work.model_copy(update={"refusal": said}).model_dump(mode="json")}))
    except KeyboardInterrupt as exc:
        made = ours and land._refs(repo, f"refs/heads/{work.name}")
        print("\nInterrupted. To go on, type" + (
            f": {work.typed(work.name)}" if made else " the same command again."), file=sys.stderr)
        return 130 if exc.args == (signal.SIGINT,) else 2
    if result.status is not RunStatus.SUCCEEDED:
        raise land.Unready(f"{result.run_id}: {'; '.join(result.failures.values())}")
    decided = Work.model_validate(result.outputs["work"]).code
    return 2 if decided is None else decided
