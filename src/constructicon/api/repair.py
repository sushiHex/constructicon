"""``constructicon-land BRANCH --repair CREW``: an agent repairs a refused branch, and it lands.

The recipe is a graph that is the same for every crew, so ``repair.db`` can compare two of them.
A repair is tested as any branch is. It must not change what decides whether a merge passes, so a
person looks at every change of a file that is not program code by its name, or of a test in one.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from pathlib import Path, PurePosixPath
from typing import Annotated

from pydantic import BaseModel

from constructicon.api import land
from constructicon.api.system import Constructicon
from constructicon.core.address import GitSha, NodeId, RunId
from constructicon.core.errors import ContractViolation
from constructicon.core.graph import Graph, GraphNode
from constructicon.core.manifest import CONTINUE_TYPE
from constructicon.core.run import RunStatus
from constructicon.runtime.context import NodeContext
from constructicon.sdk import flow, loop, port_type, task
from constructicon.substrate.gates import offspring
from constructicon.substrate.gates.renewed import Which
from constructicon.substrate.gates.runner import (
    NEW,
    UNPROVEN,
    YOURS,
    CheckSpec,
    GateRunner,
    _bounded,
    _text,
    start,
    with_suppress_kill,
)
from constructicon.substrate.git import authority as git
from constructicon.substrate.git.checkout import _git, check_out
from constructicon.substrate.journal.sqlite import SqliteJournal

CREW_TIMEOUT_S = 1800.0  # The README names it.
ROUNDS = 2
UNCHANGED = "the crew changed nothing"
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
# A part of a path that looks like a test, and then also like a setting. The first words count in
# foo_test, FooTest and fooTest, the last ones only alone, because of names such as ToolTip.
# "Latest" is none.
TEST = re.compile(
    r"[a-z](IT|E2E)\.|((?<![A-Za-z])|(?=[A-Z][a-z]))(?i:[a-z]*tests|(py|unit|doc|run|self|smoke)?"
    r"test(?!imon)[a-z]*|conftest|r?specs?|fixtures?|mocks?|stubs?|fakes?)(?![a-z])|"
    r"(?<![A-Za-z])(?i:e2e|cypress|playwright)(?![A-Za-z])")
JUDGE = re.compile(
    TEST.pattern + r"|^\.|^Package\.swift$|((?<![A-Za-z])|(?=[A-Z][a-z]))(?i:setup|teardown)"
    r"(?![a-z])|(?<![A-Za-z])(?i:scripts?|tools?|ci|build|conf|configs?|settings?|"
    r"(nox|gulp|grunt|fab|mage|jake)file|(site|user)customize)(?![A-Za-z])")
# Git shows a change with the whole block that it is in, such as a function or a module of tests.
BLOCK = "diff-tree", "-p", "-a", "-W", "-U0"
# A changed line that checks something, or any line of the block that says it is a test. The last
# line can be an attribute of the next block. Ordinary programs call .test( and .expect( too.
TESTED = re.compile(
    r"(?m)^[-+].*((?i:assert)|(?<![\w.])expect\(|\bpytest\b)|^[-+ ](assert|expect\()|"
    r"^[-+ ][ \t]*((describe|it|test|TEST\w*)(\.\w+)*\s*[(\"'`]|[^\w\n]*>>>|"
    r"(async )?def test[_A-Z]|#\[([\w:]*test|cfg\(test|should_panic|ignore).*\n[-+ ]|"
    r"[\[@](\w*Test|Fact|Theory)\b|func .*\btesting\.[TBF]\b)")
# A comment of Python, which tests nothing. After a # in a string comes a quote, or no code.
COMMENT = re.compile(r"""(?m)#[^\n"']*$""")
# How a landing speaks of itself, at the end of a line.
SAME = re.compile(r"(?i)(type|with) the same command( with --why after the branch)?( again)?\.?$")


class Shift(BaseModel, frozen=True):
    """What one crew took. Only Claude Code and Codex say how many tokens."""

    seconds: float
    read: int | None = None
    cached: int | None = None  # Of those that it read.
    wrote: int | None = None
    reported_usd: float | None = None  # Crew output, never a billing receipt.


