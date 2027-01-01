"""The page of all branches, as a developer has it open while real landings go on."""

from __future__ import annotations

import html
import os
import re
import subprocess
import sys
import textwrap
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from constructicon.api import land, land_page
from constructicon.substrate.git.authority import lock_file
from tests.e2e.test_land import CHECK, START, Shop, shop  # noqa: F401
from tests.e2e.test_land_repair import FITS, SHOWS, crew, two

# Presses Ctrl+C in the next pause after a file appears. Windows sends a real one to the whole
# console. This one only Python gets, and at work it can then wait forever for a Git that waits for
# its input: the git.exe in PATH is a starter, and only that is killed.
PRESSED = """
import os, signal, time
from constructicon.api import land
sleep = time.sleep
def pressed(seconds):
    if os.path.exists(os.environ['PRESS']):
        signal.raise_signal(signal.SIGINT)
    sleep(seconds)
time.sleep = pressed
land.main()
"""
# A reader looks at the file of a process that waits in the moment before this has its lock.
LOOKED_AT = """
from constructicon.api import land
real, seen = land.lock_file, []
def lock_file(path):
    return seen.append(path) if path.parent.name == 'waiting' and not seen else real(path)
land.lock_file = lock_file
land.main()
"""
SCRIPT = "<script>alert(\"it's\")</script> &lt;"
ODD = "it's-&lt;"  # Windows allows no more than this in the name of a branch.


def until(true: Callable[[], object]) -> None:
    deadline = time.monotonic() + 120
    while not true():
        assert time.monotonic() < deadline
        time.sleep(0.1)


def cards(page: str) -> dict[str, list[str]]:
    """What the page says of each branch: its state first, and what to type last."""
    return {html.unescape(name): [html.unescape(text) for text in re.findall(
        r"<(?:p|pre)>(.*?)</p", rest)] for name, rest in re.findall(
            r'<li class="card \w+"><h3>(.*?)</h3>(.*?)</li>', page)}


