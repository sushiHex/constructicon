"""A test that passed on one side of a merge, and does not run in the merge.

A tool such as pytest finds its tests by names, folders and marks. One side of a merge can change
these while the other one adds a test. Both pass alone, Git merges them, and then nothing runs that
test, so a merge that breaks it passes. When one side deletes a file that the other one changes, Git
calls that a conflict. This is the same, but Git cannot see it.

So a test that a side brought, and that passed when the command ran on that side alone, has to run
in the merge too. A side can still turn off a test that the other one did not touch, as it can
delete it. pytest and unittest say which tests passed, were skipped or were left out. Of any other
tool only the files are known that Python ran. The command runs on a side only when ``doubtful``
finds something to ask it for, and only what passed there counts.
"""

from __future__ import annotations

import ast
import os
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from pathlib import Path, PurePosixPath

# Files, as the notes name them, and what they say of each: "ran", "searched" when pytest looked for
# tests in it, or "passed" or "left" with the name of a test and its parameters, as in "left a[1]".
Ran = frozenset[tuple[str, str]]
Part = tuple[str, str]  # A Python file, and a function or method in it, or "" for all of the file.


def fold(file: str) -> str:
    """The name of a file as this system compares it."""
    return Path(os.path.normcase(file)).as_posix()


def _tests(ran: Ran, word: str) -> set[tuple[str, str, str]]:
    """The file, the name and the parameters of each test of which the notes say this word."""
    return {(file, *what.partition(" ")[2].partition("[")[::2])
            for file, what in ran if what.startswith(f"{word} ")}


def doubtful(
    side: Mapping[str, str], before: Mapping[str, str], merge: Mapping[str, str],
    moved: Collection[str], ran: Ran, named: Callable[[set[str]], set[str]], as_it_was: bool,
) -> dict[Part, Part]:
    """What a side changed or added in these files and the merge has, but did not run: where that
    is in the merge, and where the side has it. ``moved`` are the files that only the merge has.
    ``named`` tells which words the code of the side uses. Code names a helper, but not a test.
    With ``as_it_was`` only that counts which is the same in the merge: the side is an older commit
    of the branch, and what the branch changed later it did knowingly."""
    left = {(file, name) for file, name, _ in _tests(ran, "left")}
    passed = {(file, name) for file, name, _ in _tests(ran, "passed")}
    away = {file: _parts(merge[file]) for file in moved if file in merge}
    found, unsure = dict[Part, Part](), dict[Part, Part]()
    for file, text in side.items():
        there, old = (_parts(texts.get(file, "")) for texts in (merge, before))
        for name, code in _parts(text).items():
            places = [file] if name in there else [
                other for other, has in away.items() if has.get(name) == code]
            if old.get(name) == code or (as_it_was and there.get(name, code) != code):
                continue
            for place in places:
                at = fold(place)
                if (at, "ran") not in ran:  # Then the name of the file says it all.
                    unsure[place, ""] = file, ""
                elif (at, name) in left:
                    found[place, name] = file, name
                elif name and (at, "searched") in ran and (at, name) not in passed:
                    unsure[place, name] = file, name
        if merge.get(file) == text or (file in merge and not as_it_was):
            found.update({(file, name): (file, name) for at, name in left  # Of a class elsewhere.
                          if at == fold(file) and name not in there})
    words = {part: _word(was) for part, was in unsure.items()}
    known = named({*words.values()}) if words else set()
    return found | {part: was for part, was in unsure.items() if words[part] not in known}


def missing(doubts: Mapping[Part, Part], alone: Ran, ok: bool, ran: Ran) -> set[str]:
    """What passed on the side alone, and not in the merge. If no tool says what passed there, it
    is what ran, when all of it was ``ok``."""
    tests, passed = _tests(alone, "passed"), _tests(ran, "passed")
    if not tests:
        return {place for (place, name), (file, _) in doubts.items()
                if ok and not name and (fold(file), "ran") in alone}
    return {f"{place}::{test.replace('.', '::')}{f'[{values}' * bool(values)}"
            for (place, _), (file, name) in doubts.items() for at, test, values in tests
            if (at, name) in ((fold(file), ""), (fold(file), test))
            and (fold(place), test, values) not in passed}


def _word(part: Part) -> str:
    """What code has to name to use this."""
    file, name = PurePosixPath(part[0]), part[1]
    return name.rpartition(".")[2] or (file.parent.name if file.stem == "__init__" else file.stem)


def names(source: str) -> set[str]:
    """What the code of a file names, also of the modules that it imports."""
    return {word for node in ast.walk(_tree(source)) if not isinstance(
        node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        for field in ("id", "attr", "arg", "module", "name")
        if isinstance(name := getattr(node, field, None), str) for word in name.split(".")}


def _tree(source: str) -> ast.Module:
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):  # It is for another Python.
        return ast.Module([], [])


def _parts(source: str) -> dict[str, str]:
    """The text of a file, and of each function and method in it by its name."""
    lines = source.splitlines()

    def inside(nodes: Iterable[ast.AST], before: str) -> Iterator[tuple[str, str]]:
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                first = min(each.lineno for each in (node, *node.decorator_list))
                yield before + node.name, "\n".join(lines[first - 1:node.end_lineno])
            elif isinstance(node, (ast.stmt, ast.excepthandler, ast.match_case)):
                yield from inside(ast.iter_child_nodes(node), (
                    f"{before}{node.name}." if isinstance(node, ast.ClassDef) else before))

    return {"": source, **dict(inside(_tree(source).body, ""))} if source else {}