class Work(BaseModel, frozen=True):
    """What goes around: the task, the refused commit, and what was decided about it."""

    repo: str
    state: str
    branch: str
    onto: str
    check: tuple[str, ...]
    crew: str
    commit: str  # The branch as it was refused, or the last repair of it.
    report: str = ""  # Fault report, plus the initial failure on retry.
    test: str = ""  # The crew that writes a test of it.
    focus: str = ""  # A diagnostic only. The landing always runs check.
    refusal: str = ""
    shifts: tuple[Shift, ...] = ()  # Of each crew that worked.
    waited: float = 0.0  # Seconds, for the landings of others.
    printed: str = ""
    code: int | None = None  # The exit code, when nothing more is to do.

    @property
    def name(self) -> str:
        return f"{self.branch}-repair"

    def typed(self, name: str, *options: str) -> str:
        """How a person lands a branch, with no crew."""
        onto = () if self.onto == "main" else ("--onto", self.onto)
        return land._typed("constructicon-land", name, *options, *onto, "--", *self.check)

    def land(self, name: str, *options: str) -> tuple[Work, int, str]:
        """Type the ordinary command. Its tests see the environment, so that is as it was."""
        process = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-P", "-m", "constructicon.api.land", self.commit,
             *options, "--onto", self.onto, "--", *self.check],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        said, waited, waits = "", self.waited, 0.0
        try:
            for line in process.stdout or ():
                waited, waits = waited + (time.monotonic() - waits if waits else 0.0), 0.0
                # The name can be of a new commit soon, and people want to read it. The same
                # command would have a crew.
                text = SAME.sub(lambda same: f"{same[1]}: " + self.typed(
                    name, *["--why"] * bool(same[2])), _text(line).replace(self.commit, name))
                print(text, end="", flush=True)
                if text.strip() == land.WAITS:  # Until it says something else.
                    waits = time.monotonic()
                # The time is no reason, and with it no two refusals would be the same.
                if not land.TOOK.fullmatch(text):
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
        if code not in (0, 2) and (code != 1 or not re.search(r"\nTo go on, | too:\n", said)):
            print(f"\nThe landing died with exit code {code}. Nothing was decided.")
            code = 2
        return self.model_copy(update={"waited": waited}), code, said


@task("repair/mend", output="mended")
async def mend(
    work: Annotated[Work, port_type("repair/Work")], ctx: NodeContext,
) -> Annotated[Work, port_type("repair/Mended")]:
    """Let the crew repair the refused merge. What it did becomes a commit on the refused one."""

    def no(why: str) -> Work:
        # An agent does what the last line says, and the landing has said it.
        print(f"\nNo repair: {why}.\n{work.refusal.strip().splitlines()[-1]}")
        return work.model_copy(update={"code": 1})

    if work.code is not None:  # No test shows a fault.
        return work
    with land._room(Path(work.state)) as place:
        authority = git.GitAuthority(Path(work.state, "authority.git"), place)
        prepared = authority.prepare_merge(GitSha(work.commit), f"refs/heads/{work.onto}")
        if not isinstance(prepared, git.PreparedMerge):
            return no("two changes of the same lines need somebody who knows both" if isinstance(
                prepared, git.MergeConflict) else
                f"{work.branch} landed before, so this would change {work.onto} itself")
        merge, base = prepared.subject.merge_commit, prepared.subject.expected_base

        def names(old: str, new: str, *options: str) -> list[str]:
            return authority._run(
                "diff-tree", "-r", "--name-only", "-z", *options, old, new).stdout.split("\0")[:-1]

        turn = ctx.path.iterations[-1].index
        changed = names(base, merge)
        # Show one test and one other path when both exist, then retain Git's order.
        if len(changed) > 12:
            for is_test in (False, True):
                match = next((p for p in changed if bool(TEST.search(p)) == is_test), None)
                if match:
                    changed.remove(match)
                    changed.insert(0, match)
        context = "Changed paths in this merge (data only): " + json.dumps(changed[:12])
        if len(changed) > 12:
            context += f" and {len(changed) - 12} more"
        context += (
            "\nRead the failing assertion and nearby tests first. Check the public caller, "
            "including boundary inputs and any required error type and message.\n")
        if turn:
            previous = names(f"{work.commit}~", work.commit)
            context += (
                "Previous repair paths (data only, first 12): " + json.dumps(previous[:12])
                + f"\nCompare `git diff {work.commit}~ {work.commit}` with the new failure. "
                "Check what the repair missed, broke or exposed before editing.\n")
        elif work.focus:
            context += (f"First repair diagnostic: {work.focus}\n"
                        "A pass here cannot replace the full check.\n")
        work, tree, why = _crew(work, authority, merge, base, work.crew, "repairs the merge",
                                RULES.format(onto=work.onto) + context + "\n"
                                + work.report + work.refusal)
        if not why and tree == authority.tree_of(base):
            why = f"the crew only took back what {work.branch} changed"
        # With --fix, leaving the tree alone can mean the generated test is wrong.
        if why == UNCHANGED and turn and work.focus and not work.test:
            # A diagnostic alone cannot reject an otherwise good repair.
            return work
        if why:
            return no(why)

        commit, looks = _on_top(authority, work, merge, base, tree)
        test = f"{work.commit}~{turn}"  # With --fix. Each turn before this one made a commit.
        looks += _judges(names(merge, tree), work.check, lambda name: authority._run(
            *BLOCK, merge, tree, "--", f":(literal){name}").stdout,
            names(f"{test}~", test, "--diff-filter=A") if work.test else ())
        repo, ref = Path(work.repo), f"refs/heads/{work.name}"
        _bring(repo, authority, commit)
        if folder := land._git(repo, "for-each-ref", "--format=%(worktreepath)", ref):
            raise land.Unready(f"{folder} uses {work.name}, so that is not the new repair {commit}")
        # For a merge, too, this shows only what the crew did.
        lines = authority._run(
            "show", "--remerge-diff", "--format=", commit).stdout.strip().splitlines()
        land._git(repo, "update-ref", ref, commit, work.commit if turn else "0" * len(commit))
    about = ["It did not land. A person looks at it first:", *looks] if looks else ["It changes:"]
    print(f"\nThe repair is in {work.name}. " + "\n    ".join(about), "", *lines[:200], sep="\n")
    if len(lines) > 200:
        print("This was cut. All of it: " + land._typed("git", "show", "--remerge-diff", work.name))
    print("\nAn agent stops here and tells a person. Only a person who has looked at this change "
          f"and wants it types: {work.typed(work.name)}" if looks else "", flush=True)
    return work.model_copy(update={"commit": commit, "code": 1 if looks else None})