def test_the_page_says_the_same_as_the_list(shop: Shop, tmp_path: Path) -> None:  # noqa: F811
    for name in ("euros", "late", ODD):
        shop.branch(name, {f"{len(name)}.txt": name})
    shop.git("switch", "-q", "basket")
    shop.git("commit", "-q", "--amend", "-m", SCRIPT)
    shop.git("switch", "-q", "main")
    shop.env.update(COLUMNS="900", PRESS=str(tmp_path / "press"))
    assert shop.land("cents", sys.executable, "-c", "").returncode == 0
    fails = sys.executable, "-c", f"raise SystemExit('why: ' + {SCRIPT!r})"
    assert shop.land("basket", *fails).returncode == 1
    shop.branch("clash", {"price.py": "nobody can merge this"})
    assert shop.land("clash", *CHECK).returncode == 1
    before, file = shop.git("for-each-ref"), tmp_path / "all branches.html"

    def start(script: str, *argv: str) -> subprocess.Popen[bytes]:
        return subprocess.Popen(
            [sys.executable, "-B", "-c", script, *argv], cwd=shop.repo, env=shop.env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def shown() -> dict[str, str]:
        return {name: said[0] for name, said in cards(file.read_text("utf-8")).items()}

    with shop.held("euros", "--", *CHECK):
        late, watch = start(LOOKED_AT, "late", "--", *CHECK), start(PRESSED, "--page", str(file))
        try:
            until(file.exists)
            until(lambda: shown() == {
                "cents": "landed, waits for main", "basket": "refused", "clash": "refused",
                "euros": "running", "late": "waiting", ODD: "not tried"})
            page, said = file.read_text("utf-8"), shop.listed()
            rows, _, take = said.partition("\n\n")
            assert [html.unescape(row) for row in page.rpartition("<pre>")[2].partition(
                "</pre>")[0].split("<br>")] == rows.splitlines() and len(rows.splitlines()) == 8
            for command in re.findall("^    (git .*)$", take, re.M):
                assert f"<pre>{html.escape(command)}</pre>" in page, command
            assert "<h1>2 branches were refused and 1 landing waits for you.</h1>" in page
            # Whatever a name, a subject or an output says, the page has only its own script.
            assert page.count("<script") == page.count("</script") == 1
            _, subject, why, when, todo = cards(page)["basket"]
            assert re.search(r", took \d+ \w+: [\d.]+ \w+ for [a-z ,.0-9]+$", when)
            assert page.count("<p>1 landed, in ") == 1, page
            assert subject == SCRIPT and why.endswith(f": failed: why: {SCRIPT}")
            assert todo.startswith("constructicon-land basket --why -- "), todo
            waits = shop.git("rev-parse", "refs/constructicon/main")
            assert cards(page)["clash"][-1] == f"git switch clash && git merge {waits}", page
            odd = shop.git("rev-parse", f"refs/heads/{ODD}")[:12]  # A shell would read the name.
            assert cards(page)[ODD][-1] == f"constructicon-land {odd} -- COMMAND", page
            assert " hidden>Nobody rewrites this page" in page

            late.kill()
            until(lambda: shown()["late"] == "not tried")
            assert "  waiting  " not in shop.listed()
            assert shop.git("for-each-ref") == before
            (tmp_path / "press").touch()
            assert watch.wait(60) == 0
            page = file.read_text("utf-8")
            assert ' class="old"' in page and ' role="alert">Nobody rewrites this page' in page
            assert [*tmp_path.glob(".all*")] == []
        finally:
            late.kill()
            watch.kill()
    done = shop.typed("--drop")  # The next command removes what the dead one left.
    assert done.returncode == 0, done.stderr
    assert [*tmp_path.glob(".constructicon/land/*/waiting/*")] == []


def test_a_command_on_the_page_has_only_what_is_known_of_its_own_branch(
        shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setitem(os.environ, "GIT_CONFIG_GLOBAL", os.devnull)
    shop.git("branch", "develop", "main")
    shop.branch("late", {"late.txt": "late"})

    def todo(name: str) -> str:
        state, = shop.root.glob(".constructicon/land/*")
        return cards(land_page._page(shop.repo, state, {}))[name][-1]

    assert shop.land("cents", sys.executable, "-c", "").returncode == 0
    assert todo("late") == "constructicon-land late -- COMMAND"  # Not that of another branch.
    assert shop.typed("basket", "--onto", "develop", "--", sys.executable, "-c",
                      "raise SystemExit(3)").returncode == 1
    assert todo("basket").startswith("constructicon-land basket --why --onto develop -- ")
    assert todo("late") == "constructicon-land late --onto BRANCH -- COMMAND"


def test_a_repair_that_waits_is_what_needs_the_person(
        shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setitem(os.environ, "GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setattr(land_page, "NEWEST", 0)  # As if many are newer.
    shop.branch("mine", {"mine.py": "'bad'\n"})
    began = int(time.time())
    done = shop.typed(*crew(shop, "mine", "write('mine.py', '')\nwrite('test_mine.py', '')"),
                      "--", *FITS)
    assert done.returncode == 1, done.stdout + done.stderr
    state, = shop.root.glob(".constructicon/land/*")
    commit, made = shop.git("log", "-1", "--format=%h %ct", "--abbrev=12", "mine-repair").split()
    assert began <= int(made) <= time.time()
    page = land_page._page(shop.repo, state, {})
    assert "<h1>mine was refused and mine-repair was not looked at.</h1>" in page
    assert {name: (said[0], said[-1]) for name, said in cards(page).items()} == {
        "mine": ("refused", cards(page)["mine"][3]),  # No command: the repair is what is next.
        "mine-repair": ("repaired, not tested: look at it first",
                        f"git show --remerge-diff {commit}")}
    assert shop.land("mine-repair", *FITS).returncode == 0
    for headline in ("1 landing waits for you.", "Nothing needs you."):
        page = land_page._page(shop.repo, state, {})
        assert f"<h1>{headline}</h1>" in page
        assert cards(page)["mine"][0] == "repaired in mine-repair" and "--why" not in page
        shop.git("merge", "-q", "--ff-only", "refs/constructicon/main")
    shop.git("branch", "develop", "main~")
    shop.git("reset", "-q", "--hard", "main~")  # As if main had not taken it.
    assert shop.typed("mine", "--onto", "develop", "--", *FITS).returncode == 1
    page = land_page._page(shop.repo, state, {})
    assert "<h1>mine was refused and 1 landing waits for you.</h1>" in page, page
    assert cards(page)["mine"][0] == "refused"  # That repair landed for main.


def test_the_page_and_the_list_show_a_crew_at_work(
        shop: Shop, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setitem(os.environ, "GIT_CONFIG_GLOBAL", os.devnull)
    shop.branch("mine", {"mine.py": "'bad'\n"})
    one, tested, two = (tmp_path / name for name in ("one", "tested", "two"))

    def waits(file: Path) -> str:
        return f"while not os.path.exists(r'{file}'):\n    time.sleep(0.05)\n"

    # Round 1 makes a repair that still fails, and waits while it is tested. Round 2 only waits.
    # A check that names mine.py would make a person look at it.
    argv = *crew(shop, "mine", f"""
if 'slow' in pathlib.Path('mine.py').read_text():
{textwrap.indent(waits(two), '    ')}else:
{textwrap.indent(waits(one), '    ')}    write('mine.py', "'bad slow'")
"""), "--", sys.executable, "-c", f"""import glob, os, time
said = open(*glob.glob('m*.py')).read()
if 'slow' in said:
    {waits(tested).replace(chr(10), chr(10) + '    ')}
assert 'bad' not in said"""

    def seen() -> tuple[str, str, dict[str, list[str]]]:
        state, = shop.root.glob(".constructicon/land/*")
        page = land_page._page(shop.repo, state, {})
        return page, shop.listed(), cards(page)

    def at_work(doing: str) -> None:
        page, said, shown = seen()
        assert f'<li class="car running"><h3>mine</h3><p>{doing}</p><p>since ' in page, page
        crew_line = argv[2][:40]
        assert html.escape(crew_line) in page and crew_line in said, said
        assert f"A crew works on mine: {doing}\n{'':14}for " in said, said
        assert "<h1>Nothing needs you.</h1>" in page, page
        assert shown["mine"][0] == "a crew works on it", shown
        assert not [text for name in shown if name.startswith("mine")
                    for text in shown[name] if text.startswith(("constructicon-land", "git "))]

    def step(kind: str) -> Callable[[], bool]:
        def true() -> bool:
            listed = shop.listed()
            return f"A crew works on mine: {kind}" in listed
        return true

    process = subprocess.Popen(
        [sys.executable, "-B", "-c", START, *argv], cwd=shop.repo, env=shop.env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        until(step("repairs it, round 1"))
        at_work("repairs it, round 1 of 2")
        one.touch()
        until(step("is tested or waits"))
        until(lambda: "  running  " in shop.listed())
        at_work("is tested or waits, round 1 of 2")
        assert seen()[2]["mine-repair"][0] == "running"
        tested.touch()
        until(step("repairs it, round 2"))
        at_work("repairs it, round 2 of 2")
        assert seen()[2]["mine-repair"][0] == "a crew works on it"  # It was refused.
        process.kill()
        process.wait()
        page, said, shown = seen()
        assert "Crews at work" not in page and "A crew works" not in said
        assert shown["mine"][0] == "refused" and "--why" in shown["mine"][-1], shown
        assert "refused" in re.findall("<h1>(.*?)</h1>", page)[0], page
    finally:
        process.kill()
        for file in (one, tested, two):  # A check outlives its command.
            file.touch()


def test_a_crew_that_writes_a_test_is_at_work_too(
        shop: Shop, tmp_path: Path) -> None:  # noqa: F811
    done, name = tmp_path / "done", "coffee-in-a-branch-with-a-long-name"
    shop.env["COLUMNS"] = "100"  # The row has the whole name and what the crew does.
    argv = two(shop, name, f"while not os.path.exists(r'{done}'):\n    time.sleep(0.05)\n"
               + SHOWS, "raise SystemExit(3)")  # The repair gives up.
    process = subprocess.Popen(
        [sys.executable, "-B", "-c", START, *argv, "--", *CHECK], cwd=shop.repo, env=shop.env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        until(lambda: f"A crew works on {name[:27]}...: writes or proves a test\n"
              in shop.listed())
        assert argv[4][:60] in shop.listed()  # Not the crew that repairs it later.
        done.touch()
        assert process.wait(120) != 0 and "A crew works" not in shop.listed()
        state, = shop.root.glob(".constructicon/land/*")
        page = land_page._page(shop.repo, state, {})
        assert f"<h1>{name} was left with a failing test.</h1>" in page, page
        said = cards(page)[name]
        assert said[0] == "has a failing test, repair it", said
        assert not said[-1].startswith("constructicon-land"), said  # It could only be refused.
    finally:
        process.kill()
        done.touch()


@pytest.mark.parametrize(("spent", "took", "said"), [
    ({"runs": 1, "command": 90, "environment": 5.2, "files": 0.4}, None,
     "1 min for your command, 5.2 s for its environment, 0.4 s for its files"),
    ({"runs": 2, "command": 3, "environment": 1, "files": 1, "more": 70}, 77,
     "1 min for your command 1 more time, 3.0 s for your command, 1.0 s for its environment, "
     "1.0 s for its files, 2.0 s for its record"),
    ({"runs": 4, "more": 9.94}, 10, "9.9 s for your command 3 more times, 0.1 s for its record"),
    ({"runs": 1, "command": 0.01}, None, "no time"),
])
def test_the_longest_part_comes_first(
        spent: dict[str, float], took: float | None, said: str) -> None:
    parts = land._parts(spent, took)
    assert sorted(parts.split(", ")) == sorted(said.split(", "))
    assert parts.split(", ")[0] == said.split(", ")[0]


def test_a_damaged_record_of_the_crews_hides_no_landing(shop: Shop) -> None:  # noqa: F811
    assert shop.land("cents", sys.executable, "-c", "").returncode == 0
    state, = shop.root.glob(".constructicon/land/*")
    known = dict[str, dict[str, Any]]()

    def page() -> str:
        return re.sub(r'data-read="\d+"| at \d\d:\d\d:\d\d|, \d+ \w+ ago', "",
                      land_page._page(shop.repo, state, known))

    before, lost = page(), "The crews cannot be read: repair.db"
    assert lost not in before
    (state / "repair.db").write_bytes(b"not a database")
    (state / "crews").mkdir()
    (state / "crews" / "run-dead").write_bytes(b"")
    assert lost in page() and cards(page()) == cards(before)
    assert shop.listed().count("crew") == 0  # The list names only the crews at work.
    claim = lock_file(state / "crews" / "run-live")  # Now a crew is at work.
    assert claim
    with claim:
        said = shop.listed()
        assert said.index("git merge --ff-only") < said.index(lost), said
        assert lost in page()


def test_a_doubted_landing_needs_the_person_until_the_two_pass_together(
        shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setitem(os.environ, "GIT_CONFIG_GLOBAL", os.devnull)
    assert shop.land("cents", sys.executable, "-c", "").returncode == 0
    first, = shop.merges()
    wider = "git", "grep", "-q", "repaired", "--", "note.txt"
    assert shop.land("cents", *wider).returncode == 1
    shop.branch("words", {"words.txt": "words\n"})
    done = shop.land("words", sys.executable, "-c", "")
    newest = shop.git("rev-parse", "refs/constructicon/main")
    assert f"Do not take {newest[:12]} yet. It has {first[:12]}, which" in done.stdout, done.stdout
    state, = shop.root.glob(".constructicon/land/*")
    page = land_page._page(shop.repo, state, {})
    assert "1 landing did not pass a later command.</h1>" in page, page
    assert "waits for you" not in page, page  # The doubted command starts with git.
    shop.commit({"note.txt": "repaired\n"})
    shop.branch("wrong", {"note.txt": "wrong\n"})
    done = shop.land("wrong", *wider)
    assert done.returncode == 1 and "They pass together" in done.stdout, done.stdout + done.stderr
    said = shop.listed()
    assert "Do not take" not in said and "git merge --ff-only" in said, said


def test_the_page_replaces_no_other_file(shop: Shop, tmp_path: Path) -> None:  # noqa: F811
    notes = tmp_path / "notes.html"
    notes.write_text("mine")
    done = shop.typed("--page", str(notes))
    assert done.returncode == 2 and "is something else" in done.stderr, done.stderr
    assert notes.read_text() == "mine"
    assert shop.typed("--page", str(notes), "--list").returncode == 2


def test_only_the_newest_of_many_old_branches_are_shown(
        shop: Shop, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setitem(os.environ, "GIT_CONFIG_GLOBAL", os.devnull)
    for day in range(10, 22):
        shop.env["GIT_COMMITTER_DATE"] = f"2020-01-{day}T00:00:00Z"
        commit = shop.git("commit-tree", "main^{tree}", "-p", "main", "-m", "old\u2028one")
        shop.git("branch", f"old\u00a0{day}", commit)
    shop.git("branch", "merged", "main")
    page = land_page._page(shop.repo, tmp_path / "nothing", {})
    assert [*cards(page)][2:] == [f"old {day}" for day in range(21, 15, -1)]
    assert {*[*cards(page)][:2]} == {"basket", "cents"} and "6 more branches" in page
    assert "<h1>Nothing needs you.</h1>" in page and "The lane is free." in page
    assert cards(page)["cents"][-1] == "constructicon-land cents -- COMMAND"
    assert START not in page and not (tmp_path / "nothing").exists()
