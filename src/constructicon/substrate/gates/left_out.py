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
import functools
import os
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from pathlib import Path, PurePosixPath

# Files, as the notes name them, and what they say of each: "ran", "searched" when pytest looked for
# tests in it, or "passed", "failed" or "left" with the name of a test and its parameters, as in
# "left a[1]". They say that of the file that has the test, and of the one that has its code.
Ran = frozenset[tuple[str, str]]
# A Python file, and a function or method in it, a class as "Name.", or "" for all of the file.
Part = tuple[str, str]
# Where the side has a part, and which parts of that file it changed, or None when the file is new.
Was = tuple[str, str, frozenset[str] | None]


def fold(file: str) -> str:
    """The name of a file as this system compares it."""
    return Path(os.path.normcase(file)).as_posix()


def is_test(name: str) -> bool:
    """If most tools take a function, method or class with this name for a test."""
    return name.strip(".").rpartition(".")[2].lower().startswith("test")


def _tests(ran: Ran, word: str) -> set[tuple[str, str, str]]:
    """The file, the name and the parameters of each test of which the notes say this word."""
    return {(file, *what.partition(" ")[2].partition("[")[::2])
            for file, what in ran if what.startswith(f"{word} ")}


def _class(test: str) -> str:
    return f"{test.rpartition('.')[0]}."


def doubtful(
    side: Mapping[str, str], before: Mapping[str, str], merge: Mapping[str, str],
    moved: Collection[str], ran: Ran, named: Callable[[set[str]], set[str]], as_it_was: bool,
) -> dict[Part, Was]:
    """What a side changed or added in these files and the merge has, but did not run: where that
    is in the merge, and where the side has it. ``moved`` are the files that only the merge has.
    ``named`` tells which words the code of the side uses. Code names a helper, but not a test.
    With ``as_it_was`` only that counts which is the same in the merge: the side is an older commit
    of the branch, and what the branch changed later it did knowingly."""
    left = {(file, name) for file, name, _ in _tests(ran, "left")}
    passed = {(file, each) for file, name, _ in _tests(ran, "passed")
              for each in (name, _class(name))}
    away = {file: _parts(merge[file]) for file in moved if file in merge}
    found, unsure = dict[Part, Was](), dict[Part, Was]()
    for file, text in side.items():
        there, old = (_parts(texts.get(file, "")) for texts in (merge, before))
        changed = {name: code for name, code in _parts(text).items() if old.get(name) != code}
        its = frozenset(changed) if old else None
        for name, code in changed.items():
            if as_it_was and there.get(name, code) != code:
                continue
            # The other side can have moved it or given it a new name. Else the merge lost it.
            places = [(file, name)] if name in there else [
                (place, part) for place, parts in {file: there, **away}.items()
                for part, its_code in parts.items() if its_code == code] or [
                (place, name) for place, parts in away.items() if name in parts and name] or [
                (file, name)] * bool(name and not as_it_was)
            # If there are copies, it moved to the one that ran.
            places = [(place, part) for place, part in places if (
                (fold(place), part) in passed if part else (fold(place), "ran") in ran)] or places
            for place, part in places:
                at = fold(place)
                if place in merge and (at, "ran") not in ran:  # So nothing in it did.
                    (found if any(map(is_test, changed)) else unsure)[place, ""] = file, "", its
                elif (at, part) in left:
                    found[place, part] = file, name, its
                elif part and (at, part) not in passed and (
                        (at, "searched") in ran or is_test(name)):
                    unsure[place, part] = file, name, its
        if merge.get(file) == text or (file in merge and not as_it_was):
            found.update({(file, name): (file, name, its) for at, name in left
                          if at == fold(file) and name not in there and _counts(name, its)})
    words = {part: _word(was[:2]) for part, was in unsure.items()}
    known = named({*words.values()}) if words else set()
    return found | {part: was for part, was in unsure.items() if words[part] not in known}


def _counts(test: str, changed: frozenset[str] | None) -> bool:
    """If the side changed this test, or the first line of its class, or has the file anew."""
    return changed is None or test in changed or _class(test) in changed