def _diagnose(work: Work) -> str:
    """A quick failure can inform another attempt. Nothing here can land a change."""
    state = Path(work.state)
    argv = shlex.split(work.focus)
    with land._room(state) as place:
        authority = git.GitAuthority(state / "authority.git", place)
        target = f"refs/heads/{work.onto}"
        prepared = authority.prepare_merge(GitSha(work.commit), target)
        if not isinstance(prepared, git.PreparedMerge):
            return ""
        subject = prepared.subject
        program = land._program(state / "authority.git", (work.commit, subject.expected_base),
                                *argv)
        spec = CheckSpec(work.focus, (program, *argv[1:]), land.CHECK_TIMEOUT_S)
        runner = GateRunner(journal=SqliteJournal(place / "diagnostic.db"), authority=authority,
                            target_ref=target, checks=(spec,), checkout=True)
        result = runner._check(subject.merge_commit, subject, _tags(work, authority))[0]
        if result.name == spec.name and result.status == "failed":
            return (f"Diagnostic failed on {subject.merge_commit}: {work.focus}\n"
                    f"{result.detail}\nThe full check is still required: "
                    f"{land._typed(*work.check)}")
    return ""


@task("repair/land", outputs={
    "work": Annotated[Work, port_type("repair/Work")],
    "again": Annotated[bool, port_type(CONTINUE_TYPE)]})
