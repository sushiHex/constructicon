"""``constructicon-land BRANCH --fix REPORT --test CREW --repair CREW``: a tested fix of a fault.

One agent writes a test that shows the fault. The landing command with ``--why`` proves that the
command fails with the test on what is there now, and passes without it. Only then there is a new
branch, with only the test. From there on this is ``--repair``: another agent repairs the program,
and when it changes the test, a person looks at that first.
"""

from __future__ import annotations

import ast
import codecs
import re
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Annotated

from constructicon.api import land, repair
from constructicon.api.repair import Work
from constructicon.api.system import Constructicon
from constructicon.core.address import GitSha, NodeId
from constructicon.core.graph import Connection, Graph, GraphNode
from constructicon.sdk import port_type, task
from constructicon.substrate.gates.left_out import _tree
from constructicon.substrate.gates.runner import _text
from constructicon.substrate.git import authority as git

RULES = """\
This folder is a project with the fault below. Write one small test that fails because of this
fault, and that will pass when it is repaired. Put it beside the tests that are there. You may add
a test file. Give the test a new name. Do not repair the program, and add no setting such as a
pytest.ini. Only add lines, and use only names of the program that exist already. You need not
commit. At the end, say in two sentences what the test shows. This command has to run it:
{command}

"""
# For the crew that repairs. Its other rules ask it to repair a wrong test.
WRONG = """\
But here the branch has only a test, which another agent wrote from the report below. When that
test itself is wrong, change nothing, and say so.

"""
# A line that is gone. When the last one had no end, it gets one before new lines.
GONE = re.compile(r"(?m)^-(.*)$(?!\n\\ .*\n\+\1\r?$)")
# What test tools look for, also below a folder of tests, besides the names that JUDGE knows.
SETTING = re.compile(r"(?i)(conftest|pytest|pyproject|tox|tsconfig|setupTests)\.")
NAMED = re.compile(r"\s*(?:[a-z]+ )*(?:def|class|func|fn|function) +([\w.]+)")


@task("fix/test", output="tested")
async def write(
    work: Annotated[Work, port_type("fix/Fault")],
) -> Annotated[Work, port_type("repair/Work")]:
    """Let the crew write a test on the commit, and prove that it shows a fault."""

    def no(why: str, code: int = 1) -> Work:
        print(f"\nNo test: {why}. No branch was made.\nTo go on, make that right, or say more in "
              "the report, and type the same command again.", flush=True)
        return work.model_copy(update={"code": code})

    with land._room(Path(work.state)) as place:
        authority, base = git.GitAuthority(
            Path(work.state, "authority.git"), place), GitSha(work.commit)
        work, tree, why = repair._crew(
            work, authority, base, base, work.test, "writes a test",
            RULES.format(command=land._typed(*work.check)) + work.report)
        if why := why or "; ".join(_more(authority, base, tree)):
            return no(why)
        commit = repair._commit(authority, f"Test for {work.branch}\n\nconstructicon-land --fix "
                                "had it written from a report.", tree, base)
        repo = Path(work.repo)
        repair._bring(repo, authority, commit)
    work = work.model_copy(update={"commit": commit})
    print("\nThe test shows a fault if your command fails with it and passes without it.",
          flush=True)
    work, code, said = work.land(work.branch, "--why")
    if code != 1:
        return no("nothing is proven, as it says above", 2) if code else no(
            "it passes already, so it shows no fault")
    if "the gate run mutated the tree it tested" in said:
        return no("it leaves a file in the project, which is no proof of the fault")
    land._git(repo, "update-ref", f"refs/heads/{work.branch}", commit, "0" * len(commit))
    print(f"\nThe test is in {work.branch}. Your command fails with it, and passes without it. "
          "Read above why. To see the test, type: "
          + land._typed("git", "show", work.branch), flush=True)
    return work.model_copy(update={"report": WRONG + work.report, "refusal": (
        f"{said}\nTo go on, repair the program in {work.branch}, commit, and type: "
        + work.typed(work.branch))})


def _more(authority: git.GitAuthority, base: GitSha, tree: GitSha) -> Iterator[str]:
    """What the crew did besides adding a test, as far as this can tell."""
    changes = authority._run("diff-tree", "-r", "-z", base, tree).stdout.split("\0")
    for about, name in zip(changes[::2], changes[1::2], strict=False):
        old, new, was, now, kind = about.split()
        path = PurePosixPath(name)
        blocks = re.split(r"(?m)^@@ .*\n", authority._run(
            *repair.BLOCK, base, tree, "--", f":(literal){name}").stdout)[1:]
        if kind != "A" and (old != f":{new}" or not blocks or any(map(GONE.search, blocks))):
            yield f"the crew changed what was in {name}"
        elif "/." in f"/{name}" or not (any(map(repair.TEST.search, path.parts[:-1])) or (
                repair.PROGRAM.fullmatch(path.suffix) and (repair.TEST.search(path.name) or (
                    blocks and all(repair.tested(path, block) for block in blocks))))):
            yield f"what the crew added to {name} does not look like a test"
        elif SETTING.match(path.name) or (  # Of playwright.config.ts, config.ts says what it is.
                repair.JUDGE.search(end := ".".join(path.name.split(".")[-2:]))
                and not repair.TEST.search(end)):
            yield f"what the crew added to {name} can change how the other tests run"
        elif kind != "A":
            texts = [authority._run("cat-file", "-p", text).stdout for text in (was, now)]
            if again := _again(*texts):
                yield (f"the crew wrote a second {again[0]} in {name}, which can switch off the "
                       "first")
            elif marked := _marked(*texts):
                yield (f"the crew added a mark to {marked[0]} in {name}, a test that was there "
                       "before, which can switch it off")


