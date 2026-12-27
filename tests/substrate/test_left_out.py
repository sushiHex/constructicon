"""Which tests a merge leaves out, as a table without Git. test_land.py has real merges."""

from __future__ import annotations

import pytest

from constructicon.substrate.gates.left_out import Ran, doubtful, missing, names

ONE = "def test_one():\n    assert 1\n"
TWO = "def test_two():\n    assert 2\n"
KLASS = "class Test(Base):\n    pass\n"


def notes(*said: str) -> Ran:
    """Of "a.py ran", "a.py passed test_one[": the pairs that the notes have."""
    return frozenset((file, what) for file, _, what in (each.partition(" ") for each in said))


def left_out(
    side: dict[str, str], merge: dict[str, str], ran: Ran, alone: Ran,
    before: dict[str, str] | None = None, ok: bool = True, as_it_was: bool = False,
) -> tuple[set[tuple[str, str]], set[str]]:
    """The doubts, and what is missing when the side is asked."""
    def named(words: set[str]) -> set[str]:
        return words & set[str]().union(*map(names, side.values()))
    doubts = doubtful(side, before or {}, merge, merge.keys() - side.keys(), ran, named, as_it_was)
    return {*doubts}, missing(doubts, alone, ok, ran)


BOTH = notes("a.py ran", "a.py searched", "a.py passed test_one[", "a.py passed test_two[")
FIRST = notes("a.py ran", "a.py searched", "a.py passed test_one[")
LEFT = FIRST | notes("a.py left test_two[")


@pytest.mark.parametrize(("named", "expected"), {
    "all of it ran": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE + TWO}, BOTH, BOTH), (set(), set())),
    "a test is left out": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE + TWO}, LEFT, BOTH),
        ({("a.py", "test_two")}, {"a.py::test_two"})),
    "nobody collected a test": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE + TWO}, FIRST, BOTH),
        ({("a.py", "test_two")}, {"a.py::test_two"})),
    "it was left out on the side too": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE + TWO}, LEFT, LEFT),
        ({("a.py", "test_two")}, set())),
    "the side did not touch it": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE + TWO}, LEFT, BOTH, before={"a.py": TWO}),
        (set(), set())),
    "the merge does not have it": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE}, FIRST, BOTH), (set(), set())),
    "the file has a new name": (
        left_out({"a.py": ONE}, {"b.py": ONE}, notes("b.py ran", "b.py searched"), FIRST),
        ({("b.py", "test_one")}, {"b.py::test_one"})),
    "and runs there": (
        left_out({"a.py": ONE}, {"b.py": ONE},
                 notes("b.py ran", "b.py searched", "b.py passed test_one["), FIRST),
        (set(), set())),
    "a helper that the side names": (
        left_out({"a.py": ONE + "def help(): pass\nhelp()\n"},
                 {"a.py": ONE + "def help(): pass\n"}, FIRST, FIRST), (set(), set())),
    "a function that is no test": (
        left_out({"a.py": ONE + "def tea(): pass\n"}, {"a.py": ONE + "def tea(): pass\n"},
                 FIRST, FIRST), ({("a.py", "tea")}, set())),
    "a test of a class elsewhere": (
        left_out({"a.py": KLASS}, {"a.py": KLASS},
                 notes("a.py ran", "a.py searched", "a.py left Test.test_x["),
                 notes("a.py ran", "a.py passed Test.test_x[")),
        ({("a.py", "Test.test_x")}, {"a.py::Test::test_x"})),
    "a tool that says nothing of its tests": (
        left_out({"a.py": "assert 1\n"}, {"a.py": "assert 1\n"}, notes("b.py ran"),
                 notes("a.py ran")), ({("a.py", "")}, {"a.py"})),
    "and fails": (
        left_out({"a.py": "assert 1\n"}, {"a.py": "assert 1\n"}, notes("b.py ran"),
                 notes("a.py ran"), ok=False), ({("a.py", "")}, set())),
    "a side that fails, and says which tests passed": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE + TWO}, LEFT, BOTH, ok=False),
        ({("a.py", "test_two")}, {"a.py::test_two"})),
    "code for another Python": (
        left_out({"a.py": "print 1\n"}, {"a.py": "print 1\n"}, notes("b.py ran"),
                 notes("b.py ran")), ({("a.py", "")}, set())),
    "an older commit of the branch": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE + TWO}, LEFT, BOTH, as_it_was=True),
        ({("a.py", "test_two")}, {"a.py::test_two"})),
    "which changed the test later": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE + TWO.replace("2", "3")}, LEFT, BOTH,
                 as_it_was=True), (set(), set())),
}.items())
def test_only_a_test_that_passed_on_the_side_is_missing(
    named: str, expected: tuple[object, object],
) -> None:
    said, wanted = expected
    assert said == wanted, named
