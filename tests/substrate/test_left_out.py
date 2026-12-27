"""Which tests a merge leaves out, as a table without Git. test_land.py has real merges."""

from __future__ import annotations

import pytest

from constructicon.substrate.gates.left_out import (
    Ran,
    doubtful,
    hidden,
    missing,
    names,
)

ONE = "def test_one():\n    assert 1\n"
TWO = "def test_two():\n    assert 2\n"
IF_ONE = "if a:\n    def test_one():\n        assert 1\n"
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
OTHER = notes("b.py ran", "b.py searched", "b.py passed test_b[")
LIST = "import pytest\nALL = [{}]\n@pytest.mark.parametrize('n', ALL)\n" + ONE.replace("()", "(n)")
BASE = "class Base:\n    def test_x(self):\n        pass\n"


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
        left_out({"a.py": ONE + TWO}, {"a.py": ONE}, FIRST, BOTH),
        ({("a.py", "test_two")}, {"a.py::test_two"})),
    "the branch took it away later": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE}, FIRST, BOTH, as_it_was=True), (set(), set())),
    "the function has a new name, and runs": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE + TWO.replace("two", "2")},
                 FIRST | notes("a.py passed test_2["), BOTH), (set(), set())),
    "the function has a new name, and does not run": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE + TWO.replace("test_two", "off")}, FIRST, BOTH),
        ({("a.py", "off")}, {"a.py::off"})),
    "its file has another ending": (
        left_out({"a.py": ONE}, {}, OTHER, FIRST), ({("a.py", "test_one")}, {"a.py::test_one"})),
    "only a comment changed": (
        left_out({"a.py": ONE + "# Two\n"}, {"a.py": ONE + "# Two\n"}, OTHER, FIRST,
                 before={"a.py": ONE + "# To\n"}), (set(), set())),
    "its list of parameters changed": (
        left_out({"a.py": LIST.format(2)}, {"a.py": LIST.format(2)}, notes(
            "a.py ran", "a.py searched", "a.py left test_one[2]"),
            notes("a.py ran", "a.py passed test_one[2]"), before={"a.py": LIST.format(1)}),
        ({("a.py", "test_one")}, {"a.py::test_one[2]"})),
    "a new class that only inherits its tests": (
        left_out({"a.py": ONE + KLASS}, {"a.py": ONE + KLASS}, FIRST,
                 FIRST | notes("a.py passed Test.test_x["), before={"a.py": ONE}),
        ({("a.py", "Test.")}, {"a.py::Test::test_x"})),
    "another test uses the file": (
        left_out({"a.py": ONE, "b.py": "import a\n"}, {"a.py": ONE, "b.py": "import a\n"}, OTHER,
                 FIRST), ({("a.py", "")}, {"a.py::test_one"})),
    "a test with a part that is always skipped": (
        left_out({"a.py": ONE}, {"a.py": ONE}, FIRST | notes("a.py left test_one["),
                 FIRST | notes("a.py left test_one[")), ({("a.py", "test_one")}, set())),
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
        ({("a.py", "Test."), ("a.py", "Test.test_x")}, {"a.py::Test::test_x"})),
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
    "only a helper beside an old test changed, and the file is left out": (
        left_out({"a.py": ONE + "def help(): 2\n"}, {"a.py": ONE + "def help(): 2\n"}, OTHER, FIRST,
                 before={"a.py": ONE + "def help(): 1\n"}), ({("a.py", "")}, set())),
    "a new test beside an old one, and the file is left out": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE + TWO}, OTHER, BOTH, before={"a.py": ONE}),
        ({("a.py", "")}, {"a.py::test_two"})),
    "a new class of old tests, and the file is left out": (
        left_out({"a.py": ONE + KLASS}, {"a.py": ONE + KLASS}, OTHER,
                 FIRST | notes("a.py passed Test.test_x["), before={"a.py": ONE}),
        ({("a.py", "")}, {"a.py::Test::test_x"})),
    "an old class of old tests": (
        left_out({"a.py": KLASS + ONE}, {"a.py": KLASS + ONE},
                 FIRST | notes("a.py left Test.test_x["),
                 FIRST | notes("a.py passed Test.test_x["), before={"a.py": KLASS}),
        (set(), set())),
    "a changed test that a class elsewhere has": (
        left_out({"a.py": BASE}, {"a.py": BASE}, OTHER | notes(
            "a.py ran", "a.py left Base.test_x[", "b.py left Test.test_x["),
            OTHER | notes("a.py ran", "a.py passed Base.test_x[", "b.py passed Test.test_x["),
            before={"a.py": BASE.replace("pass", "1")}),
        ({("a.py", "Base.test_x")}, {"a.py::Base::test_x"})),
    "the file is only imported": (
        left_out({"a.py": ONE}, {"a.py": ONE}, OTHER | notes("a.py ran"), FIRST),
        ({("a.py", "test_one")}, {"a.py::test_one"})),
    "the parameters have other names": (
        left_out({"a.py": ONE}, {"a.py": ONE}, notes(
            "a.py ran", "a.py searched", "a.py passed test_one[A-new]", "a.py left test_one[C]"),
            notes("a.py ran", "a.py passed test_one[A-old]", "a.py left test_one[C]")),
        ({("a.py", "test_one")}, set())),
    "one of the parameters is left out": (
        left_out({"a.py": ONE}, {"a.py": ONE}, notes(
            "a.py ran", "a.py searched", "a.py passed test_one[A]", "a.py left test_one[C]"),
            notes("a.py ran", "a.py passed test_one[A]", "a.py passed test_one[C]")),
        ({("a.py", "test_one")}, {"a.py::test_one[C]"})),
    "it moved, and an example has the same text": (
        left_out({"a.py": ONE}, {"c.py": ONE, "example.py": ONE + "2\n"}, notes(
            "c.py ran", "c.py searched", "c.py passed test_one["), FIRST), (set(), set())),
    "it passed, but what comes after it failed": (
        left_out({"a.py": ONE + TWO}, {"a.py": ONE + TWO}, LEFT,
                 BOTH | notes("a.py failed test_two["), ok=False),
        ({("a.py", "test_two")}, set())),
    "the only test of the file is expected to fail": (
        left_out({"a.py": ONE}, {"a.py": ONE}, OTHER, notes(
            "a.py ran", "a.py searched", "a.py left test_one[")), ({("a.py", "")}, set())),
}.items())
def test_only_a_test_that_passed_on_the_side_is_missing(
    named: str, expected: tuple[object, object],
) -> None:
    said, wanted = expected
    assert said == wanted, named


@pytest.mark.parametrize(("side", "before", "merge", "expected"), [
    (ONE, "", ONE.replace("1\n", "2\n") + ONE, set()),
    (ONE, "", ONE + ONE.replace("1\n", "2\n"), {"a.py::test_one"}),
    (ONE, "", ONE + ONE, set()),
    (ONE, ONE, ONE + ONE.replace("1\n", "2\n"), set()),
    (ONE + ONE.replace("1\n", "2\n"), "", ONE + ONE.replace("1\n", "2\n"), set()),
    ("def help(): 1\n", "", "def help(): 1\ndef help(): 2\n", set()),
    (ONE, "", ONE + ONE.replace("1\n", "2\n") + ONE, set()),
    (IF_ONE, "", IF_ONE + IF_ONE.replace("1\n", "2\n"), set()),  # Nobody knows which ones run.
    (IF_ONE, "", IF_ONE + ONE.replace("1\n", "2\n"), {"a.py::test_one"}),
])
def test_of_two_tests_with_one_name_only_the_last_one_runs(
    side: str, before: str, merge: str, expected: set[str],
) -> None:
    assert hidden({"a.py": side}, {"a.py": before}, {"a.py": merge}, FIRST) == expected