async def judge(
    mended: Annotated[Work, port_type("repair/Mended")], ctx: NodeContext,
) -> Mapping[str, object]:
    """Land the repair as any other branch. When it is refused, say whether a crew tries again."""
    if mended.code is not None:
        return {"work": mended, "again": False}
    if ctx.path.iterations[-1].index == 0:
        # Keep the current refusal separate. It also drives environment selection.
        mended = mended.model_copy(update={
            "report": mended.report + "Initial failure (last 2000 characters):\n"
            + mended.refusal[-2000:] + "\nAfter the repair:\n"})
    if mended.focus and ctx.path.iterations[-1].index + 1 < ROUNDS:
        try:
            failure = _diagnose(mended)
        except (*UNPROVEN, land.Unready) as exc:
            print(f"Diagnostic unavailable: {exc}. Running the full check.")
        else:
            if failure:
                print(failure, flush=True)
                return {"work": mended.model_copy(update={"refusal": failure}), "again": True}
    mended, code, said = mended.land(mended.name)
    if mended.focus:
        mended = mended.model_copy(update={"focus": ""})
    # A loop that ends while it wants to go on has no output.
    again = code == 1 and ctx.path.iterations[-1].index + 1 < ROUNDS
    if code == 0:
        if not mended.test:  # Nobody works on the branch of a test, and the landing said it all.
            print(f"\n{mended.name} is {mended.branch} as it was refused, with the repair. To go "
                  f"on with {mended.branch}, type in its folder:\n\n    "
                  + land._typed("git", "merge", mended.name))
    elif code != 1:
        print(f"\nNothing was decided about {mended.name}. To test it, type: "
              + mended.typed(mended.name))
    elif not again:
        print(f"\nThe repair in {mended.name} was refused too.\n{said.strip().splitlines()[-1]}")
    return {"work": mended.model_copy(update={"refusal": said, "code": None if again else code}),
            "again": again}


@contextlib.contextmanager
def _at_work(state: Path, run_id: RunId) -> Iterator[None]:
    """Hold the file of this run while the recipe runs, so that --list and --page know that a
    crew is at work, and no longer when this process dies."""
    (state / "crews").mkdir(exist_ok=True)
    path = state / "crews" / run_id
    while True:
        if claim := git.lock_file(path):
            # A sweep can unlink the marker between opening it and taking its lock.
            if os.name == "nt" or os.fstat(claim.fileno()).st_nlink:
                break
            claim.close()
        time.sleep(0.05)
    try:
        with claim:
            yield
    finally:
        with contextlib.suppress(OSError):  # A reader can have it open.
            path.unlink()


def _shift(seconds: float, printed: str) -> Shift:
    """Add up the tokens that the crew's program says it used, one JSON object to a line."""
    found = []
    reports = 0
    cost = None
    for line in map(str.strip, printed.splitlines()):
        with contextlib.suppress(ValueError, KeyError, TypeError, AttributeError):
            said = json.loads(line) if line.startswith("{") else {}
            if said.get("type") not in ("result", "turn.completed"):
                continue
            reports += 1
            # A final total may include earlier turns. Never add overlapping reports.
            amount = said.get("total_cost_usd")
            if (said["type"] == "result" and isinstance(amount, (int, float))
                    and not isinstance(amount, bool) and 0 <= amount <= sys.float_info.max):
                cost = float(amount)
            used = said["usage"]
            hit = used.get("cached_input_tokens", used.get("cache_read_input_tokens", 0))
            # Claude Code counts what comes from a cache, or goes to it, beside the other input.
            beside = hit + used.get("cache_creation_input_tokens", 0) if (
                "cache_read_input_tokens" in used) else 0
            counts = used["input_tokens"] + beside, hit, used["output_tokens"]
            if all(type(count) is int and count >= 0 for count in counts):
                found.append(counts)
    return Shift(seconds=seconds, reported_usd=cost if reports == 1 else None, **dict(zip(
        ("read", "cached", "wrote"), map(sum, zip(*found, strict=True)), strict=False)))


def _tags(work: Work, authority: git.GitAuthority) -> str:
    # Without those that are newer than the check: the authority does not have them.
    return re.sub(r"(?m)^\w+ missing\n", "", authority._run(
        "cat-file", "--batch-check=%(objectname) %(rest)",
        input_text=land._tags(Path(work.repo))).stdout)