def missing(doubts: Mapping[Part, Was], alone: Ran, ok: bool, ran: Ran) -> set[str]:
    """What passed on the side alone, and not in the merge. If no tool speaks of tests there, it is
    what ran, when all of it was ``ok``."""
    if all(what == "ran" for _, what in alone):
        return {place for (place, part), (file, *_) in doubts.items()
                if ok and not part and (fold(file), "ran") in alone}
    left, passed = _tests(ran, "left"), _tests(ran, "passed")
    some, lost = {test[:2] for test in passed}, set[str]()
    # A test can pass and be skipped, when it has parts of its own.
    for at, test, values in _tests(alone, "passed") - _tests(alone, "failed") - _tests(
            alone, "left"):
        for (place, part), (file, name, changed) in doubts.items():
            if at != fold(file) or not (
                    name in (test, _class(test)) if name else _counts(test, changed)):
                continue
            now = (fold(place), part if name == test else test, values)
            # The same parameters can have other names in the merge.
            if now in left or (now not in passed and now[:2] not in some):
                lost.add(f"{place}::{now[1].replace('.', '::')}{f'[{values}' * bool(values)}")
    return lost


def hidden(side: Mapping[str, str], before: Mapping[str, str], merge: Mapping[str, str],
           ran: Ran) -> set[str]:
    """The tests of a side that the merge has before another one with the same name. When both sides
    add one, Git can keep both. Then Python has only the last one. Nobody knows if one in an ``if``
    is there, so that hides nothing."""
    tests = {(file, name) for word in ("passed", "left") for file, name, _ in _tests(ran, word)}
    found = set[str]()
    for file, text in side.items():
        there = _named(merge.get(file, ""))
        if len(there) == len(dict(there)):
            continue
        its, always = _named(text), {*_named(merge.get(file, ""), False)}
        at = {each: place for place, each in enumerate(there)}
        old, often = {*_named(before.get(file, ""))}, Counter(name for name, _ in its)
        found |= {f"{file}::{name.replace('.', '::')}" for name, code in its if (
            (fold(file), name) in tests and often[name] == 1 and (name, code) not in old
            and (name, code) in at and any(
                each[0] == name and at[each] > at[name, code] for each in always))}
    return found


def _word(part: Part) -> str:
    """What code has to name to use this."""
    file, name = PurePosixPath(part[0]), part[1].strip(".")
    return name.rpartition(".")[2] or (file.parent.name if file.stem == "__init__" else file.stem)


def names(source: str) -> set[str]:
    """What the code of a file names, also of the modules that it imports."""
    return {word for node in ast.walk(_tree(source)) if not isinstance(
        node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        for field in ("id", "attr", "arg", "module", "name")
        if isinstance(name := getattr(node, field, None), str) for word in name.split(".")}


def _tree(source: str) -> ast.Module:
    try:
        tree = ast.parse(source)
        ast.dump(tree)  # That can be too deep.
        return tree
    except (SyntaxError, ValueError, RecursionError):  # It is for another Python.
        return ast.Module([], [])


def _parts(source: str) -> dict[str, str]:
    """The code of a file and of its parts, without comments."""
    tree = _tree(source)
    return {"": ast.dump(tree) if tree.body else source, **dict(_named(source))} if source else {}


@functools.lru_cache(1024)
def _named(source: str, everywhere: bool = True) -> tuple[tuple[str, str], ...]:
    """The name of each function and method, and its code without that. A list in the file that a
    decorator names belongs to it. Of a class there is what comes before its body. Not everywhere
    is without those that are in another statement, such as an ``if``."""
    body = _tree(source).body
    values = {target.id: ast.dump(node.value) for node in body if isinstance(node, ast.Assign)
              for target in node.targets if isinstance(target, ast.Name)}

    def inside(nodes: Iterable[ast.AST], before: str) -> Iterator[tuple[str, str]]:
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield before + node.name, "".join((
                    *map(ast.dump, (node.args, *node.body, *node.decorator_list)),
                    *(values.get(word.id, "") for each in node.decorator_list
                      for word in ast.walk(each) if isinstance(word, ast.Name))))
            elif isinstance(node, ast.ClassDef):
                yield f"{before}{node.name}.", "".join(map(ast.dump, (
                    *node.bases, *node.keywords, *node.decorator_list)))
                yield from inside(node.body, f"{before}{node.name}.")
            elif everywhere and isinstance(node, (ast.stmt, ast.excepthandler, ast.match_case)):
                yield from inside(ast.iter_child_nodes(node), before)

    return tuple(inside(body, ""))