def _again(*texts: str) -> list[str]:
    """The names that the second text defines more often than the first one, which has them too.
    The same name in another class is another one."""
    before, after = found = Counter[tuple[str, ...]](), Counter[tuple[str, ...]]()
    for count, text in zip(found, texts, strict=True):
        around: dict[int, str] = {}  # The lines that this one is in, by their depth.
        for line in filter(str.strip, text.splitlines()):
            depth = len(line) - len(line.lstrip())
            around = {at: outer for at, outer in around.items() if at < depth}
            if named := NAMED.match(line):
                count[*around.values(), named[1]] += 1
            around[depth] = line
    return [where[-1] for where in after - before if where in before]


def _marked(*texts: str) -> list[str]:
    """The Python functions and classes of the first text that have more marks in the second one."""
    before, after = found = dict[str, Counter[str]](), dict[str, Counter[str]]()
    for marks, text in zip(found, texts, strict=True):
        nodes: list[tuple[str, ast.AST]] = [("", _tree(text.removeprefix("\ufeff")))]
        for around, node in nodes:  # It grows on the way.
            for child in ast.iter_child_nodes(node):
                name = around
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    name = f"{around}.{child.name}".lstrip(".")
                    marks.setdefault(name, Counter()).update(map(ast.dump, child.decorator_list))
                nodes.append((name, child))
    return [name for name, marks in after.items() if name in before and marks - before[name]]


def recipe(system: Constructicon) -> Graph:
    """The same graph for every pair of crews, report and repository."""
    then = repair.recipe(system)
    test = GraphNode(id=NodeId("test"), body=write.ref(version=str(system._register(write))))
    return Graph(name="fix/branch", nodes=(test, *then.nodes),
                 connections=(Connection(src=test.id, dst=then.nodes[0].id),),
                 inputs=write.definition.inputs, outputs=then.outputs)


def run(branch: str, onto: str, check: tuple[str, ...], crew: str, report: str, test: str,
        *, focus: str = "") -> int:
    """Let one crew write a test of the fault, and another repair it, and land both."""
    told = Path(report).read_bytes()
    if told.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):  # As Windows PowerShell writes.
        told = told.decode("utf-16", "replace").encode()
    if not (text := _text(told.removeprefix(codecs.BOM_UTF8)).strip()):
        raise land.Unready(f"the report {report} is empty")
    repo, _, state = land._places()
    return repair.decide(recipe, _begin, Work(
        repo=str(repo), state=str(state), branch=branch, onto=onto, check=check, crew=crew,
        commit="", focus=focus, report=f"The report about the fault:\n\n{text}\n\n", test=test))


def _begin(work: Work) -> Work:
    """Find the commit that needs the test: the landing that waits, or else the branch."""
    repo, common, state = land._places()
    target = f"refs/heads/{work.onto}"
    if not (own := land._refs(repo, target).get(target)):
        raise land.Unready(f"there is no branch {work.onto!r} to land on. Name it with --onto")
    try:  # Git would make both, and then does not.
        land._git(repo, "update-ref", "--stdin", given="start\n" + "".join(
            f"create refs/heads/{name} {own}\n" for name in (work.branch, work.name))
            + "prepare\nabort\n")
    except land.Unready as exc:
        raise land.Unready(f"--fix makes the new branches {work.branch} and {work.name}. Type "
                           f"another name, or delete what nobody needs. {exc}") from exc
    state.mkdir(parents=True, exist_ok=True)
    if not (lane := git.lock_file(state / "lane.lock")):
        print(land.WAITS, flush=True)
    while not lane:
        time.sleep(0.5)
        lane = git.lock_file(state / "lane.lock")
    with lane:
        base = land._prepare(state, common, target, own, own, land._tags(common), why=True)
    if not land._contains(repo, base, own):
        raise land.Unready(f"{work.onto} has new commits, and {base[:12]}, which landed earlier, "
                           "does not have them. To check the two together first, type: "
                           + work.typed(work.onto))
    return work.model_copy(update={"commit": base})