def _crew(work: Work, authority: git.GitAuthority, commit: GitSha, base: GitSha, crew: str,
          does: str, told: str) -> tuple[Work, GitSha, str]:
    """Run a crew in a checkout of the commit. Returns the tree that it made of it, and why that
    does not count, if it does not."""
    tags = _tags(work, authority)
    checkout, same = check_out(authority, commit, work.onto, base, tags), authority.tree_of(commit)
    print(f"\nThe crew {does} now, as you, with no sandbox, for at most "
          f"{CREW_TIMEOUT_S / 60:g} minutes: {crew}", flush=True)
    # The crew runs its checkout as the check did, and what it installs is gone with that.
    # What the command printed comes before the notes, and after them comes the command itself.
    _, new, after = work.refusal.rpartition(f"\nNote: {NEW}")
    yours = any(YOURS in line for line in after.splitlines() if line.startswith("Note: "))
    env, which = dict(os.environ), Which() if new and not yours else None
    with contextlib.suppress(*UNPROVEN):
        _, env = start(authority, work.check, Path(checkout.path).absolute(), {},
                       (base, GitSha(work.commit)), which, [])
    # The crew itself can be a program of the developer's environment.
    env.update(PWD=checkout.path, PATH=os.pathsep.join((env["PATH"], os.environ["PATH"])))
    # Files, because a process that the crew leaves can keep a pipe open.
    with checkout.claim, tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as out:
        given.write(told.encode("utf-8", "replace"))
        given.seek(0)
        began = time.monotonic()
        process, stop = offspring.begin(
            crew, cwd=checkout.path, env=env, stdin=given, stdout=out, stderr=subprocess.STDOUT,
            pass_fds=() if os.name == "nt" else (checkout.claim.fileno(),))
        try:  # Windows can interrupt a sleep, and not a wait for a process.
            while (code := process.poll()) is None and time.monotonic() - began < CREW_TIMEOUT_S:
                time.sleep(0.1)
        finally:  # Also what the crew leaves at work, before anybody reads what it did.
            stop()
        seconds = time.monotonic() - began
        out.seek(0)
        printed = _text(out.read())
        shift, printed = _shift(seconds, printed), _bounded(printed)
        lines = [line for line in printed.splitlines() if line.strip()][-15:] or ["(nothing)"]
        print(f"The crew worked for {seconds:.0f} s. Its last lines:", *lines, sep="\n    ",
              flush=True)
        tree, left = same, ""
        if code == 0:
            try:
                tree = checkout.tree()
            except ContractViolation as exc:  # Such as a file that this user cannot read.
                left = f"Git cannot add what the crew left: {'; '.join(str(exc).splitlines())}"
    done = {"shifts": (*work.shifts, shift), "printed": printed}
    return work.model_copy(update=done), tree, left or (
        f"the crew was stopped after {CREW_TIMEOUT_S / 60:g} minutes" if code is None else
        f"the crew ended with exit code {code}" if code else
        UNCHANGED if tree == same else "")


def _commit(authority: git.GitAuthority, about: str, tree: str, *parents: str) -> GitSha:
    now = f"{int(time.time())} +0000"  # The authority's own commits have that of a parent.
    return GitSha(_git(
        authority, Path(authority.repository_id), "commit-tree", tree,
        *(word for parent in parents for word in ("-p", parent)), given=about.encode(),
        GIT_AUTHOR_DATE=now, GIT_COMMITTER_DATE=now).decode().strip())


def _bring(repo: Path, authority: git.GitAuthority, commit: GitSha) -> None:
    """Give the developer a commit that no reference has yet."""
    land._git(repo, "-c", "protocol.version=2", "fetch", "-q", "--no-tags",
              "--no-write-fetch-head", authority.repository_id, commit)


def _on_top(authority: git.GitAuthority, work: Work, merge: GitSha, base: GitSha,
            tree: GitSha) -> tuple[GitSha, list[str]]:
    """The crew's change as one commit on the refused one, without what the merge had from others:
    a landing that somebody drops meanwhile must not come back with the repair. When that is not
    the same change, the commit has the base too, and a person looks at it."""

    commit = functools.partial(
        _commit, authority, f"Repair {work.branch}\n\nconstructicon-land refused {work.commit}.")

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


def tested(path: PurePosixPath, lines: str) -> bool:
    """If this change of a file looks like one of a test in it."""
    return bool(TESTED.search(COMMENT.sub("", lines) if path.suffix == ".py" else lines))


# Git's context prefix is one space. Require the unchanged header, opening
# quotes and every line through the closing quotes. A changed expected value
# has no prompt of its own. Leave escapes and ambiguous boundaries for review.
DOC_CONTEXT = re.compile(
    r"(?m)^ (?P<indent> *)(?:async )?def \w+\("
    r"(?:[ \t]*(?:#[^\n]*)?\n(?: (?P=indent) [^\n]*\n)* (?P=indent))?[^\n]*\)(?: -> [^\n]+)?:\n"
    r" (?P=indent)(?P<body> +)(?P<quote>\"{3}|'{3})"
    r"(?:(?!(?P=quote))[^\n\\])*\n"
    r"(?: (?:(?!(?P=quote))[^\n\\])*\n)*"
    r" (?P=indent)(?P=body)(?P=quote)$")


def _review_test(path: PurePosixPath, lines: str) -> bool:
    if path.suffix == ".py" and ">>>" in lines:
        lines = DOC_CONTEXT.sub(lambda m: m[0].replace(">>>", "example"), lines)
    return tested(path, lines)


def _judges(changed: Iterable[str], check: tuple[str, ...], lines: Callable[[str], str],
            tests: Collection[str] = ()) -> Iterator[str]:
    """The changed files that can decide whether a merge passes, as far as this can tell."""
    words = _words(" ".join(check))
    for path in map(PurePosixPath, sorted(changed)):
        module = path.parent.name if path.stem in ("__main__", "__init__") else path.stem
        if why := ("is not program code" if not PROGRAM.fullmatch(path.suffix) else
                   "looks like a test or a setting" if any(map(JUDGE.search, path.parts)) else
                   "is named by your command" if set() < _words(module) <= words else
                   "came with the new test" if str(path) in tests else
                   "has a change that looks like one of a test" if _review_test(
                       path, lines(str(path)))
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


def run(branch: str, onto: str, check: tuple[str, ...], crew: str, *, focus: str = "") -> int:
    """Land the branch. When it is refused, let the crew repair it, and land the repair."""
    repo, _, state = land._places()
    if not (commit := land._refs(repo, f"refs/heads/{branch}").get(f"refs/heads/{branch}")):
        raise land.Unready(f"there is no branch {branch!r}, and --repair needs the name of one")
    return decide(recipe, _refused, Work(
        repo=str(repo), state=str(state), branch=branch, onto=onto, check=check, crew=crew,
        commit=commit, focus=focus))


def _refused(work: Work) -> Work:
    """Land the branch. When it is refused, make the name of the repair free."""
    repo = Path(work.repo)
    _, code, said = work.land(work.branch)  # The recipe has not begun, so its time has not.
    if code == 1 and (old := land._refs(repo, f"refs/heads/{work.name}")):
        names = [name.removeprefix("refs/heads/") for name in old]
        if land._git(repo, "rev-list", "-1", *old, "--not", *land._refs(
                repo, f"refs/heads/{work.onto}", f"refs/constructicon/{work.onto}"), work.commit):
            raise land.Unready(
                f"the repair needs the name {work.name}, and it is taken. If nobody needs what "
                f"is there, type: {land._typed('git', 'branch', '-D', *names)}")
        # The others have it all. Git names the commits, for one who drops a landing later.
        print("\n" + land._git(repo, "branch", "-D", *names))
    return work.model_copy(update={"refusal": said, "code": None if code == 1 else code})


def decide(recipe: Callable[[Constructicon], Graph], begin: Callable[[Work], Work],
           work: Work) -> int:
    """Begin, and let the recipe decide about what is left to do. A signal stops all of it."""
    for number in (signal.SIGTERM, getattr(signal, "SIGHUP", signal.SIGTERM)):
        if signal.getsignal(number) != signal.SIG_IGN:  # As nohup has it.
            signal.signal(number, land._interrupt)
    ours = False
    try:
        state = Path(work.state)
        land._held(state / "crews", clean=True)
        work = begin(work)
        if work.code is not None:
            return work.code
        ours = True  # From here on, only this command makes its branches.
        system = Constructicon(journal=SqliteJournal(state / "repair.db"))
        with _at_work(state, run_id := RunId(f"run-{uuid.uuid4().hex}")):
            result = asyncio.run(system._start_direct(recipe(system), {
                "work": work.model_dump(mode="json")}, run_id=run_id))
    except KeyboardInterrupt as exc:
        made = land._refs(Path(work.repo), "refs/heads") if ours else {}
        then = (f": {work.typed(work.name)}" if f"refs/heads/{work.name}" in made else
                f": {work.typed(work.branch, '--repair', work.crew)}"
                if work.test and f"refs/heads/{work.branch}" in made else
                " the same command again.")
        print(f"\nInterrupted. To go on, type{then}", file=sys.stderr)
        return 130 if exc.args == (signal.SIGINT,) else 2
    if result.status is not RunStatus.SUCCEEDED:
        raise land.Unready(f"{result.run_id}: {'; '.join(result.failures.values())}")
    decided = Work.model_validate(result.outputs["work"]).code
    return 2 if decided is None else decided
