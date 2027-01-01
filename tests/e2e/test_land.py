"""The landing command, as a developer types it: real repositories, processes and deaths."""

from __future__ import annotations

import contextlib
import copy
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import venv
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from constructicon.api import land, land_page
from constructicon.api.land import Unready, _program
from constructicon.core.errors import ContractViolation
from constructicon.substrate.gates.environment import by_uv, for_uv
from constructicon.substrate.gates.runner import _command

REPO_ROOT = Path(__file__).resolve().parents[2]
START = "from constructicon.api.land import main; main()"
# Dies at one named point, as a power cut would.
DIE_AT = """
import os
from constructicon.api import land
journal = land.SqliteJournal
def dying(path, at='effect.before_receipt_txn'):
    made = journal(path)
    made.fault_probe = lambda name: os._exit(9) if name == at else None
    return made
{patch}
land.main()
"""
# The last moments of a landing, in their order, and whether Git has the merge by then.
DEATHS = {
    "in the check": ("", False),
    "after the pass": (
        "land.SqliteJournal = lambda path: dying(path, 'completion.after_commit')", False),
    "before Git has the merge": (
        "land.SqliteJournal = lambda path: dying(path, 'effect.after_prepared_commit')", False),
    "before the receipt": ("land.SqliteJournal = dying", True),
    "before the delivery": ("land._report = lambda *_: os._exit(9)", True),
}
# Passes with a good package, and notes each time that it runs.
NEEDS = ("-c", "import conftest, os, price\nopen(os.environ['RUNS'], 'a').write('ran ')\n"
               "import dep\nassert dep.GOOD, 'the package changed'")
DIE_AFTER_ONE_REFERENCE = """
import os
from constructicon.api import land
git = land._git
def dying(cwd, *argv, **named):
    done = git(cwd, *argv, **named)
    return os._exit(9) if argv[0] == 'update-ref' else done
land._git = dying
land.main()
"""
CHECK = (sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider")
PRICE = "def price(item):\n    return {{'tea': {0}}}[item]\n"
PRICE_TEST = "from price import price\n\n\ndef test_tea():\n    assert price('tea') == {0}\n"
BASKET = {
    "basket.py": "from price import price\n\n\ndef total(items):\n"
                 "    return sum(map(price, items))\n",
    "test_basket.py": "from basket import total\n\n\ndef test_total():\n"
                      "    assert total(['tea', 'tea']) == 6\n",
}
UV_PROJECT = '[project]\nname = "shop"\nversion = "1.0"\nrequires-python = ">=3.11"\n'
UV_RUN = ("uv", "run", "--locked", "python", "-c")
# Holds the check open for as long as the named file exists.
HELD = """import os
import pathlib
import time

name = pathlib.Path(os.environ["HELD"])
if name.exists():
    name.with_suffix(".started").write_text(str(os.getpid()))
    while name.exists():
        time.sleep(0.05)
"""


class Shop:
    """A repository with two branches that each pass alone and break together."""

    def __init__(self, root: Path) -> None:
        self.root, self.repo = root, root / "my shop"
        self.repo.mkdir()
        self.env = dict(
            os.environ, HOME=str(root), USERPROFILE=str(root), HELD=str(root / "held"),
            RUNS=str(root / "runs"),
            PYTHONPATH=os.pathsep.join((str(REPO_ROOT), str(REPO_ROOT / "src"))),
            GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@test.invalid",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@test.invalid")
        self.git("init", "-q", "-b", "main")
        self.commit({"price.py": PRICE.format(3), "test_price.py": PRICE_TEST.format(3),
                     "conftest.py": HELD})
        self.branch("cents", {"price.py": PRICE.format(300),
                              "test_price.py": PRICE_TEST.format(300)})
        self.branch("basket", BASKET)

    def git(self, *argv: str, cwd: Path | None = None) -> str:
        return subprocess.run(["git", *argv], cwd=cwd or self.repo, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "change")

    def branch(self, name: str, files: dict[str, str]) -> None:
        self.git("switch", "-qc", name, "main")
        self.commit(files)
        self.git("switch", "-q", "main")

    def argv(self, branch: str, *check: str, start: str = START) -> list[str]:
        return [sys.executable, "-B", "-c", start, branch, "--", *(check or CHECK)]

    def land(self, branch: str, *check: str, start: str = START,
             cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.argv(branch, *check, start=start), cwd=cwd or self.repo, env=self.env, text=True,
            encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, capture_output=True,
            timeout=240)

    def typed(self, *argv: str, start: str = START,
              timeout: float = 240) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", "-c", start, *argv], cwd=self.repo, env=self.env, text=True,
            encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, capture_output=True,
            timeout=timeout)

    def drop(self, start: str = START) -> subprocess.CompletedProcess[str]:
        return self.typed("--drop", start=start)

    def listed(self) -> str:
        done = self.typed("--list")
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    @contextlib.contextmanager
    def held(self, *argv: str, start: str = START,
             out: int = subprocess.DEVNULL) -> Iterator[subprocess.Popen[bytes]]:
        """The command, from the start of its check until the block lets the check end."""
        held = Path(self.env["HELD"])
        held.write_text("")
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", start, *argv], cwd=self.repo, env=self.env,
            stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 120
            while not held.with_suffix(".started").exists():
                assert process.poll() is None and time.monotonic() < deadline
                time.sleep(0.05)
            yield process
        finally:
            held.unlink()  # The check outlives its command for a moment.

    def merges(self) -> list[str]:
        """The merge commits that the private repository has on its main branch."""
        authority, = self.root.glob(".constructicon/land/*/authority.git")
        return self.git("rev-list", "--merges", "refs/heads/main", cwd=authority).split()


@pytest.fixture
def shop(tmp_path: Path) -> Shop:
    return Shop(tmp_path)


def uv_project(shop: Shop, lock: bool = True) -> None:
    """Make the shop a project of uv, for a developer who has no environment."""
    (shop.repo / "pyproject.toml").write_text(UV_PROJECT, encoding="utf-8")
    for name in [*shop.env]:
        if name.startswith("UV_") or name in ("VIRTUAL_ENV", "CONDA_PREFIX"):
            del shop.env[name]
    # A test installs nothing on the computer, and the home folder of the shop has no Python.
    shop.env.update(UV_PYTHON=sys._base_executable, UV_PYTHON_DOWNLOADS="never")
    if lock:
        subprocess.run(["uv", "lock", "-q"], cwd=shop.repo, env=shop.env, check=True)
    shop.commit({})


def test_the_second_of_two_branches_that_break_together_is_refused(shop: Shop) -> None:
    before = shop.git("rev-parse", "main"), shop.git("for-each-ref", "refs/heads")
    first = shop.land("cents")
    assert first.returncode == 0, first.stdout + first.stderr
    commit, = shop.merges()
    assert f"git merge --ff-only {commit}" in first.stdout
    assert "with no sandbox" in first.stdout and "does not prove" in first.stdout
    assert re.search(r"(?m)^It took .*\d s for your command", first.stdout), first.stdout
    assert "First this checks out the merge" in first.stdout  # Nothing else says it waits.
    assert "landed earlier" not in first.stdout

    # The developer has not taken the first one yet, and it counts all the same.
    second = shop.land("basket")
    assert second.returncode == 1, second.stdout + second.stderr
    assert "assert 600 == 6" in second.stdout and "Not landed" in second.stdout
    assert f"{commit[:12]} landed earlier and is not in main yet" in second.stdout
    assert second.stdout.splitlines()[-1].startswith(
        f"To go on, merge {commit} (main and what landed on it) into basket, fix ")
    assert (shop.git("rev-parse", "main"), shop.git("for-each-ref", "refs/heads")) == before
    assert shop.git("status", "--porcelain") == ""

    shop.git("merge", "-q", "--ff-only", commit)
    assert shop.merges() == [commit]
    third = shop.land("basket")
    assert third.returncode == 1 and "merge main into basket" in third.stdout, third.stdout
    shop.git("merge", "-q", "--no-edit", "basket")  # Git alone accepts it.


@pytest.mark.parametrize("main_is", ["here", "in another worktree", "nowhere"])
def test_the_printed_command_takes_the_landing(shop: Shop, main_is: str) -> None:
    here = shop.repo
    if main_is == "in another worktree":
        here = shop.root / "agent"
        shop.git("worktree", "add", "-q", "--detach", str(here), "main")
    elif main_is == "nowhere":
        shop.git("switch", "-q", "basket")
    landed = shop.land("cents", cwd=here)
    assert landed.returncode == 0, landed.stdout + landed.stderr
    reason = "No folder has it checked out, so git merge cannot move it." in landed.stdout
    assert reason == ("git fetch" in landed.stdout) == (main_is == "nowhere"), landed.stdout
    look, take = (shlex.split(line)[1:] for line in landed.stdout.strip().splitlines()[-2:])
    assert "+    return {'tea': 300}[item]" in shop.git(*look, cwd=here)
    shop.git(*take, cwd=here)
    assert shop.git(*look, cwd=here) == ""
    assert [shop.git("rev-parse", "main")] == shop.merges()
    assert shop.git("status", "--porcelain") == shop.git("status", "--porcelain", cwd=here) == ""


def test_a_repeated_landing_and_a_second_worktree_share_one_history(shop: Shop) -> None:
    assert shop.land("cents").returncode == 0
    again = shop.land("cents")
    assert again.returncode == 0 and "Already landed" in again.stdout
    other = shop.root / "other"
    shop.git("worktree", "add", "-q", "--detach", str(other), "main")
    refused = shop.land("basket", cwd=other)
    assert refused.returncode == 1 and "assert 600 == 6" in refused.stdout
    assert len(shop.merges()) == 1


@pytest.fixture(scope="module")
def dep(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """A Python, and the one package that it has."""
    folder = tmp_path_factory.mktemp("dep") / "venv"
    venv.create(folder, with_pip=False)
    python, = folder.glob("*/python.exe" if os.name == "nt" else "*/python")
    return python, next(folder.glob("**/site-packages")) / "dep.py"


@pytest.mark.parametrize("now", ["as before", "with a package that breaks it"])
@pytest.mark.parametrize("death", DEATHS)
def test_the_command_after_a_death_checks_again(
    shop: Shop, dep: tuple[Path, Path], death: str, now: str,
) -> None:
    """A recorded pass landed after a package had changed. Only a pass of now may land."""
    python, package = dep
    package.write_text("GOOD = True\n")
    shop.env["VIRTUAL_ENV"] = str(python.parents[1])
    check, runs = (str(python), *NEEDS), Path(shop.env["RUNS"])
    patch, installed = DEATHS[death]
    if patch:
        died = shop.land("cents", *check, start=DIE_AT.format(patch=patch))
        assert died.returncode == 9, died.stdout + died.stderr
        assert runs.read_text() == "ran "
    else:
        with shop.held("cents", "--", *check) as process:
            process.kill()
            process.wait()
        while not runs.exists() or runs.read_text() != "ran ":  # It outlives its command.
            time.sleep(0.05)
    assert len(shop.merges()) == installed
    assert "  interrupted  " in shop.listed()
    if now != "as before":
        package.write_text("GOOD = False\n")
    done = shop.land("cents", *check)
    assert runs.read_text() == "ran ran "
    if now != "as before":
        assert done.returncode == 1, done.stdout + done.stderr
        assert "the package changed" in done.stdout, done.stdout
        assert ("It had landed before" in done.stdout) == installed, done.stdout
        assert len(shop.merges()) == installed
        assert installed or shop.git("for-each-ref", "refs/constructicon") == ""
        return
    assert done.returncode == 0, done.stdout + done.stderr
    commit, = shop.merges()
    assert f"git merge --ff-only {commit}" in done.stdout
    assert shop.git("rev-parse", "refs/constructicon/main") == commit


# As it was until 76cd4489: every commit of the authority had one fixed date.
FIXED_DATE = """
from constructicon.substrate.git.authority import GitAuthority
run = GitAuthority._run
GitAuthority._run = lambda self, *argv, date=None, **more: run(self, *argv, **more)
"""


@pytest.mark.parametrize("left", ["a landing", "a dropped landing", *DEATHS])
def test_an_update_goes_on_with_what_an_older_version_left(shop: Shop, left: str) -> None:
    """The same merge has another date now, so it is another commit."""
    patch, installed = DEATHS.get(left, ("", True))
    if left == "in the check":
        with shop.held("cents", "--", *CHECK, start=DIE_AT.format(patch=FIXED_DATE)) as process:
            process.kill()
    else:
        before = shop.land("cents", start=DIE_AT.format(patch=FIXED_DATE + patch))
        assert before.returncode == (9 if patch else 0), before.stdout + before.stderr
    older = shop.git("for-each-ref", "--format=%(refname) %(objectname)", "refs/constructicon")
    if left == "a dropped landing":
        assert "Dropped." in shop.drop().stdout
        installed = False
    done = shop.land("cents")
    assert done.returncode == 0, done.stdout + done.stderr
    commit, = shop.merges()
    assert not older or (commit in older) == installed
    year = shop.git("log", "-1", "--format=%cs", commit)
    assert (year == "2026-01-01") == installed, year
    # It waits like any other landing, and proves what it is.
    second = shop.land("basket")
    assert second.returncode == 1 and "assert 600 == 6" in second.stdout, second.stdout
    listed = shop.listed()
    assert listed.count("landed, waits for main") == 1 and commit[:12] in listed, listed
    shop.git("merge", "-q", "--ff-only", commit)
    assert "Tested exactly: 1." in shop.listed()


@pytest.mark.skipif(os.name == "nt", reason="Windows sends Ctrl+C to a whole console")
def test_an_interrupted_command_takes_its_check_with_it(shop: Shop) -> None:
    with shop.held("cents", "--", *CHECK) as process:
        process.send_signal(signal.SIGINT)
        assert process.wait(30) == 130
        check = int(Path(shop.env["HELD"]).with_suffix(".started").read_text())
        deadline = time.monotonic() + 120
        while Path("/proc", str(check)).exists():
            assert time.monotonic() < deadline
            time.sleep(0.05)


@pytest.mark.parametrize("patch", ["", "land.SqliteJournal = dying"],
                         ids=["with a receipt", "without a receipt"])
def test_a_dropped_landing_lands_again_only_with_a_new_pass(shop: Shop, patch: str) -> None:
    """The journal answers for the same merge. The command then checked again for ever."""
    check = sys.executable, "-c", "import os, price; assert 'BAD' not in os.environ"
    first = shop.land("cents", *check, start=DIE_AT.format(patch=patch))
    assert first.returncode == (9 if patch else 0), first.stdout + first.stderr
    commit, = shop.merges()
    assert "Dropped." in shop.drop().stdout and shop.merges() == []
    shop.env["BAD"] = "1"
    refused = shop.land("cents", *check)
    del shop.env["BAD"]
    assert refused.returncode == 1 and "\nNot landed." in refused.stdout, refused.stdout
    assert shop.merges() == [] and shop.git("for-each-ref", "refs/constructicon") == ""
    again = shop.land("cents", *check)
    assert again.returncode == 0 and "\nLanded on " in again.stdout, again.stdout + again.stderr
    assert f"git merge --ff-only {commit}" in again.stdout and shop.merges() == [commit]
    second = shop.land("basket")  # It waits like any other landing.
    assert second.returncode == 1 and "assert 600 == 6" in second.stdout, second.stdout


@pytest.mark.parametrize("undone", [
    "a landing on another branch", "a merge by hand", "a pull with a rebase"])
def test_what_the_developer_undid_does_not_wait(shop: Shop, undone: str) -> None:
    """A check had seen it on main, so the private target had it, and it came back as landed."""
    shop.branch("words", {"note.txt": "words\n"})
    if undone == "a landing on another branch":
        shop.git("branch", "develop")
        landed = shop.typed("cents", "--onto", "develop", "--", *CHECK)
        after = shop.git("rev-parse", "main")
        shop.git("merge", "-q", "--ff-only", "refs/constructicon/develop")
    else:
        after = shop.git("rev-parse", "main")
        landed = shop.land("words")
        shop.git("merge", "-q", "--ff-only", "refs/constructicon/main")
        if undone == "a merge by hand":
            shop.git("merge", "-q", "--no-edit", "cents")
        else:
            shop.commit({"price.py": PRICE.format(300), "test_price.py": PRICE_TEST.format(300)})
    assert landed.returncode == 0, landed.stdout + landed.stderr
    refused = shop.land("basket")
    assert refused.returncode == 1 and "assert 600 == 6" in refused.stdout, refused.stdout
    if undone == "a pull with a rebase":
        shop.git("switch", "-qc", "theirs", after)
        shop.commit({"theirs.txt": "theirs\n"})
        shop.git("switch", "-q", "main")
        shop.git("rebase", "-q", "theirs")  # It writes new commits, without the merge.
    else:
        shop.git("reset", "-q", "--hard", after)
    main = shop.git("rev-parse", "main")
    done = shop.land("words" if undone == "a landing on another branch" else "basket")
    assert "landed earlier" not in done.stdout + done.stderr, done.stdout + done.stderr
    if undone == "a pull with a rebase":  # It keeps the prices in cents.
        assert done.returncode == 1 and "assert 600 == 6" in done.stdout, done.stdout
        assert shop.merges() == [] and shop.git("for-each-ref", "refs/constructicon") == ""
        listed = shop.listed()
        assert "landed, dropped" in listed and "waits" not in listed, listed
    else:
        assert done.returncode == 0, done.stdout + done.stderr
        assert len(shop.merges()) == 1
        assert shop.git("rev-parse", "refs/constructicon/main^") == main
        assert "Nothing waits for" not in shop.drop().stdout


def test_the_list_says_what_became_of_every_landing(shop: Shop) -> None:
    assert shop.listed() == "Nothing has landed here.\n"
    assert not (shop.root / ".constructicon").exists()
    shop.branch("euros", {"price.py": PRICE.format(4)})
    shop.git("switch", "-q", "basket")
    shop.git("commit", "-q", "--amend", "-m", "\x1b[2Jred\t" + "x" * 500)
    shop.git("switch", "-q", "main")
    outside = sys.executable, str(shop.repo / "test_price.py")
    assert [shop.land(*typed).returncode for typed in (
        ("cents",), ("basket",), ("euros",), ("basket", *outside))] == [0, 1, 1, 2]
    state, = shop.root.glob(".constructicon/land/*")

    def everything() -> dict[object, object]:
        return {"ours": shop.git("for-each-ref"), "journal": (state / "journal.db").read_bytes(),
                "its": shop.git("for-each-ref", cwd=state / "authority.git"),
                # Its readers may leave SQLite's own two files, which hold nothing new.
                **dict.fromkeys(set(state.rglob("*")) - set(state.glob("journal.db-*")))}

    before = everything()
    shop.env["COLUMNS"] = "400"
    said = shop.listed()
    after = everything()
    assert [name for name in before.keys() | after if before.get(name, 0) != after.get(name, 0)
            ] == []
    assert "\x1b" not in said and max(map(len, said.splitlines())) == 400
    rows = [line[14:] for line in said.splitlines()]
    at = {name: shop.git("rev-parse", name)[:12] for name in ("cents", "basket", "euros")}
    assert rows[0] == f"landed, waits for main  {at['cents']} (cents) change", said
    assert "...: passed: 1 passed in " in rows[1], said
    assert rows[2].startswith(f"refused                 {at['basket']} (basket)  [2Jred xxx")
    assert "...: failed: FAILED test_basket.py::test_total - " in rows[3], said
    assert rows[3].endswith("assert 600 == 6"), said
    assert rows[4] == f"refused                 {at['euros']} (euros) change"
    assert rows[5].endswith("CONFLICT (content): Merge conflict in price.py")
    assert rows[6].startswith(f"nothing decided         {at['basket']} (basket)")
    assert "...: infrastructure_error: refused: these checks would not" in rows[7], said
    git, *take = shlex.split(said.splitlines()[-1])
    assert git == "git" and len(rows) == 13, said
    shop.git(*take)
    shop.git("branch", "-qD", "euros")
    taken = shop.listed()
    assert "  landed, in main  " in taken and "git merge" not in taken, taken
    assert f"  refused          {at['euros']} change\n" in taken, taken


def test_a_person_takes_what_they_looked_at(shop: Shop) -> None:
    assert shop.land("cents").returncode == 0
    seen, = shop.merges()
    look, take = (shlex.split(line)[1:] for line in shop.listed().strip().splitlines()[-2:])
    shop.branch("note", {"note.txt": "x"})
    assert shop.land("note", sys.executable, "-c", "").returncode == 0  # While they look.
    assert "note.txt" not in shop.git(*look)
    shop.git(*take)
    assert shop.git("rev-parse", "main") == seen and not (shop.repo / "note.txt").exists()
    assert f"git merge --ff-only {shop.merges()[0]}" in shop.listed()


def test_the_list_never_offers_what_cannot_be_taken(shop: Shop) -> None:
    died = shop.land("cents", start=DIE_AT.format(patch="land._report = lambda *_: os._exit(9)"))
    assert died.returncode == 9, died.stdout + died.stderr
    lost = shop.listed()  # It landed, and the developer's repository does not have it.
    assert "  interrupted  " in lost and "git merge" not in lost, lost
    assert shop.land("cents").returncode == 0
    waits = shop.listed()
    assert "  landed, waits for main  " in waits and "  already landed  " in waits, waits
    assert "git merge --ff-only" in waits
    at = shop.git("rev-parse", "refs/constructicon/main")
    shop.git("update-ref", "refs/constructicon/main", "basket")  # Nobody tested that one.
    assert "git merge" not in shop.listed()
    shop.git("update-ref", "refs/constructicon/main", at)
    shop.commit({"note.txt": "work on main\n"})
    moved = shop.listed()
    assert "main got other commits." in moved and "git merge" not in moved, moved
    assert "Dropped." in shop.drop().stdout
    dropped = shop.listed()
    assert "  landed, dropped  " in dropped, dropped
    assert "waits" not in dropped and "git merge" not in dropped, dropped


def test_the_list_does_not_wait_for_the_landing_that_it_shows(shop: Shop) -> None:
    shop.git("branch", "develop")
    argv = "cents", "--onto", "develop", "--", *CHECK
    with shop.held(*argv) as process:
        running = shop.listed()
        assert process.poll() is None and "  running  " in running, running
        process.kill()
        process.wait()
        died = shop.listed()
    assert "  interrupted  " in died, died
    # The next command works already, and has no run of its own yet.
    Path(shop.env["HELD"]).with_suffix(".started").unlink()
    with shop.held(*argv, start=(
            "from constructicon.api import land; from tests.e2e.test_land import HELD; "
            "land._prepare = lambda *_, **__: exec(HELD); land.main()")) as process:
        early = shop.listed()
        assert process.poll() is None and "  interrupted  " in early, early
        assert "running" not in early, early
        process.kill()
        process.wait()
    done = shop.typed(*argv)
    assert done.returncode == 0, done.stdout + done.stderr
    waits = shop.listed()
    assert "  landed, waits for develop  " in waits and "  interrupted  " in waits, waits
    assert waits.splitlines()[-1] == done.stdout.splitlines()[-1], waits
    # The proof is of another branch, so it says nothing about main.
    assert "\nmain" not in waits, waits


def another_computer(shop: Shop) -> Shop:
    """A new clone, for a developer who has another home folder and no journal."""
    there = copy.copy(shop)
    there.root = shop.root / "another computer"
    there.repo = there.root / "clone"
    there.root.mkdir()
    there.env = dict(shop.env, HOME=str(there.root), USERPROFILE=str(there.root))
    shop.git("clone", "-q", shop.repo.as_uri(), str(there.repo))
    return there


def like_github(shop: Shop) -> None:
    """GitHub refuses each new reference that names no commit, but for branches and tags."""
    hook = shop.repo / ".git/hooks/update"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text('#!/bin/sh\ncase $1 in refs/heads/*|refs/tags/*) exit 0;; esac\n'
                    'test "$(git cat-file -t "$3")" = commit\n', "utf-8", newline="\n")
    hook.chmod(0o755)


def of_the_readme(there: Shop, does: str) -> None:
    """Type the line of the README that pushes or fetches the proofs."""
    line, = re.findall(rf"^git ({does} .*origin 'refs/proofs/.*')$",
                       (REPO_ROOT / "README.md").read_text(encoding="utf-8"), re.M)
    there.git(*shlex.split(line))


def test_a_new_clone_tells_what_was_tested_from_what_was_not(shop: Shop) -> None:
    shop.branch("words", {"note.txt": "words\n"})
    shop.env.update(COLUMNS="200", VIRTUAL_ENV=sys.prefix, PATH=os.pathsep.join(
        (os.path.dirname(sys.executable), shop.env["PATH"])))
    for name in ("cents", "words"):
        assert shop.land(name, "python", *CHECK[1:]).returncode == 0
    newest, first = shop.merges()
    shop.git("merge", "-q", "--ff-only", newest)
    there = another_computer(shop)
    assert there.listed() == "Nothing has landed here.\n"
    of_the_readme(there, "fetch")

    def without_time(said: str) -> list[str]:  # The clone has no branch but main.
        return [re.sub(r"\((cents|words)\) ", "", line[14:]) if line[:1].isdigit() else line
                for line in said.splitlines()]

    exact = there.listed()
    # Two landings of the same second have no order there.
    assert sorted(without_time(exact)) == sorted(without_time(shop.listed())), exact
    assert exact.count("  landed, in main  ") == 2, exact
    assert ("\nmain: 2 commits since the first one with tested files. Tested exactly: 2. Only the "
            f"files of a tested one: 0. No proof: 0.\n    {first[:12]}  tested      python"
            ) in exact, exact
    # With which command, as a proof can be of a lint alone.
    assert re.search(rf"\n    {newest[:12]}  tested      python.* -m pytest .*: passed: ", exact)
    page = land_page._page(there.repo, there.root / "no state", {})
    assert "<summary>All 2 landings" in page and "landed, in main" in page, page

    (there.repo / "note.txt").write_text("nobody tested this\n")
    there.git("commit", "-qa", "--amend", "-m", "again")
    other = there.listed()
    assert "Tested exactly: 1. Only the files of a tested one: 0. No proof: 1.\n" in other, other
    assert f"\n    {there.git('rev-parse', 'main')[:12]}  no proof    again\n" in other, other
    assert "  landed, in main  " in other and "  landed, not in main  " in other, other
    assert "dropped" not in other, other

    there.git("reset", "-q", "--hard", newest)
    there.git("reset", "-q", "--soft", f"{first}^")
    there.git("commit", "-qm", "squash")
    files = there.listed()
    assert "\nmain: 1 commit since the first one with tested files. Tested exactly: 0." in files
    assert f"\n    {there.git('rev-parse', 'main')[:12]}  same files  squash\n" in files, files
    assert files.count("  landed, in main by its files  ") == 2, files  # It has both of them.

    there.git("switch", "-qc", "back", newest)
    there.git("revert", "--no-edit", "-m", "1", newest)
    there.git("switch", "-q", "main")
    there.git("reset", "-q", "--hard", newest)
    undone = there.land("back", *NOTES)  # It makes the files that main had once.
    assert undone.returncode == 0, undone.stdout + undone.stderr
    assert "  landed, waits for main  " in there.listed(), there.listed()
    there.git("reset", "-q", "--hard", first)  # The same files, and the landing was never there.
    assert "by its files" not in there.listed(), there.listed()


@pytest.mark.parametrize("whose", ["new", "own"])
def test_a_proof_says_nothing_about_the_computer(shop: Shop, whose: str) -> None:
    uv_project(shop, lock=False)
    packages = shop.root / "packages"
    packages.mkdir()
    shop.root /= "Ann Lee"  # Only the home folder itself says where such a name ends.
    shop.env.update(HOME=str(shop.root), USERPROFILE=str(shop.root))
    venv.create(shop.root / "venv", with_pip=False)
    python, = (shop.root / "venv").glob("*/python.exe" if os.name == "nt" else "*/python")
    own = next((shop.root / "venv").glob("**/site-packages")) / "humanize-4.1.dist-info"
    own.mkdir()
    (own / "METADATA").write_text("Metadata-Version: 2.1\nName: humanize\nVersion: 4.1\n")
    info = "shout-1.0.dist-info"
    with zipfile.ZipFile(packages / "shout-1.0-py3-none-any.whl", "w") as wheel:
        wheel.writestr(f"{info}/METADATA", "Metadata-Version: 2.1\nName: shout\nVersion: 1.0\n")
        wheel.writestr(f"{info}/WHEEL",
                       "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        wheel.writestr(f"{info}/RECORD", "")
    shop.env.update(UV_FIND_LINKS=str(packages), UV_NO_INDEX="1", COLUMNS="900",
                    VIRTUAL_ENV=str(shop.root / "venv"),
                    PATH=os.pathsep.join((str(python.parent), shop.env["PATH"])))
    shop.branch("words", {"pyproject.toml": UV_PROJECT + "dependencies = ['shout']\n"})
    done = shop.land("words", "python" if whose == "new" else str(python), "-c", (
        "import os, price; print('wrote', os.path.expanduser('~/my shop/report.xml'))"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert str(shop.root) in done.stdout and "humanize 4.1" * (whose == "new") in done.stdout
    commit, = shop.merges()
    proof = shop.git("for-each-ref", "--format=%(objectname)", land.PROOFS)
    assert shop.git("rev-parse", f"{land.PROOFS}/{proof}") == proof
    head, _, text = shop.git("cat-file", "-p", proof).partition("\n\n")
    assert re.sub(r"\d+ \+0000", "", head) == (
        f"tree {shop.git('rev-parse', f'{commit}^{{tree}}')}\nparent {commit}\n"
        "author constructicon <> \ncommitter constructicon <> ")
    first, empty, command, *how = text.splitlines()
    assert re.match(r"['\"]?python", first) and first.endswith(": passed: wrote my shop/report.xml")
    assert empty == "" and command.startswith("Command: "), command
    assert "my shop/report.xml" in command  # All of it, also when the first line cuts it.
    assert [line.partition(", with Python ")[0] for line in how] == ([
        "This ran in a new environment, from: uv pip install -r pyproject.toml", "shout 1.0",
    ] if whose == "new" else ["This ran in the developer's own environment."]), text
    assert "Lee" not in head + text and "humanize" not in text, text


@pytest.mark.parametrize(("patch", "following", "code"), [
    ("land._report = lambda *_: os._exit(9)", "basket", 1),
    ("land.SqliteJournal = dying", "cents", 0),  # Git has the merge, and nothing else is written.
], ids=["before the delivery", "before the proof"])
def test_the_next_command_brings_the_proof_that_a_death_kept_back(
    shop: Shop, patch: str, following: str, code: int,
) -> None:
    def proofs() -> str:
        return shop.git("for-each-ref", "--format=%(parent) %(objectname)", "refs/proofs")

    died = shop.land("cents", start=DIE_AT.format(patch=patch))
    assert died.returncode == 9 and proofs() == "", died.stdout + died.stderr
    assert shop.typed("cents", "--why", "--", *CHECK).returncode == 0
    assert proofs() == ""  # It moves no reference.
    done = shop.land(following)
    assert done.returncode == code, done.stdout + done.stderr
    commit, = shop.merges()
    healed = proofs()
    assert healed.startswith(f"{commit} "), healed
    # What it landed with counts, and not a later look with less.
    assert shop.land("cents", sys.executable, "-c", "").returncode == 0 and proofs() == healed
    assert "  landed, waits for main  " in shop.listed()


def test_the_proofs_of_another_computer_stay(shop: Shop) -> None:
    shop.branch("words", {"note.txt": "words\n"})
    assert shop.land("cents").returncode == 0
    like_github(shop)
    there = another_computer(shop)
    there.git("fetch", "-q", "origin", "cents:cents", "words:words")
    assert there.land("cents").returncode == there.land("words").returncode == 0
    commit, = shop.merges()  # The same merge has the same name everywhere, and two proofs.
    assert there.merges()[1] == commit
    of_the_readme(there, "push")
    shop.git("config", "fetch.prune", "true")
    there.git("config", "fetch.prune", "true")
    shop.branch("more", {"more.txt": "more\n"})
    assert shop.land("more").returncode == 0

    def proofs(shop: Shop) -> list[str]:
        return shop.git("for-each-ref", "--format=%(refname) %(parent)", "refs/proofs").splitlines()

    ours, theirs = proofs(shop), proofs(there)
    assert {*theirs} < {*ours} and len(theirs) == 2 and len(ours) == 4, ours
    assert [line.split()[1] for line in ours].count(commit) == 2, ours
    # The merge lands once more, with another command. That is the newest proof of it.
    assert "Dropped." in shop.drop().stdout
    assert shop.land("cents", sys.executable, "-c", "print('less')").returncode == 0
    assert shop.merges() == [commit] and len(proofs(shop)) == 5
    assert [*land._proofs(shop.repo)][-1] == commit
    # Somebody fetches them, and has one that is nowhere else.
    assert "Dropped." in there.drop().stdout
    assert there.land("words").returncode == 0
    of_the_readme(there, "fetch")
    assert {*proofs(shop)} < {*proofs(there)} and len(proofs(there)) == 6
    said = land._proofs(there.repo)
    assert len(said) == 4 and said[commit][2].endswith(": passed: less"), said


def test_a_proof_that_does_not_fit_its_landing_says_nothing(shop: Shop) -> None:
    assert shop.land("cents").returncode == 0
    commit, = shop.merges()
    good = land._proofs(shop.repo)
    assert [*good] == [commit] and good[commit][0] == "refs/heads/main"
    base, tree = shop.git("rev-parse", "main"), shop.git("rev-parse", f"{commit}^{{tree}}")
    shop.env["GIT_COMMITTER_DATE"] = "2099-01-01T00:00:00Z"

    def write(tree: str, *parents: str, name: str = "") -> None:
        made = shop.git("commit-tree", tree, *(
            word for parent in parents for word in ("-p", parent)), "-m", "all: passed: 9 passed")
        shop.git("update-ref", f"{land.PROOFS}/{name or made}", made)

    write(shop.git("rev-parse", "main^{tree}"), commit)  # Other files.
    write(tree, commit, base)  # Two parents.
    write(tree)  # None.
    write(tree, base)  # Of a commit that did not land.
    write(tree, commit, name=base)  # Not its own name.
    write(tree, shop.git("commit-tree", tree, "-p", base, "-p", "cents", "-m", "Merge cents"))
    shop.git("update-ref", f"{land.PROOFS}/{tree}", tree)  # No commit.
    assert land._proofs(shop.repo) == good
    write(tree, commit)  # This one fits. Nothing shows who wrote it.
    assert land._proofs(shop.repo)[commit][2] == "all: passed: 9 passed"


ORIGIN = "--onto", "origin/main", "--"
# Passes at once, and notes each time that it runs.
NOTES = sys.executable, "-c", "import os; open(os.environ['RUNS'], 'a').write('ran ')"


def with_a_remote(shop: Shop) -> Shop:
    """Give the shop a remote, and that another clone, for somebody who works there too."""
    there = copy.copy(shop)
    there.repo = shop.root / "their clone"
    shop.git("init", "-q", "--bare", "-b", "main", str(shop.root / "origin.git"))
    shop.git("remote", "add", "origin", (shop.root / "origin.git").as_uri())
    shop.git("push", "-q", "origin", "main")
    shop.git("clone", "-q", (shop.root / "origin.git").as_uri(), str(there.repo))
    return there


def to_type(said: str) -> list[list[str]]:
    """The arguments of each Git command that an answer gives to type."""
    return [shlex.split(line)[1:] for line in said.splitlines() if line.startswith("    git ")]


def test_a_branch_lands_on_what_the_remote_has_now(shop: Shop) -> None:
    there = with_a_remote(shop)
    shop.git("branch", "-q", "-u", "origin/main", "cents")  # As when it was made from there.
    shop.git("push", "-q", "origin", "cents")
    there.commit({"test_theirs.py": "def test_it():\n    pass\n"})  # Nobody here has fetched it.
    there.git("push", "-q", "origin", "main")
    now, old = there.git("rev-parse", "main"), shop.git("rev-parse", "main")
    done = shop.typed("cents", *ORIGIN, sys.executable, "-c", (
        "import subprocess\n"
        "git = lambda *argv: subprocess.check_output(['git', *argv], text=True).split()\n"
        "assert git('diff', '--name-only', 'origin/main...HEAD') == ['price.py', 'test_price.py']\n"
        "assert 'test_theirs.py' in git('ls-files')\n"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"into origin/main, which is {now[:12]} now. First" in done.stdout, done.stdout
    commit = shop.git("rev-parse", "refs/constructicon/origin/main")
    assert shop.git("rev-parse", f"{commit}^") == now and shop.git("rev-parse", "main") == old
    listed = shop.listed()
    assert "  landed, waits for origin/main  " in listed, listed
    state, = shop.root.glob(".constructicon/land/*")
    page = land_page._page(shop.repo, state, {})
    assert "1 landing waits for you" in page and f"<pre>git push origin {commit}:" in page, page
    look, push, request = to_type(done.stdout)
    assert to_type(listed) == [look, push, request], listed
    assert "theirs" not in shop.git(*look) and "'tea': 300" in shop.git(*look)
    assert "force" not in done.stdout and request[-1] == f"{commit}:refs/heads/cents", request
    shop.git(*request)
    shop.git(*push)
    for branch in ("main", "cents"):
        assert shop.git("ls-remote", "origin", f"refs/heads/{branch}").split()[0] == commit
    taken = shop.listed()
    assert "  landed, in origin/main  " in taken and to_type(taken) == [], taken


def test_a_remote_that_does_not_answer_decides_nothing(
    shop: Shop, monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_a_remote(shop)
    assert shop.typed("cents", *ORIGIN, *NOTES).returncode == 0
    before = shop.git("for-each-ref"), shop.listed()
    shop.git("remote", "set-url", "origin", (shop.root / "gone.git").as_uri())
    for argv in (("basket", *ORIGIN, *NOTES), ("--drop", *ORIGIN[:2])):
        done = shop.typed(*argv)
        assert done.returncode == 2, done.stdout + done.stderr
        assert "origin/main cannot be fetched now, so nothing was tested." in done.stderr
        assert "gone.git" in done.stderr and "Checking" not in done.stdout, done.stderr
    assert (shop.git("for-each-ref"), shop.listed()) == before
    assert Path(shop.env["RUNS"]).read_text() == "ran "
    assert shop.land("cents", *NOTES).returncode == 0  # A local branch needs no network.

    shop.git("remote", "set-url", "origin", "ssh://nobody.invalid/shop")
    monkeypatch.setenv("GIT_SSH_VARIANT", "simple")
    monkeypatch.setenv("GIT_SSH_COMMAND", shlex.join(
        (Path(sys.executable).as_posix(), "-c", "import time; time.sleep(100)")))
    monkeypatch.setattr(land, "FETCH_TIMEOUT_S", 2)
    began = time.monotonic()
    with pytest.raises(Unready, match="Git gave no answer in 2 seconds"):
        land._base(shop.repo, "origin/main")
    assert time.monotonic() - began < 60


def test_what_waits_for_a_remote_waits_only_while_it_did_not_move(shop: Shop) -> None:
    """Else a push would not keep the remote's own commits, or bring back what it took out."""
    there = with_a_remote(shop)
    order = [f"work{number}" for number in range(9)]
    for name in order:
        shop.git("switch", "-qc", name, "main")
        shop.commit({f"{name}.txt": name})
        shop.git("commit", "-q", "--amend", "-m", f"is {name}")
    shop.git("switch", "-q", "main")

    def newest() -> str:
        return shop.git("rev-parse", "refs/constructicon/origin/main")

    def theirs(*argv: str) -> None:
        there.git("fetch", "-q", "origin")
        there.git("reset", "-q", "--hard", "origin/main")
        there.git(*argv)
        there.git("push", "-q", "--force", "origin", "main")

    def squash() -> None:
        there.git("fetch", "-q", "origin")
        there.git("reset", "-q", "--hard", "origin/main")
        there.commit({"work3.txt": "work3"})
        there.git("push", "-q", "origin", "main")

    def taken_out_again() -> None:
        shop.git("push", "-q", "origin", f"{newest()}:refs/heads/main")
        theirs("reset", "-q", "--hard", "HEAD^")

    lands = iter(order)
    first = next(lands)
    assert shop.typed(first, *ORIGIN, *NOTES).returncode == 0
    for number, (what, happens, waits, forgotten) in enumerate((
        ("nothing", lambda: None, ["work0"], []),
        ("one is pushed", lambda: shop.git(
            "push", "-q", "origin", f"{newest()}^:refs/heads/main"), ["work1"], []),
        ("all are pushed", lambda: shop.git(
            "push", "-q", "origin", f"{newest()}:refs/heads/main"), [], []),
        ("a squash", squash, [], ["work3"]),
        ("another commit", lambda: theirs("commit", "-q", "--allow-empty", "-m", "theirs"),
         [], ["work4"]),
        ("an older commit", lambda: theirs("reset", "-q", "--hard", "HEAD^"), [], ["work5"]),
        ("another history", lambda: theirs("commit", "-q", "--amend", "-m", "again"),
         [], ["work6"]),
        ("a push that is taken out again", taken_out_again, ["work7"], []),
    ), 2):
        happens()
        name = next(lands)
        done = shop.typed(name, *ORIGIN, *NOTES)
        assert done.returncode == 0, (what, done.stdout + done.stderr)
        said = done.stdout.partition("has to land again:\n")[2].splitlines()
        said = [line.split(" is ")[1] for line in said if re.match(r"    \w+ is work\d$", line)]
        assert said == forgotten, (what, done.stdout)
        assert ("origin/main has moved" in done.stdout) == bool(forgotten), (what, done.stdout)
        assert "Checking the two together" not in done.stdout, (what, done.stdout)
        now = there.git("ls-remote", "origin", "refs/heads/main").split()[0]
        # The remote's own commits stay on the line of first parents.
        assert shop.git("rev-parse", f"{newest()}~{len(waits) + 1}") == now, what
        brings = shop.git("log", "--no-merges", "--format=%s", f"{now}..{newest()}").splitlines()
        assert sorted(brings) == [f"is {each}" for each in (*waits, name)], what
        assert Path(shop.env["RUNS"]).read_text() == "ran " * number, what


def test_a_branch_with_an_older_landing_lands_again_and_waits(shop: Shop) -> None:
    """As when its pull request got the landing, and something else reached main first."""
    there = with_a_remote(shop)
    shop.branch("words", {"note.txt": "words\n"})
    request = to_type(shop.typed("cents", *ORIGIN, *NOTES).stdout)[-1]
    shop.git(*request)
    there.commit({"more.txt": "x"})
    there.git("push", "-q", "origin", "main")
    now = there.git("rev-parse", "main")
    why = shop.typed("words", "--why", *ORIGIN, *NOTES)
    assert why.returncode == 0 and "origin/main has moved" in why.stdout, why.stdout + why.stderr
    assert "waits for" not in shop.listed(), shop.listed()

    again = shop.typed("cents", *ORIGIN, *NOTES)
    assert again.returncode == 0, again.stdout + again.stderr
    assert to_type(again.stdout)[-1][-1].endswith(":refs/heads/BRANCH"), again.stdout
    assert request[-1].endswith(":refs/heads/cents") and "a new name for BRANCH" in again.stdout
    shop.git("branch", "-qf", "cents", "origin/cents")  # Its author pulls.
    for name in ("cents", "words"):
        done = shop.typed(name, *ORIGIN, *NOTES)
        assert done.returncode == 0 and "has moved" not in done.stdout, done.stdout + done.stderr
    newest = shop.git("rev-parse", "refs/constructicon/origin/main")
    assert shop.git("rev-parse", f"{newest}~3") == now
    assert len(shop.git("log", "--no-merges", "--format=%h", f"{now}..{newest}").split()) == 2


def test_a_name_that_means_two_branches_is_refused(shop: Shop) -> None:
    with_a_remote(shop)
    shop.git("branch", "origin/main")
    for argv in (("cents", *ORIGIN, *NOTES), ("--drop", *ORIGIN[:2])):
        done = shop.typed(*argv)
        assert done.returncode == 2 and (
            "origin/main can mean the branch origin/main of this repository and the branch main "
            "of the remote origin.") in done.stderr, done.stdout + done.stderr
    shop.git("config", "remote.origin/main.url", "nowhere")
    with pytest.raises(Unready, match="the branch main/1 of the remote origin and the branch 1 of "
                                      "the remote origin/main"):
        land._target(shop.repo, "origin/main/1")
    shop.git("config", "--remove-section", "remote.origin/main")
    shop.git("remote", "remove", "origin")
    done = shop.typed("cents", *ORIGIN, *NOTES)
    assert done.returncode == 0, done.stdout + done.stderr
    shop.git(*to_type(done.stdout)[-1])
    assert shop.git("rev-parse", "origin/main^2") == shop.git("rev-parse", "cents")


def test_the_list_counts_what_was_tested_of_a_remote(shop: Shop) -> None:
    there = with_a_remote(shop)
    shop.branch("words", {"note.txt": "words\n"})
    for name in ("cents", "words"):
        done = shop.typed(name, *ORIGIN, *NOTES)
        assert done.returncode == 0, done.stdout + done.stderr
        if name == "cents":
            shop.git(*to_type(done.stdout)[1])
    there.git("pull", "-q")
    there.commit({"note.txt": "words\n"})  # As GitHub squashes it.
    there.git("commit", "-q", "--allow-empty", "-m", "nothing new")
    there.commit({"more.txt": "x"})
    there.git("push", "-q", "origin", "main")
    shop.git("fetch", "-q", "origin")
    shop.git("remote", "set-url", "origin", "nowhere")
    at = [commit[:12] for commit in shop.git(
        "rev-list", "--first-parent", "--reverse", "origin/main").split()[1:]]
    said = shop.listed()
    assert ("\norigin/main, as last fetched: 4 commits since the first one with tested files. "
            "Tested exactly: 1. Only the files of a tested one: 2. No proof: 1.\n"
            f"    {at[0]}  tested      python") in said, said
    assert (f"\n    {at[1]}  same files  change\n    {at[2]}  same files  nothing new\n"
            f"    {at[3]}  no proof    change\n") in said, said
    assert "  landed, in origin/main  " in said and "waits for" not in said, said
    assert "  landed, in origin/main by its files  " in said, said
    assert "\norigin/main got other commits, so Git would refuse to push " in said, said
    shop.git("remote", "set-url", "origin", (shop.root / "origin.git").as_uri())
    assert shop.typed("--drop", *ORIGIN[:2]).stdout.startswith("Dropped.")
    said = shop.listed()
    assert "  landed, in origin/main by its files  " in said and "dropped" not in said, said
    for _ in range(18):
        there.git("commit", "-q", "--allow-empty", "-m", "nothing new")
    shop.git("fetch", "-q", str(there.repo), "main:refs/remotes/origin/main")
    many = shop.listed().partition("No proof: 19.\n")[2].splitlines()
    assert many[0] == "    2 older, and then:" and many[1].startswith(f"    {at[2]}  "), many
    assert len([line for line in many if "  no proof  " in line]) == 19, many


def test_a_landing_says_that_the_local_branch_is_behind(shop: Shop) -> None:
    there = with_a_remote(shop)
    shop.git("branch", "-q", "-u", "origin/main", "main")
    there.commit({"note.txt": "theirs\n"})
    there.git("push", "-q", "origin", "main")
    behind = "main is 1 commit behind origin/main, as last fetched."
    quiet = shop.land("cents", *NOTES)
    assert quiet.returncode == 0 and "behind" not in quiet.stdout, quiet.stdout + quiet.stderr
    shop.git("fetch", "-q")
    done = shop.land("cents", *NOTES)
    assert done.returncode == 0 and done.stdout.count(behind) == 1, done.stdout + done.stderr
    assert done.stdout.index(behind) < done.stdout.index("Checking the merge of"), done.stdout
    assert "use --onto origin/main." in done.stdout, done.stdout


def test_the_module_is_the_command(shop: Shop) -> None:
    argv = shop.argv("cents")
    argv[2:4] = "-m", "constructicon.api.land"
    done = subprocess.run(argv, cwd=shop.repo, env=shop.env, text=True, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=240)
    assert done.returncode == 0 and len(shop.merges()) == 1, done.stdout + done.stderr
    assert "Already landed" in shop.land("cents").stdout


def test_a_landing_with_a_narrow_check_does_not_answer_for_a_wider_one(shop: Shop) -> None:
    shop.branch("work", {"price.py": PRICE.format(4), "narrow.py": "import price\n"})
    assert shop.land("work", sys.executable, "narrow.py").returncode == 0
    commit, = shop.merges()
    full = shop.land("work")  # Its price test still wants 3.
    assert full.returncode == 1 and "assert 4 == 3" in full.stdout, full.stdout + full.stderr
    assert "It had landed before, and what is there now does not pass this check." in full.stdout
    assert "git merge" not in full.stdout
    again = shop.land("work", sys.executable, "narrow.py")
    assert again.returncode == 0, again.stdout + again.stderr
    for said in again.stdout, shop.listed():
        assert f"Do not take {commit[:12]} yet" in said and "git merge" not in said, said
        assert " -m pytest " in said.partition("did not pass this one:")[2], said
    assert shop.merges() == [commit]
    # Another landing on top has it too. Only one that passes the wider check may be taken.
    shop.branch("words", {"note.txt": "words\n"})
    more = shop.land("words", sys.executable, "narrow.py")
    assert more.returncode == 0 and "git merge" not in more.stdout, more.stdout + more.stderr
    shop.git("switch", "-q", "work")
    shop.commit({"price.py": PRICE.format(3)})
    shop.git("switch", "-q", "main")
    repaired = shop.land("work")
    assert repaired.returncode == 0, repaired.stdout + repaired.stderr
    assert f"git merge --ff-only {shop.merges()[0]}" in repaired.stdout, repaired.stdout


def test_the_way_out_of_a_wrong_command_is_to_drop(shop: Shop) -> None:
    assert shop.land("cents").returncode == 0
    wrong = "python", "-c", "raise SystemExit(1)"
    assert shop.land("cents", *wrong).returncode == 1
    assert "Do not take" in shop.listed()
    assert shop.typed("--drop").stdout.startswith("Dropped.")
    again = shop.land("cents")
    assert again.returncode == 0 and "git merge --ff-only" in again.stdout, again.stdout


def test_a_late_answer_names_the_newest_landing(shop: Shop) -> None:
    died = shop.land("cents", start=DIE_AT.format(patch="land.SqliteJournal = dying"))
    assert died.returncode == 9, died.stdout + died.stderr
    shop.branch("words", {"note.txt": "words\n"})
    assert shop.land("words").returncode == 0
    newest, _ = shop.merges()
    done = shop.land("cents")
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"\nAlready landed on refs/constructicon/main: {newest}\n" in done.stdout
    assert f"git merge --ff-only {newest}" in done.stdout
    assert shop.git("rev-parse", "refs/constructicon/main") == newest == shop.merges()[0]


def test_work_on_main_is_checked_together_with_a_landing_that_waits(shop: Shop) -> None:
    assert shop.land("cents").returncode == 0
    commit, = shop.merges()
    shop.commit({"note.txt": "work on main\n"})
    ours = shop.git("rev-parse", "main")
    done = shop.land("basket")
    assert done.returncode == 1 and "assert 600 == 6" in done.stdout, done.stdout + done.stderr
    assert "Checking the two together first." in done.stdout
    both, first = shop.merges()  # A refused branch does not undo what passed before it.
    assert first == commit and f"merge {both} (main and " in done.stdout
    assert shop.git("rev-parse", "main") == ours
    shop.git("merge", "-q", "--ff-only", "refs/constructicon/main")
    assert shop.git("rev-parse", "main") == both
    assert shop.land("basket").returncode == 1
    # A refusal landed nothing, so a rewritten main is only a new base.
    shop.git("commit", "-q", "--amend", "-m", "again")
    assert shop.land("basket").returncode == 1


def test_the_advice_works_when_the_landing_was_never_delivered(shop: Shop) -> None:
    died = shop.land("cents", start=DIE_AT.format(patch="land._report = lambda *_: os._exit(9)"))
    assert died.returncode == 9, died.stdout + died.stderr
    commit, = shop.merges()
    shop.commit(BASKET)
    shop.branch("words", {"note.txt": "words\n"})
    stopped = shop.land("words")
    assert stopped.returncode == 2 and "assert 600 == 6" in stopped.stdout, stopped.stdout
    assert f"git merge {commit}" in stopped.stderr, stopped.stderr
    assert shop.merges() == [commit]
    shop.git("merge", "-q", "--no-edit", commit)
    shop.commit({"test_basket.py": BASKET["test_basket.py"].replace("6", "600")})
    assert shop.land("words").returncode == 0


def test_a_landing_that_was_dropped_is_not_offered_again(shop: Shop) -> None:
    died = shop.land("cents", start=DIE_AT.format(patch="land.SqliteJournal = dying"))
    assert died.returncode == 9, died.stdout + died.stderr
    dropped, = shop.merges()
    shop.commit(BASKET)
    shop.branch("words", {"note.txt": "words\n"})
    stopped = shop.land("words")
    assert stopped.returncode == 2, stopped.stdout + stopped.stderr
    assert "Start this command as you did now, with:\n    constructicon-land --drop\n" in (
        stopped.stderr), stopped.stderr
    assert shop.git("rev-parse", "refs/constructicon/main") == dropped
    said = shop.drop().stdout  # It names the developer's own commit, not the merge.
    assert "Dropped." in said and shop.git("log", "-1", "--format=    %h %s", "cents") in said
    assert shop.git("for-each-ref", "refs/constructicon") == ""  # Nobody can take it by mistake.
    assert shop.drop().stdout == "Nothing waits for main.\n"
    # The run that died had passed. Its branch does not pass on what main has now.
    done = shop.land("cents")
    assert done.returncode == 1 and "assert 600 == 6" in done.stdout, done.stdout + done.stderr
    assert dropped not in done.stdout and shop.merges() == []
    assert shop.land("words").returncode == 0


def test_a_drop_that_dies_halfway_drops_nothing(shop: Shop) -> None:
    assert shop.land("cents").returncode == 0
    commit, = shop.merges()
    assert shop.drop(DIE_AFTER_ONE_REFERENCE).returncode == 9
    assert shop.land("basket").returncode == 1
    assert [shop.git("rev-parse", "refs/constructicon/main")] == shop.merges() == [commit]
    assert "Dropped." in shop.drop().stdout
    assert shop.git("for-each-ref", "refs/constructicon") == "" and shop.merges() == []


def test_a_package_that_the_merge_dropped_cannot_make_the_check_pass(shop: Shop) -> None:
    """Found by a stranger: a fresh clone of what had landed did not have the package."""
    venv.create(shop.root / "venv", with_pip=False)
    python, = (shop.root / "venv").glob("*/python.exe" if os.name == "nt" else "*/python")
    package = next((shop.root / "venv").glob("**/site-packages")) / "humanize-4.1.dist-info"
    package.mkdir()
    (package / "METADATA").write_text("Metadata-Version: 2.1\nName: humanize\nVersion: 4.1\n")
    shop.env["VIRTUAL_ENV"] = str(shop.root / "venv")
    lock = "[[package]]\nname = 'my-shop'\n"
    shop.commit({"uv.lock": lock + "[[package]]\nname = 'humanize'\nversion = '4.1'\n"})
    shop.branch("drop", {"uv.lock": lock})
    shop.branch("more", {"price.py": PRICE.format(3) + "# more\n"})
    check = str(python), "-c", "import price"
    here = shop.land("drop", *check)
    assert here.returncode == 1, here.stdout + here.stderr
    assert "not in the lock file of the merge: humanize 4.1" in here.stdout, here.stdout
    package.rename(shop.root / "gone")
    landed = shop.land("drop", *check)
    assert landed.returncode == 0, landed.stdout + landed.stderr
    commit, = shop.merges()
    (shop.root / "gone").rename(package)
    late = shop.land("more", *check)
    assert late.returncode == 1 and "changed-files" not in late.stdout, late.stdout
    assert late.stdout.splitlines()[-1] == (
        f"To go on, merge {commit} (main and what landed on it) into more, install exactly its "
        "locked packages (with uv: uv sync), and type the same command again.")


@pytest.mark.skipif(os.name == "nt", reason="Windows does not run a script by its first line")
def test_a_program_of_an_earlier_landing_is_part_of_the_merge(shop: Shop) -> None:
    shop.git("switch", "-qc", "script", "main")
    (shop.repo / "ci.sh").write_text("#!/bin/sh\nexec python -m pytest -q\n", encoding="utf-8")
    (shop.repo / "ci.sh").chmod(0o755)
    shop.commit({})
    shop.git("switch", "-q", "main")
    shop.env["PATH"] = os.pathsep.join((os.path.dirname(sys.executable), shop.env["PATH"]))
    shop.env["VIRTUAL_ENV"] = sys.prefix
    first = shop.land("script", "./ci.sh")
    assert first.returncode == 0, first.stdout + first.stderr
    done = shop.land("cents", "./ci.sh")
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_developer_without_an_environment_can_land(shop: Shop) -> None:
    uv_project(shop)
    (shop.repo / ".venv").mkdir()  # Another system made it, so nothing in it starts here.
    (shop.repo / ".venv/pyvenv.cfg").write_text("")
    (shop.repo / "python.exe").write_text("")  # Windows looks in the current folder first.
    shop.git("reset", "-q", "--hard", "main")
    shop.branch("words", {"note.txt": "words\n"})
    shop.env["UV_PROJECT_ENVIRONMENT"] = str(shop.root / "theirs")  # A script could start uv.
    done = shop.land("words", "python", "-c", "import os, price, sys; assert sys.prefix != "
                     "sys.base_prefix and 'UV_PROJECT_ENVIRONMENT' not in os.environ")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "in a new environment, from: uv sync" in done.stdout, done.stdout


def test_a_branch_can_ask_for_a_newer_python_than_the_developers(shop: Shop) -> None:
    uv_project(shop, lock=False)
    venv.create(shop.repo / ".venv", with_pip=False)
    del shop.env["UV_PYTHON"]
    shop.branch("newer", {"pyproject.toml": UV_PROJECT.replace("3.11", "3.99")})
    done = shop.land("newer", "python", "-c", "import price")
    # No computer has that one, but uv looked for it, and did not take the developer's.
    assert done.returncode == 2, done.stdout + done.stderr
    assert "No interpreter found for Python >=3.99" in done.stdout, done.stdout


def test_a_program_that_the_project_names_need_not_be_installed(shop: Shop) -> None:
    uv_project(shop, lock=False)
    packages = shop.root / "packages"
    packages.mkdir()
    with zipfile.ZipFile(packages / "shout-1.0-py3-none-any.whl", "w") as wheel:
        info = "shout-1.0.dist-info"
        for name, words in {
            "shout.py": "def main():\n    open('price.py').close()\n",
            f"{info}/METADATA": "Metadata-Version: 2.1\nName: shout\nVersion: 1.0\n",
            f"{info}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
            f"{info}/entry_points.txt": "[console_scripts]\nshout = shout:main\n",
            f"{info}/RECORD": "",
        }.items():
            wheel.writestr(name, words)
    shop.env.update(UV_FIND_LINKS=str(packages), UV_NO_INDEX="1")
    groups = UV_PROJECT + "[dependency-groups]\nlint = ['shout']\n"
    shop.branch("words", {"pyproject.toml": groups, "note.txt": "words\n"})
    done = shop.land("words", "shout")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "--group lint" in done.stdout, done.stdout
    # One that nobody names is not looked for in the package index.
    done = shop.land("cents", "shouted")
    assert done.returncode != 0 and "uv pip install shouted" not in done.stdout, done.stdout


def test_a_program_of_the_project_on_path_is_the_merges(shop: Shop) -> None:
    """Some developers have the folder of the project's scripts on PATH. It has their branch."""
    tool = shop.root / "tool"  # As nvm and pyenv install themselves: a clone without its history.
    shop.git("switch", "-qc", "tool")
    for text in ("one", "two"):
        shop.commit({"tools/tool.txt": text})
    shop.git("clone", "-q", "--depth=1", "--branch=tool", shop.repo.as_uri(), str(tool))
    shop.git("switch", "-q", "main")
    shop.git("branch", "-qD", "tool")
    shop.env["PATH"] = os.pathsep.join(
        (str(shop.repo / "bin"), str(tool / "tools"), shop.env["PATH"]))
    (shop.repo / "bin").mkdir()
    for branch, code in (("main", 3), ("right", 0)):
        shop.git("switch", "-qC", branch)
        for name, does in (("check", f"#!/bin/sh\nexit {code}\n"),
                           ("check.cmd", f"@exit /b {code}\n")):
            (shop.repo / "bin" / name).write_text(does, encoding="utf-8", newline="")
            (shop.repo / "bin" / name).chmod(0o755)
        shop.commit({})
    shop.git("switch", "-q", "main")
    done = shop.land("right", "check")
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("lock", ["uv.lock", "no.lock"])
def test_the_environment_of_the_project_is_used_when_none_is_active(shop: Shop, lock: str) -> None:
    shop.commit({lock: "version = 1\n"})
    venv.create(shop.repo / ".venv", with_pip=False)
    packages = next((shop.repo / ".venv").glob("**/site-packages"))
    (packages / "only_there.py").write_text("")
    shop.env = {name: value for name, value in shop.env.items()
                if name not in ("VIRTUAL_ENV", "CONDA_PREFIX")}
    if lock == "no.lock":  # Conda starts every terminal like this.
        shop.env.update(CONDA_PREFIX=str(shop.root), CONDA_DEFAULT_ENV="base")
    done = shop.land("cents", "python", "-c", "import only_there, price")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "No environment is active, so this looks at " in done.stdout, done.stdout


@pytest.mark.parametrize(("made", "active", "lands"), [
    ("cache/CACHEDIR.TAG", False, False), ("cache/one/uv-receipt.toml", False, False),
    ("cache/CACHEDIR.TAG", True, True), ("cache/one/of-the-developer", False, True),
], ids=["uvx", "uv-tool", "uv-run-with", "container"])
def test_an_environment_that_uv_made_for_this_command_is_not_the_developers(
    shop: Shop, made: str, active: bool, lands: bool,
) -> None:
    """Uvx puts it first on PATH. A broken merge landed, because it has pydantic."""
    ours = shop.root / "cache/one"
    ours.mkdir(parents=True)
    (shop.root / made).write_text("")
    venv.create(shop.root / "theirs", with_pip=False)
    programs = shop.root / "theirs" / ("Scripts" if os.name == "nt" else "bin")
    shop.env = {name: value for name, value in shop.env.items()
                if name not in ("VIRTUAL_ENV", "CONDA_PREFIX")}
    shop.env["PATH"] = os.pathsep.join(
        (os.path.dirname(sys.executable), str(programs), shop.env["PATH"]))
    if active:
        shop.env["VIRTUAL_ENV"] = str(ours)
    done = shop.land("cents", "python", "-c", "import price, pydantic", start=(
        f"import sys; from constructicon.api.land import main; sys.prefix = {str(ours)!r}; main()"))
    assert done.returncode == (0 if lands else 1), done.stdout + done.stderr
    if not lands:
        assert "No module named 'pydantic'" in done.stdout, done.stdout
        assert f"the packages of your own environment, {programs}" in done.stdout, done.stdout


def test_the_command_is_not_tried_in_the_folder_of_the_developer(shop: Shop) -> None:
    shop.branch("own", {"own.py": "import price\nopen('ran.txt', 'w').close()\n"})
    shop.git("merge", "-q", "own")
    shop.branch("words", {"note.txt": "words\n"})
    done = shop.land("words", sys.executable, "-m", "own")
    assert done.returncode == 1, done.stdout  # It writes into the merge that it tests.
    assert not (shop.repo / "ran.txt").exists()


def test_a_refusal_says_what_the_checkout_does_not_have(shop: Shop) -> None:
    copy = "a new checkout of the merge, which has only committed files."
    failed = shop.land("cents", sys.executable, "-c", "import price, _version")
    assert failed.returncode == 1 and copy in failed.stdout.splitlines()[-2], failed.stdout
    writes = shop.land("cents", sys.executable, "-c", "import price; open('new.txt', 'w').close()")
    assert writes.returncode == 1 and "'new.txt'" in writes.stdout, writes.stdout
    assert copy not in writes.stdout and writes.stdout.splitlines()[-1] == (
        "To go on, let the command change no committed file, and name in .gitignore what it makes "
        "in the project's folder, commit, and type the same command again.")


def test_a_conflict_names_the_file_and_the_way_out(shop: Shop) -> None:
    shop.branch("euros", {"price.py": PRICE.format(4), "test_price.py": PRICE_TEST.format(4)})
    assert shop.land("cents").returncode == 0
    commit, = shop.merges()
    done = shop.land("euros")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "CONFLICT (content): Merge conflict in price.py" in done.stdout
    assert "100644" not in done.stdout  # Git's own list of stages is not for people.
    assert f"merge {commit} (main and what landed on it) into euros" in done.stdout


def test_two_branches_can_add_to_one_list(shop: Shop) -> None:
    # As "git merge" does in the developer's own folder, when the project asks for it.
    if tuple(map(int, shop.git("version").split()[2].split(".")[:2])) < (2, 43):
        pytest.skip("this Git cannot read attributes from a commit")
    shop.commit({".gitattributes": "CHANGES.md merge=union\n", "CHANGES.md": "# Changes\n"})
    for name in ("first", "second"):
        shop.branch(name, {"CHANGES.md": f"# Changes\n- {name}\n"})
        done = shop.land(name)
        assert done.returncode == 0, done.stdout + done.stderr
    assert shop.git("show", "refs/constructicon/main:CHANGES.md") == (
        "# Changes\n- first\n- second")


def test_a_run_that_dies_before_it_starts_does_not_block_the_next(shop: Shop) -> None:
    died = shop.land("cents", start=DIE_AT.format(
        patch="import constructicon.runtime.walker as walker\n"
              "walker.Walker._execute = lambda *_, **__: os._exit(9)"))
    assert died.returncode == 9, died.stdout + died.stderr
    authority, = shop.root.glob(".constructicon/land/*/authority.git")
    (authority / "config.lock").write_text("")  # And a Git died in the same moment.
    assert shop.land("cents").returncode == 0
    assert len(shop.merges()) == 1


def test_a_newer_release_uses_the_journal_of_an_older_one(shop: Shop) -> None:
    died = shop.land("cents", start=DIE_AT.format(
        patch="import constructicon.runtime.walker as walker\n"
              "walker.Walker._execute = lambda *_, **__: os._exit(9)"))
    assert died.returncode == 9, died.stdout + died.stderr
    source = Path(land.__file__).read_text(encoding="utf-8")
    for step in ("gates = ctx.capability", "checks = tuple("):
        assert source.count(step) == 1
        source = source.replace(step, f"assert ctx  # newer\n    {step}")
    (shop.root / "newer_land.py").write_text(source, encoding="utf-8")
    shop.env["PYTHONPATH"] += os.pathsep + str(shop.root)
    newer = START.replace("constructicon.api.land", "newer_land")
    done = shop.land("cents", start=newer)
    assert done.returncode == 0, done.stdout + done.stderr
    assert len(shop.merges()) == 1
    assert shop.land("basket", start=newer).returncode == 1


def test_the_command_takes_the_branch_and_writes_no_other_reference(shop: Shop) -> None:
    shop.git("tag", "cents", "main")
    shop.git("branch", "staging")
    shop.git("symbolic-ref", "refs/constructicon/main", "refs/heads/staging")
    heads = shop.git("for-each-ref", "refs/heads")
    landed = shop.land("cents")
    assert landed.returncode == 0 and "\nLanded on " in landed.stdout, landed.stdout
    assert shop.git("for-each-ref", "refs/heads") == heads
    assert shop.git("rev-parse", "refs/constructicon/main") == shop.merges()[0]


@pytest.mark.parametrize(("written", "reason"), [
    ("\u276f two\r\nshould cost 6".encode(), "\u276f two\nshould cost 6"),
    (b"\x90 two should cost 6", " two should cost 6"),  # Not in the code page of Windows either.
], ids=["utf-8", "not-utf-8"])
def test_the_reason_of_a_refusal_is_readable_in_any_encoding(
    shop: Shop, written: bytes, reason: str,
) -> None:
    shop.env["PYTHONIOENCODING"] = "utf-8"
    done = shop.land("cents", sys.executable, "-c",
                     f"import os, price; os.write(1, {written!r}); raise SystemExit(3)")
    assert done.returncode == 1, done.stdout + done.stderr
    assert reason in done.stdout, done.stdout


@pytest.mark.skipif(os.name != "nt", reason="only Windows starts a batch file with cmd.exe")
def test_a_batch_program_gets_its_arguments_as_they_were_typed(shop: Shop) -> None:
    """With ``add|sort``, the exit code was that of sort.exe, and a failing test landed."""
    tools = shop.root / "my tools"
    tools.mkdir()
    # As npm.cmd passes them on. A bare name finds it, as people type it.
    (tools / "npm.cmd").write_text(f'@"{sys.executable}" "%~dp0npm.py" %*\n')
    (tools / "npm.py").write_text(
        "import sys\nprint(sys.argv[1:])\nsys.exit('good' not in sys.argv)\n")
    shop.env["PATH"] = os.pathsep.join((str(tools), shop.env["PATH"]))
    given = ["test", "--", "add|sort", "a&ver", "a&exit /b 0", "^adds$", "a>out", "two words", "",
             "!x!", "last\\", "last one\\", "--name=value"]
    for name in ("npm", str(tools / "npm.cmd")):
        done = subprocess.run(_command([name, *given], shop.env["PATH"]), cwd=shop.repo,
                              text=True, capture_output=True, timeout=60)
        assert (done.returncode, done.stdout) == (1, f"{given}\n"), done.stdout + done.stderr
    for bad in ('say "a|sort"', "100%", "one\ntwo"):
        with pytest.raises(ContractViolation, match=r"npm\.CMD is a batch file"):
            _command(["npm", bad], shop.env["PATH"])
    # With quotes around every argument, this script did not know its own, and that landed.
    shop.branch("words", {"note.txt": "words\n", "ci.cmd": (
        '@if "%1"=="test" echo given %* & exit /b 7\n@echo Usage: ci test\n')})
    own = shop.land("words", "./ci.cmd", "test", "add|sort")
    assert own.returncode == 1 and 'given test "add|sort"' in own.stdout, own.stdout + own.stderr
    lost = shop.land("words", "npm", "good", "100%")
    assert lost.returncode == 2 and "npm.CMD is a batch file" in lost.stdout, lost.stdout
    good = shop.land("words", "npm", "good")
    assert good.returncode == 0, good.stdout + good.stderr


def test_a_check_that_takes_too_long_is_no_answer(shop: Shop) -> None:
    start = DIE_AT.format(patch="land.CHECK_TIMEOUT_S = 6")
    slow = sys.executable, "-c", "import price, time; print('begun', flush=True); time.sleep(99)"
    late = shop.land("cents", *slow, start=start)
    assert late.returncode == 2, late.stdout + late.stderr
    assert ": timeout\n" in late.stdout and "\nbegun\n" in late.stdout, late.stdout
    assert "took longer than 0.1 minutes" in late.stdout, late.stdout
    assert late.stdout.splitlines()[-1] == (
        "To go on, type a command that takes less time, for example with fewer tests.")
    assert "Not landed" not in late.stdout and "\nNothing was decided." in late.stdout
    listed = shop.listed()
    assert "  nothing decided  " in listed and "refused" not in listed, listed
    # The same for the check of a waiting landing with new work on main.
    assert shop.land("cents").returncode == 0
    shop.commit({"note.txt": "work on main\n"})
    both = shop.land("basket", *slow, start=start)
    assert both.returncode == 2 and "repairs" not in both.stderr, both.stdout + both.stderr
    assert "with fewer tests" in both.stdout.splitlines()[-1], both.stdout
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert land.CHECK_TIMEOUT_S == 3600 and "longer than one hour" in readme


def test_success_does_not_recompute_the_merge_for_advice(shop: Shop) -> None:
    start = """
from constructicon.api import land
git = land._git
def without_advice(folder, *args, **kwargs):
    assert args[0] != "merge-tree", "only the gate needs to compute the merge"
    return git(folder, *args, **kwargs)
land._git = without_advice
land.main()
"""
    base = shop.git("rev-parse", "main")
    done = shop.land("cents", start=start)
    assert done.returncode == 0, done.stdout + done.stderr
    result = shop.git("rev-parse", "refs/constructicon/main")
    assert shop.merges() == [result]
    assert shop.git("show", "-s", "--format=%P", result) == base + " " + shop.git(
        "rev-parse", "cents")
    assert shop.git("rev-parse", "main") == base


def test_a_refusal_does_not_advise_a_merge_that_brings_nothing(shop: Shop) -> None:
    shop.branch("euros", {"price.py": PRICE.format(4), "note.txt": "work on main\n"})
    shop.commit({"note.txt": "work on main\n"})
    alone = shop.land("euros")  # The merge has exactly the files of the branch.
    assert alone.returncode == 1 and alone.stdout.splitlines()[-1] == (
        "To go on, fix what is named above, commit, and type the same command again."), alone.stdout
    assert "--why" not in alone.stdout, alone.stdout
    shop.commit({"other.txt": "more work on main\n"})
    other = shop.land("euros")
    assert other.stdout.splitlines()[-1].startswith("To go on, merge main into euros, fix "), (
        other.stdout)


def test_changed_files_that_no_check_runs_are_named(shop: Shop) -> None:
    shop.branch("unused", {"unused.py": "X = 1\n"})
    # The command failed, so that it did not reach the changed files is no news.
    broken = shop.land("unused", sys.executable, "-c", "raise SystemExit('broken')")
    assert broken.returncode == 1 and ": failed\nbroken\n" in broken.stdout, broken.stdout
    assert "changed-files" not in broken.stdout and "unused.py" not in broken.stdout
    unseen = shop.land("unused")  # Another Python can have run it, such as one that tox made.
    assert unseen.returncode == 0 and "as tox does:\nunused.py\n" in (
        unseen.stdout.replace("\r", "")), unseen.stdout + unseen.stderr

    shop.branch("partly", {"idle.py": "X = 1\n", "price.py": PRICE.format(3) + "\nX = 1\n"})
    named = shop.land("partly")
    assert named.returncode == 0, named.stdout + named.stderr
    assert "Note: these changed Python files were not seen running:\nidle.py\n" in (
        named.stdout.replace("\r", ""))

    shop.branch("words", {"README.md": "Tea.\n"})
    words = shop.land("words")
    assert words.returncode == 0 and "changed-files" not in words.stdout
    assert "changed Python file" not in words.stdout, words.stdout
    shop.branch("whole", {"test_more.py": "def test_more(): pass\n"})
    whole = shop.land("whole")
    assert whole.returncode == 0, whole.stdout + whole.stderr
    assert "\nNote: every new or changed Python file ran.\n" in whole.stdout, whole.stdout


USD_AND_EUR = """import pytest
from price import price

@pytest.mark.parametrize("currency", ["USD", "EUR"])
def test_charge(currency):
    assert price("tea") == 3
"""
CLASS = """import unittest
from price import price

class {}(unittest.TestCase):
    def test_tea(self):
        self.assertEqual(price("tea"), 3)
"""
# What one side has, what the other one has, and what the merge leaves out.
LEFT_OUT = {
    "one parameter": (
        {"pytest.ini": "[pytest]\naddopts = -k 'not EUR'\n"}, {"test_charge.py": USD_AND_EUR},
        "test_charge.py::test_charge[EUR]"),
    "a test that skips itself": (
        {"flag.py": "ON = False\n"},
        {"test_slow.py": "import flag, pytest\n\n\ndef test_slow():\n    if not flag.ON:\n"
                         "        pytest.skip('off')\n"}, "test_slow.py::test_slow"),
    "a test that names itself": (
        {"pytest.ini": "[pytest]\nmarkers = slow\naddopts = -m 'not slow'\n"},
        {"test_price.py": PRICE_TEST.format(3) + "\n\nimport pytest\n\n\ndef test_two():\n"
                          "    pass\n\n\ntest_two = pytest.mark.slow(test_two)\n"},
        "test_price.py::test_two"),
}


@pytest.mark.parametrize("last", ["branch", "main"])
@pytest.mark.parametrize("name", LEFT_OUT)
def test_a_merge_that_leaves_out_a_test_of_one_side_is_refused(
    shop: Shop, name: str, last: str,
) -> None:
    """The first test here passed for every such merge: no test of it failed."""
    turned_off, added, lost = LEFT_OUT[name]
    shop.commit({"flag.py": "ON = True\n"})
    shop.branch("off", turned_off)
    shop.branch("new", added)
    first, second = ("off", "new") if last == "branch" else ("new", "off")
    assert shop.land(first).returncode == 0
    done = shop.land(second)
    assert done.returncode == 1, done.stdout + done.stderr
    who = "the branch" if last == "branch" else "main"
    assert f"{lost}: ran on {who} alone, but not in the merge" in done.stdout, done.stdout
    assert done.stdout.count("alone, but not in the merge") == 1, done.stdout
    assert ("make the command run what is named above there, or turn it off there, commit, and"
            in done.stdout), done.stdout


@pytest.mark.parametrize(("first", "second", "who", "repair"), [
    ("new", "off", "main alone", {"pytest.ini": "[pytest]\n"}),
    ("off", "new", "commit {:.12} alone", {"pytest.ini": "[pytest]\n"}),
    ("off", "new", "commit {:.12} alone",
     {"test_charge.py": USD_AND_EUR.replace('"USD", ', "")}),
])
def test_to_merge_main_does_not_repair_a_test_that_is_left_out(
    shop: Shop, first: str, second: str, who: str, repair: dict[str, str],
) -> None:
    """It is the usual way out of a refusal. The branch may still turn off its own test."""
    turned_off, added, lost = LEFT_OUT["one parameter"]
    shop.branch("off", turned_off)
    shop.branch("new", added)
    assert shop.land(first).returncode == 0
    commit, = shop.merges()
    who = who.format(shop.git("rev-parse", second).strip())
    shop.git("switch", "-q", second)
    shop.git("merge", "-q", "--no-edit", commit)
    shop.commit({"later.txt": "A commit after the merge.\n"})
    done = shop.land(second)
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"{lost}: ran on {who}, but not in the merge" in done.stdout, done.stdout
    shop.commit(repair)
    done = shop.land(second)
    assert done.returncode == 0, done.stdout + done.stderr


FIXTURE = "import pytest\n\n\n@pytest.fixture\ndef tea():\n    return {}\n"
KEPT = {
    "a test that only the branch knows": ({"test_old.py": None}, {"other.py": "X = 1\n"}, {}),
    "a test that the other side did not touch": (
        {"pytest.ini": "[pytest]\naddopts = --ignore=test_old.py\n"},
        {"other.py": "X = 1\n"}, {}),
    "a fixture that no test uses any more": (
        {"test_old.py": "def test_old():\n    assert 3\n"},
        {"conftest.py": FIXTURE.format("1 + 2")}, {}),
    "a test under a new name": (
        {"pytest.ini": "[pytest]\npython_files = check_*.py\n", "test_price.py": None,
         "test_old.py": None, "check_price.py": PRICE_TEST.format(3)},
        {"test_new.py": PRICE_TEST.format(3)},
        {"test_new.py": None, "check_new.py": PRICE_TEST.format(3)}),
}


@pytest.mark.parametrize("last", ["branch", "main"])
@pytest.mark.parametrize("name", KEPT)
def test_a_merge_that_leaves_out_nothing_new_lands(shop: Shop, name: str, last: str) -> None:
    def change(files: dict[str, str | None]) -> None:
        for file in [file for file, text in files.items() if text is None]:
            shop.git("rm", "-q", file)
        shop.commit({file: text for file, text in files.items() if text is not None})
    one, two, repair = KEPT[name]
    shop.commit({"conftest.py": FIXTURE.format(3),
                 "test_old.py": "def test_old(tea):\n    assert tea\n"})
    for branch, files in (("off", one), ("new", two)):
        shop.git("switch", "-qc", branch, "main")
        change(files)
    shop.git("switch", "-q", "main")
    first, second = ("off", "new") if last == "branch" else ("new", "off")
    assert shop.land(first).returncode == 0
    if repair:  # As the refusal says: merge the other one, and give the test its new place.
        assert shop.land(second).returncode == 1
        shop.git("switch", "-q", second)
        shop.git("merge", "-q", "--no-edit", *shop.merges())
        change(repair)
        shop.git("switch", "-q", "main")
    done = shop.land(second)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "alone" not in done.stdout, done.stdout


SKIP = "@pytest.mark.skip(reason='flaky')\n"
TEST = "def test_{}({}):\n    assert 3\n"
SHARED = "import pytest\n\n\nclass Shared:\n{}    def test_large(self):\n        assert 3\n"
USED = "from shared import Shared\n\n\nclass TestTea(Shared):\n    pass\n"
DOCTEST = ("def tea():\n    '''\n    >>> tea()  {}\n    3\n    '''\n    return 3\n"
           "\n\n\n\ndef milk():\n    return {}\n")
FILES = ("import glob, os, pytest\n\n\n@pytest.mark.parametrize('file', glob.glob(\n"
         "    os.path.join(os.path.dirname(__file__), 'cases', '*.txt')))\n"
         "def test_case(file):\n    if not open(file).read():\n        pytest.skip('empty')\n")
# What both sides have, what main does, what the branch does, and an option of pytest.
RIGHT = {
    "main skips an inherited test, and the branch did not touch it": (
        {"shared.py": SHARED.format(""), "test_tea.py": USED},
        {"shared.py": SHARED.format("    " + SKIP)}, {"test_tea.py": "# Tea.\n" + USED}, ()),
    "main skips a doctest, and the branch changes another function": (
        {"shop.py": DOCTEST.format("", 1)}, {"shop.py": DOCTEST.format("# doctest: +SKIP", 1)},
        {"shop.py": DOCTEST.format("", 2)}, ("--doctest-modules",)),
    "the new test runs with two parameters now, one of which is not here": (
        {"conftest.py": FIXTURE.format(3)},
        {"conftest.py": FIXTURE.replace("fixture", "fixture(params=[1, 2])").replace(
            "tea()", "tea(request)").format("request.param - 1 or pytest.skip('')")},
        {"test_new.py": TEST.format("new", "tea")}, ()),
    "the folder of the checkout is a parameter": (
        {"cases/a.txt": "3", "cases/b.txt": "", "test_case.py": FILES}, {"other.txt": "1\n"},
        {"test_case.py": FILES + "    assert file\n"}, ()),
    "main turns off a file in which the branch changes a comment": (
        {"slow/test_slow.py": "# Slow tets.\n" + TEST.format("slow", "")},
        {"conftest.py": "collect_ignore = ['slow']\n"},
        {"slow/test_slow.py": "# Slow tests.\n" + TEST.format("slow", "")}, ()),
    "main replaces open in all tests": (
        {}, {"conftest.py": "import pytest\n\n\n@pytest.fixture(autouse=True)\n"
                            "def no_files(monkeypatch):\n"
                            "    monkeypatch.setattr('builtins.open', None)\n"},
        {"test_new.py": TEST.format("new", "")}, ()),
    "main gives a function another name, and the branch changes what it does": (
        {"test_a.py": "def test_a():\n    one = 1\n\n\n\n\n    assert one\n"},
        {"test_a.py": "def test_one():\n    one = 1\n\n\n\n\n    assert one\n"},
        {"test_a.py": "def test_a():\n    one = 1\n\n\n\n\n    assert one == 1\n"}, ()),
    "each side adds a test with one name for its own system": (
        {"test_a.py": "def test_a():\n    one = 1\n\n\n\n\n    assert one\n"},
        {"test_a.py": "def test_a():\n    one = 1\n\n\n\n\n    assert one\n\n\nif 0:\n"
                      "    def test_new():\n        assert 0\n"},
        {"test_a.py": "if 1:\n    def test_new():\n        assert 1\n\n\n"
                      "def test_a():\n    one = 1\n\n\n\n\n    assert one\n"}, ()),
}


def test_a_program_can_have_the_name_of_one_of_our_checks(shop: Shop) -> None:
    program = shop.root / "bin" / ("time.cmd" if os.name == "nt" else "time")
    program.parent.mkdir()
    program.write_text("@echo okay\n" if os.name == "nt" else "#!/bin/sh\necho okay\n", "utf-8")
    program.chmod(0o755)
    shop.env["PATH"] = os.pathsep.join((str(program.parent), shop.env["PATH"]))
    done = shop.land("cents", "time")
    assert done.returncode == 0 and "\ntime: passed: okay" in done.stdout, done.stdout + done.stderr
    assert "\nIt took " in done.stdout, done.stdout
    assert "okay" in shop.listed()


@pytest.mark.parametrize("name", RIGHT)
def test_a_merge_in_which_nothing_is_lost_lands(shop: Shop, name: str) -> None:
    both, main, branch, options = RIGHT[name]
    shop.commit({"readme.txt": "Tea.\n", **both})
    shop.branch("new", branch)
    shop.commit(main)
    done = shop.land("new", *CHECK, *options)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "alone" not in done.stdout, done.stdout


@pytest.mark.parametrize(("branch", "main", "off"), [
    ({"other.txt": "1\n"}, {"test_net.py": TEST.format("net", "")},
     {"test_net.py": "import pytest\n\n\n" + SKIP + TEST.format("net", "")}),
    ({"test_own.py": TEST.format("own", "")}, {"other.txt": "1\n"},
     {"pytest.ini": "[pytest]\naddopts = --ignore=test_own.py\n"}),
])
def test_a_branch_can_turn_off_a_test_after_it_merged_main(
    shop: Shop, branch: dict[str, str], main: dict[str, str], off: dict[str, str],
) -> None:
    """The test ran in that merge, so what comes later is no accident of Git."""
    shop.branch("quiet", branch)
    shop.commit(main)
    shop.git("switch", "-q", "quiet")
    shop.git("merge", "-q", "--no-edit", "main")
    shop.commit(off)
    done = shop.land("quiet")
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_feature_that_another_branch_merged_is_asked_too(shop: Shop) -> None:
    shop.branch("feature", {"test_charge.py": USD_AND_EUR})
    shop.commit({"pytest.ini": "[pytest]\naddopts = -k 'not EUR'\n"})
    shop.git("switch", "-qc", "wave", "main")
    shop.git("merge", "-q", "--no-edit", "feature")
    done = shop.land("wave")
    assert done.returncode == 1, done.stdout + done.stderr
    feature = shop.git("rev-parse", "feature")
    assert (f"test_charge.py::test_charge[EUR]: ran on commit {feature:.12} alone, but not in the "
            "merge") in done.stdout, done.stdout


def test_a_refusal_names_only_what_a_side_changed(shop: Shop) -> None:
    three = "\n\n".join(TEST.format(name, "") for name in "abc")
    shop.commit({"slow/test_t.py": three})
    shop.branch("a", {"slow/test_t.py": three.replace("3", "4", 1)})
    shop.commit({"conftest.py": "collect_ignore = ['slow']\n"})
    done = shop.land("a")
    assert done.returncode == 1 and "test_a: ran on" in done.stdout, done.stdout
    assert "test_b" not in done.stdout and "test_c" not in done.stdout, done.stdout


def test_a_side_that_does_not_pass_alone_gives_a_note(shop: Shop) -> None:
    """Its test never ran, so nothing shows that the merge has to run it."""
    shop.branch("off", {"pytest.ini": "[pytest]\npython_files = check_*.py\n",
                        "check_price.py": PRICE_TEST.format(3), "helper.py": "X = 1\n"})
    shop.branch("new", {"test_new.py": "import helper\n\n\ndef test_new():\n    helper.X\n"})
    assert shop.land("off").returncode == 0
    done = shop.land("new")
    assert done.returncode == 0, done.stdout + done.stderr
    assert ("no side passes alone to show if they should:\n"
            "test_new.py\n") in done.stdout.replace("\r", ""), done.stdout


@pytest.mark.parametrize("last", ["branch", "main"])
def test_what_uv_runs_has_to_run_in_the_merge_too(shop: Shop, last: str) -> None:
    uv_project(shop)
    whole = {"tests/__init__.py": "", "tests/test_price.py": CLASS.format("Price")}
    shop.commit(whole | {"test_top.py": CLASS.format("Top")})
    shop.git("switch", "-qc", "off", "main")
    shop.git("rm", "-qr", "tests")
    shop.commit({})
    shop.git("switch", "-q", "main")
    shop.branch("new", {"tests/test_new.py": CLASS.format("New")})
    first, second = ("off", "new") if last == "branch" else ("new", "off")
    check = "uv", "run", "--locked", "python", "-m", "unittest"
    landed = shop.land(first, *check)
    assert landed.returncode == 0, landed.stdout + landed.stderr
    done = shop.land(second, *check)
    assert done.returncode == 1, done.stdout + done.stderr
    who = "the branch" if last == "branch" else "main"
    assert (f"tests/test_new.py::New::test_tea: ran on {who} alone, but not in the merge"
            in done.stdout), done.stdout


# A check that does something in the folder of the merge before the tests.
BEFORE = """import os, pathlib, pytest, subprocess, sys
P, TEST = pathlib.Path, pathlib.Path("tests/test_extra.py")
def new(name, text):
    P(name).parent.mkdir(parents=True, exist_ok=True)
    P(name).write_text(text)
def config(name, value):
    private = next(P.home().glob(".constructicon/land/*/authority.git"))
    subprocess.run(["git", "config", name, value], cwd=private, check=True)
{}
sys.exit(pytest.main(["-q", "-p", "no:cacheprovider"]))
"""
MADE = "new('extra.py', 'X = 1'); "  # What a build would generate.
WRONG = "snapshot-integrity: failed\nthe gate run mutated the tree it tested: "


ORDINARY = pytest.mark.skipif(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0,
                              reason="needs file modes, and a user that they count for")


@pytest.mark.parametrize("before, reason", [
    pytest.param("", "No module named 'extra'", id="module-that-nobody-committed"),
    pytest.param("new('hid/extra.py', 'X = 1'); new('hid/.gitignore', '*'); sys.path.append('hid')",
                 WRONG + "'hid/.gitignore', 'hid/extra.py'\n", id="package-that-ignores-itself"),
    pytest.param("new('.gitignore', 'extra.py'); new('tests/extra.py', 'X = 1')",
                 WRONG + "'.gitignore'\n", id="edited-gitignore"),
    pytest.param("new('tests/extra.py', 'X = 1'); next(P.home().glob("
                 "'.constructicon/land/*/authority.git/info/exclude')).write_text('extra.py')",
                 WRONG + "'tests/extra.py'\n", id="rule-outside-the-merge"),
    pytest.param("new('tests/extra.py', 'X = 1'); config('core.excludesFile', 'docs/.gitignore')",
                 WRONG + "'tests/extra.py'\n", id="rule-of-another-folder"),
    pytest.param(MADE + "new('Keep.db', ''); config('core.ignoreCase', 'true')",
                 WRONG + "'Keep.db'\n", id="rule-in-another-case", marks=pytest.mark.skipif(
                     sys.platform in ("win32", "darwin"), reason="here the case never counts")),
    # Root and Windows still list the folder, and then the file is named.
    pytest.param("new('.hid/extra.py', 'X = 1'); sys.path.append('.hid'); import extra; "
                 "os.chmod('.hid', 0)", WRONG + "'.hid", id="folder-that-cannot-be-listed"),
    pytest.param(MADE + "new('made.py', '# Another.')", WRONG + "'made.py'\n",
                 id="ignored-but-of-the-merge"),
    pytest.param("os.remove(TEST)", WRONG + "'tests/test_extra.py'\n", id="deleted-test"),
    pytest.param("new('tests/conftest.py', 'import sys; sys.modules[\"extra\"] = sys; sys.X = 1')",
                 WRONG + "'tests/conftest.py'\n", id="new-conftest"),
    pytest.param(MADE + "new('keep.gen', '')", WRONG + "'keep.gen'\n", id="negated-pattern"),
    pytest.param(MADE + "new('keep.db', ''); new('build/a/b', ''); new('build/.gitignore', '*')",
                 "", id="lands-ignored"),
    # Many tools write this file. Git would ask it first, and it is no rule of the merge.
    pytest.param(MADE + "new('cache/.gitignore', '*'); new('cache/a', '')", "",
                 id="lands-with-a-rule-of-its-own"),
    pytest.param(MADE + "new('build/a', ''); os.chmod('build', 0o444)", "",
                 id="lands-with-files-that-cannot-be-examined", marks=ORDINARY),
    pytest.param("import shutil; shutil.rmtree(os.getcwd()); sys.exit()",
                 WRONG + "'.', '.gitignore', 'conftest.py', 'docs/.gitignore', 'made.py', ...\n",
                 id="deleted-folder", marks=pytest.mark.skipif(
                     os.name == "nt", reason="Windows keeps a folder that a program works in")),
    pytest.param(MADE + "os.rename('.git', '../gone')", "", id="lands-without-git-data"),
    pytest.param(MADE + "TEST.touch()", "", id="lands-touched"),
    pytest.param(MADE + "TEST.write_bytes(TEST.read_bytes())", "", id="lands-same-bytes"),
    pytest.param(MADE + "TEST.chmod(0o755)", WRONG + "'tests/test_extra.py'\n",
                 id="executable-bit", marks=ORDINARY),
    pytest.param(MADE + "import extra, made; sys.argv.append(pytest.main(['-q'])); "
                 "sys.exit(sys.argv[-1] or os.chmod(TEST, 0))",
                 WRONG + "'tests/test_extra.py'\n", id="unreadable-file", marks=ORDINARY),
])
def test_a_check_leaves_only_new_files_that_the_merge_itself_ignores(
    shop: Shop, before: str, reason: str,
) -> None:
    shop.commit({"made.py": ""})
    shop.commit({".gitignore": "/extra.py\n/made.py\nkeep.db\nbuild/\ncache/*\n*.gen\n!keep.gen\n",
                 "docs/.gitignore": "extra.py\n"})
    shop.branch("work", {"price.py": PRICE.format(3) + "# more\n", "tests/test_extra.py":
                         "import made\nimport extra\n\n\ndef test_extra(): assert extra.X == 1\n"})
    (shop.repo / "extra.py").write_text("X = 1\n")
    done = shop.land("work", sys.executable, "-c", BEFORE.format(before))
    said = done.stdout.replace("\r", "")
    assert done.returncode == (1 if reason else 0) and reason in said, said + done.stderr
    assert said.count(": failed\n") == bool(reason), said  # Nothing else would have stopped it.


def test_a_check_works_in_a_clone_with_the_tags_of_now(shop: Shop) -> None:
    """A build makes an ignored file from Git, with a fallback for a folder without Git data."""
    shop.commit({".gitignore": "_version.py\n", "build.py": (
        "import subprocess\n"
        "said = subprocess.run(['git', 'describe', '--tags'], capture_output=True, text=True)\n"
        "open('_version.py', 'w').write(f'V = {said.stdout.strip() or \"1.0\"!r}')\n")})
    shop.git("tag", "1.0")
    test = "from _version import V\n\n\ndef test_v():\n    assert {}, V\n".format
    shop.branch("broken", {"test_v.py": test("V == '1.0'")})
    shop.branch("good", {"test_v.py": test("V.startswith('1.0-2-g')")})
    check = (sys.executable, "-c", "import runpy, pytest, sys; runpy.run_path('build.py'); "
                                   "sys.exit(pytest.main(['-q', '-p', 'no:cacheprovider']))")
    broken = shop.land("broken", *check)
    assert broken.returncode == 1 and "AssertionError: 1.0-2-g" in broken.stdout, broken.stdout
    good = shop.land("good", *check)
    assert good.returncode == 0, good.stdout + good.stderr
    shop.git("tag", "-d", "1.0")  # What a clone would see now, and not what the last one saw.
    shop.git("branch", "-f", "good", "refs/constructicon/main")
    again = shop.land("good", *check)
    assert again.returncode == 1 and "AssertionError: 1.0\n" in again.stdout, again.stdout


def test_a_check_of_what_changed_since_main_sees_the_change(shop: Shop) -> None:
    """As in CI for a pull request: main is there as it was before the merge."""
    shop.commit({"affected.py": (
        "import subprocess, sys\n"
        "names = subprocess.check_output(['git', 'diff', '--name-only', 'main...HEAD'])\n"
        "tests = [name for name in names.decode().split() if name.startswith('test_')]\n"
        "sys.exit(subprocess.call([sys.executable, '-m', 'pytest', '-q', '-p', "
        "'no:cacheprovider', *tests]) if tests else 0)\n")})
    good = shop.land("cents", sys.executable, "affected.py")
    broken = shop.land("basket", sys.executable, "affected.py")
    assert broken.returncode == 1 and "assert 600 == 6" in broken.stdout, broken.stdout
    assert good.returncode == 0 and "passed: 1 passed" in good.stdout, good.stdout + good.stderr


def test_the_checkout_is_what_git_makes_from_the_merge_alone(shop: Shop) -> None:
    """All the tags and the rules of the merge count, and no setting of the computer does."""
    shop.commit({".gitattributes": "*.crlf text eol=crlf\n", "a.crlf": "1\n", "a.csv": "1\n"})
    of_the_computer = shop.root / ".config/git"
    of_the_computer.mkdir(parents=True)
    (of_the_computer / "attributes").write_text("*.csv text eol=crlf\n")
    shop.git("tag", "-am", "one", "one")
    shop.git("tag", "tree", "main^{tree}")
    old, tree, at = (shop.git("rev-parse", name) for name in ("one", "tree", "main"))
    # As a clone keeps them: no file system has to hold two names that differ in case.
    names = {f"refs/tags/{name}": at for name in ("V1", "v1", "a\u2028b", *map(str, range(2000)))}
    names |= {"refs/tags/one": old, "refs/tags/tree": tree}
    for name in ("one", "tree"):
        (shop.repo / ".git/refs/tags" / name).unlink()
    listed = "".join(f"{names[name]} {name}\n" for name in sorted(names))
    (shop.repo / ".git/packed-refs").write_bytes(listed.encode())
    shop.git("branch", "-f", "cents", "main")
    shop.git("switch", "-q", "cents")
    shop.commit({"more.txt": "x"})
    shop.git("switch", "-q", "main")
    seen = shop.root / "seen"
    done = shop.land("cents", sys.executable, "-c", (
        "import pathlib, subprocess, sys\n"
        "git = lambda *argv: subprocess.check_output(['git', *argv])\n"
        "here = pathlib.Path.cwd()\n"
        "assert not [part for part in here.parts if part.startswith('.')], here\n"
        "assert here.is_relative_to(pathlib.Path.home() / 'constructicon-land'), here\n"
        "assert here.joinpath('a.crlf').read_bytes() == b'1\\r\\n'\n"
        "assert here.joinpath('a.csv').read_bytes() == b'1\\n'\n"
        "assert git('branch', '--show-current') == b'' and git('remote') == b''\n"
        "assert git('rev-parse', 'main') == git('rev-parse', 'HEAD^1')\n"
        "assert here.joinpath('.git/hooks').is_dir()\n"
        "assert here.joinpath('.git/info/exclude').read_bytes() == b''\n"
        "assert git('status', '--porcelain') == b''\n"
        "assert not here.joinpath('.git/objects/info/alternates').exists()\n"
        "assert all(f.stat().st_nlink == 1 for f in here.rglob('.git/**/*') if f.is_file())\n"
        f"pathlib.Path({str(seen)!r}).write_bytes(git('for-each-ref', 'refs/tags', "
        "'--format=%(objectname) %(refname)'))\n"
        "git('gc', '-q', '--prune=now'); git('update-ref', '-d', 'refs/tags/v1')\n"
    ), start=DIE_AT.format(patch=(  # Git 3 makes this format by itself.
        "from constructicon.substrate.git import authority\n"
        "authority._PINNED_ENV['GIT_DEFAULT_REF_FORMAT'] = 'reftable'")))
    assert done.returncode == 0, done.stdout + done.stderr
    assert seen.read_bytes() == listed.encode()
    state, = shop.root.glob(".constructicon/land/*")
    journal = land.SqliteJournal(state / "journal.db")
    run, = journal.run_records(limit=9)
    assert (journal.run_inputs(run.run_id) or {})["tags"] == listed  # The record has the names.


def test_no_checkout_stays_behind(shop: Shop) -> None:
    shop.commit({".gitignore": "build/\n"})
    died = shop.land("cents", start=DIE_AT.format(patch=DEATHS["after the pass"][0]))
    assert died.returncode == 9, died.stdout + died.stderr
    left, = shop.root.glob("constructicon-land/*")
    (left / "snapshots/1/dead").mkdir(parents=True)
    (left / "snapshots/1/dead/object").write_text("")
    (left / "snapshots/1/dead/object").chmod(0o444)  # As the files in .git are.
    done = shop.land("cents", sys.executable, "-c", (
        "import os, price\n"
        "assert 'dead' not in os.listdir('..')\n"
        "here = '\\\\\\\\?\\\\' * (os.name == 'nt') + os.getcwd()\n"  # Else Windows stops at 260.
        "deep = os.path.join(here, 'build', *['n' * 40] * 6)\n"
        "os.makedirs(deep)\n"
        "open(os.path.join(deep, 'file'), 'w').close()\n"
        "os.chmod(os.path.dirname(deep), 0)\n"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (shop.root / "constructicon-land").exists()


@pytest.mark.skipif(os.name == "nt", reason="Windows exports a link as a text file")
def test_a_link_counts_as_run_by_both_of_its_names(shop: Shop) -> None:
    (shop.repo / "deep").symlink_to("a/b")  # So deep/../x.py is a/x.py.
    (shop.repo / "a/b").mkdir(parents=True)
    (shop.repo / "a/b/keep.txt").write_text("")
    (shop.repo / "alias.py").symlink_to("price.py")
    shop.commit({"other.py": PRICE.format(3), "test_alias.py": "import alias\n\n\n"
                 "def test_alias():\n    assert alias.price('tea') == 3\n"})
    shop.git("switch", "-qc", "retarget")
    (shop.repo / "alias.py").unlink()
    (shop.repo / "alias.py").symlink_to("other.py")
    shop.git("commit", "-qam", "retarget")
    shop.git("switch", "-q", "main")
    link = shop.land("retarget", sys.executable, "-m", "pytest", "-q", "test_alias.py")
    assert link.returncode == 0 and "changed-files" not in link.stdout, link.stdout + link.stderr
    shop.branch("behind", {"other.py": PRICE.format(3) + "\n# Only alias.py names it.\n"})
    file = shop.land("behind", sys.executable, "-c", "import alias")
    assert file.returncode == 0 and "changed-files" not in file.stdout, file.stdout + file.stderr
    shop.branch("across", {"a/x.py": "print('across')\n"})
    folder = shop.land("across", sys.executable, "deep/../x.py")
    assert folder.returncode == 0, folder.stdout + folder.stderr


# Git has a shell everywhere. This one fails when the rule is true of the changes in the checkout.
WHEN = ("alias.when=!on() {{ for name; do test -f $name.on || return 1; done; }}; "
        "echo $(ls | grep on$) >> \"$RUNS\"; if {}; then echo why: they clash; exit 1; fi")


def _when(rule: str) -> tuple[str, ...]:
    return "git", "-c", WHEN.format(rule), "when"


def _change(shop: Shop, name: str, *more: str, at: str = "main") -> None:
    """A branch with one commit for each name."""
    shop.git("switch", "-qc", name, at)
    for each in (name, *more):
        shop.commit({f"{each}.on": ""})
        shop.git("commit", "-q", "--amend", "-m", f"Add {each}")
    shop.git("switch", "-q", "main")


def _why(shop: Shop, rule: str, branch: str = "mine",
         runs: int = land.RUNS) -> tuple[int, str, int]:
    """The exit code, what it said, and how often the command ran."""
    noted, index = Path(shop.env["RUNS"]), shop.repo / ".git/index"
    noted.write_text("")
    before = shop.git("for-each-ref"), index.read_bytes()
    done = shop.typed(branch, "--why", "--", *_when(rule),
                      start=DIE_AT.format(patch=f"land.RUNS = {runs}"),
                      timeout=1200)  # It runs the command many times.
    assert (shop.git("for-each-ref"), index.read_bytes()) == before
    return done.returncode, done.stdout + done.stderr, len(noted.read_text().splitlines())


def test_a_refused_branch_learns_which_changes_it_fails_with(shop: Shop) -> None:
    shop.env["COLUMNS"] = "200"
    shop.git("config", "log.showSignature", "true")
    _change(shop, "mine")
    shop.commit({"squash.on": ""})  # Somebody picked a landing, so it has one parent.
    shop.git("commit", "-q", "--amend", "-m", "constructicon: verified merge of squash")
    _change(shop, "merged")
    shop.git("merge", "-q", "--no-ff", "-m", "Merge merged", "merged")
    _change(shop, "older")
    assert shop.land("older", *_when("false")).returncode == 0
    _change(shop, "newest", "second", "third", at="refs/constructicon/main")  # Built on the older.
    assert shop.land("newest", *_when("false")).returncode == 0
    refused = shop.land("mine", *_when("on mine older"))
    assert refused.returncode == 1 and "type the same command with --why" in refused.stdout
    listed, private = shop.listed(), shop.merges()

    squash, older, newest = (
        (1, "is in main      constructicon: verified merge of squash"),
        (3, "waits for main  Add older"), (4, "waits for main  Add third"))
    needs = "on newest && ! on older && echo why: no older && exit 1 || on mine "
    for rule, found, runs, shown in (
        # The other half of the pair is the oldest change.
        ("on mine squash", [squash], 7, "failed mine with only change 1"),
        # It is the newest, which does not work without an earlier one.
        (needs + "newest", [newest], 7, "failed mine with only change 4"),
        # Three that fail only together.
        ("on mine newest squash", [squash, newest], 10, "failed mine with only changes 1, 4"),
        # An early break that a later change repairs is not the reason.
        ("on mine squash && ! on merged || on mine older", [older], 8,
         "passed mine with only changes 1-2"),
        # A later change needs the guilty one, so the merge fails without it too. That proves
        # nothing, and then no change is named.
        (needs + "older", [], 6, "failed the whole merge without change 3"),
    ):
        code, said, ran = _why(shop, rule)
        listed_runs = re.sub(r"(?m)^  (\w+) +\d+ s  ", r"\1 ", said).splitlines()
        assert shown in listed_runs and ran == runs, (ran, said)
        first, _, named = said.partition("\nThe whole merge fails, and passes when you leave out ")
        every = re.findall(r"^    change (\d)  (\w{12})  (.*)$", first, re.M)  # Before any run.
        rows = re.findall(r"^    change (\d)  (\w{12})  (.*)$", named, re.M)
        assert [k for k, *_ in every] == ["1", "2", "3", "4"] and {*rows} <= {*every}, said
        assert [(int(k), row) for k, _, row in rows] == found and code == (1 if found else 2), said
        assert ("No single change is proven to be the reason." in said) == (not found), said
        assert ("To go on, " in said) == bool(found), said
        for k, commit, row in rows:
            assert row.endswith("  " + shop.git("log", "-1", "--no-show-signature", "--format=%s",
                                                commit)), said
            assert f"passed the whole merge without change {k}" in listed_runs or (
                f"passed mine with only changes 1-{int(k) - 1}" in listed_runs), said
        for size, *ends in re.findall(
                r"the last of (\d) commits: git log (\w+)\.\.(\w+)$", first, re.M):
            assert shop.git("rev-list", "--count", "..".join(ends)) == size, said
        assert ("the last of 3 commits" in named) == (newest in found), said
        assert ("\n    why: they clash\n" in said) == bool(found), said
    assert (shop.listed(), shop.merges()) == (listed, private)

    code, said, ran = _why(shop, "on mine merged", runs=6)
    assert code == 2 and "proven to be the reason in 6 runs." in said and ran == 4, said
    assert "at most 6 times in all" in said, said
    assert f"at most {land.RUNS} times" in (REPO_ROOT / "README.md").read_text(encoding="utf-8")


def test_a_search_says_what_it_cannot_know(shop: Shop) -> None:
    _change(shop, "mine")
    shop.git("switch", "-q", "mine")
    shop.commit({"price.py": PRICE.format(300)})
    shop.git("switch", "-q", "main")
    shop.commit({"first.on": ""})
    # A result that comes and goes: only the first run fails.
    code, said, ran = _why(shop, "test $(wc -l < $RUNS) -eq 1")
    assert code == 2 and "No single change is proven to be the reason." in said and ran == 4, said
    assert "s  the whole merge again\n" in said and "leave out" not in said, said
    shop.commit({"price.py": PRICE.format(4), "second.on": ""})
    shop.commit({"price.py": PRICE.format(3), "third.on": ""})
    # With the second change the branch conflicts, unless the third is there too. And the command
    # sees the history of the branch, as in a landing.
    code, said, ran = _why(shop, "git log main..HEAD | grep -q 'Add mine' && on third")
    assert code == 2 and "s  mine with only changes 1-2: these changes conflict\n" in said, said
    assert "No single change is proven to be the reason." in said and ran == 4, said
    code, said, ran = _why(shop, "on first")
    assert code == 2 and "does not pass the command without mine either:" in said and ran == 2, said

    _change(shop, "lands")
    _change(shop, "inside", at="lands")
    code, said, ran = _why(shop, "false", "lands")
    assert code == 0 and "\nTo land it, type the same command" in said and ran == 1, said
    assert "Nothing has landed here." in shop.listed()
    assert shop.land("lands", *_when("false")).returncode == 0
    code, said, ran = _why(shop, "false", "lands")
    assert code == 0 and said.endswith("The whole merge passes now. This landed nothing.\n"), said
    code, said, ran = _why(shop, "on inside lands && echo why: both", "inside")  # It has the other.
    assert code == 1 and "inside alone, without the other changes, fails too:\n\n    why: " in said
    assert "inside and 1 other change:" in said and "To go on" not in said and ran == 3, said
    shop.commit({"price.py": PRICE.format(5)})
    code, said, ran = _why(shop, "true")
    assert code == 2 and "same command without --why first" in said and ran == 0, said
    assert "Dropped." in shop.drop().stdout
    code, said, ran = _why(shop, "true")
    assert code == 2 and "gave no answer on the whole merge" in said and ran == 0, said
    for typed in ("--list", "--drop"):
        assert shop.typed(typed, "--why").returncode == 2


def test_others_land_and_drop_while_a_search_works(shop: Shop) -> None:
    """The search holds nobody up, and answers about the commits that it began with. Somebody
    drops what landed before its first run, and lands other work, in which Git tidies up, during
    that run."""
    shop.git("merge", "-q", "--no-ff", "-m", "Merge cents", "cents")
    for name in ("first", "other"):
        shop.branch(name, {f"{name}.txt": ""})
    passes = _when("false")
    assert shop.land("first", *passes).returncode == 0
    search = "basket", "--why", "--", *CHECK
    alone = shop.typed(*search)
    assert alone.returncode == 1 and "without change 1\n" in alone.stdout, alone.stdout
    authority, = shop.root.glob(".constructicon/land/*/authority.git")
    shop.git("repack", "-q", "-d", cwd=authority)  # Git tidies up with the second pack.
    for name, value in (("fetch.unpackLimit", "1"), ("gc.autoPackLimit", "1"),
                        ("gc.autoDetach", "false"), ("gc.pruneExpire", "now")):
        shop.git("config", name, value, cwd=authority)
    drops = f"""
import subprocess, sys
from constructicon.api import land
room = land._room
def dropped(state):
    subprocess.run([sys.executable, '-c', {START!r}, '--drop'], check=True, capture_output=True)
    return room(state)
land._room = dropped
land.main()
"""
    said = shop.root / "said"
    with said.open("wb") as out, shop.held(*search, start=drops, out=out.fileno()) as working:
        assert shop.drop().stdout == "Nothing waits for main.\n"
        done = shop.land("other", *passes)
        assert done.returncode == 0, done.stdout + done.stderr
        assert working.poll() is None
    assert working.wait(240) == 1

    def plain(text: str) -> str:
        return re.sub(r" +\d+ s |[\d.]+s", "", text.replace("\r", ""))

    assert plain(said.read_text("utf-8")) == plain(alone.stdout)
    names = shop.git("ls-tree", "--name-only", "refs/constructicon/main").split()
    assert "other.txt" in names and "first.txt" not in names
    assert not (shop.root / "constructicon-land").exists()


def test_a_change_that_is_taken_out_takes_its_attributes_with_it(shop: Shop) -> None:
    _change(shop, "mine")
    shop.git("switch", "-q", "mine")
    shop.commit({"price.py": PRICE.format(300)})
    shop.git("switch", "-q", "main")
    shop.commit({"price.py": PRICE.format(4)})
    shop.commit({"price.py": PRICE.format(5), "union.on": "",
                 ".gitattributes": "price.py merge=union\n"})
    # Without the second change nobody could merge the branch, so it is not proven to be the reason.
    code, said, ran = _why(shop, "on mine union")
    assert code == 2 and "s  mine with only change 1: these changes conflict\n" in said, said
    assert "leave out" not in said and ran == 3, said


def test_the_first_screen_of_the_readme_does_what_it_says(tmp_path: Path) -> None:
    bash = shutil.which("bash", path=os.pathsep.join(
        (*(str(Path(git).parents[1] / "bin") for git in [shutil.which("git")] if git),
         os.environ["PATH"])))
    if bash is None:
        pytest.skip("no Bash here")
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    story = readme.split("## See it refuse", 1)[1].split("```bash\n", 1)[1].split("```", 1)[0]
    python = Path(sys.executable).as_posix()
    # Not the release on GitHub, but this one: the three words are --from, address and name.
    start = f'uvx() {{ shift 3; "{python}" -B -c "{START}" "$@"; }}\n'
    script = tmp_path / "story.sh"
    script.write_text(start + story + "echo exit $?\ngit merge -q --no-edit cents\n"
                      "git merge -q --no-edit basket && echo Git accepts it\n",
                      "utf-8", newline="\n")
    env = Shop(tmp_path).env
    env["PATH"] = os.pathsep.join((str(Path(sys.executable).parent), env["PATH"]))
    done = subprocess.run([bash, script.name], cwd=tmp_path, env=env, text=True, encoding="utf-8",
                          errors="replace", stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=240)
    said = done.stdout
    assert said.index("python checks.py: passed\n") < said.index("Landed on ") < said.index(
        "python checks.py: failed\n"), said + done.stderr
    for line in ("AssertionError: two should cost 6 dollars", "exit 1", "Git accepts it",
                 "Not landed. This command changed none of your branches or files."):
        assert line in said, said + done.stderr


def test_a_git_alias_does_not_redirect_the_private_repository(shop: Shop) -> None:
    before = shop.git("for-each-ref", "refs/heads")
    shop.env["GIT_DIR"] = str(shop.repo / ".git")
    shop.env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = str(shop.repo / ".git/objects")
    landed = shop.land("cents", sys.executable, "-c", (
        "import os; assert not [n for n in os.environ if n[:4] == 'GIT_' and 'DIR' in n]"))
    del shop.env["GIT_DIR"], shop.env["GIT_ALTERNATE_OBJECT_DIRECTORIES"]
    assert landed.returncode == 0, landed.stdout + landed.stderr
    assert shop.git("for-each-ref", "refs/heads") == before and len(shop.merges()) == 1


def test_the_usual_ways_to_start_pytest_all_work(shop: Shop) -> None:
    # Pytest writes a cache unless it is told not to, and that is not the merge's fault.
    python = os.path.relpath(sys.executable, shop.repo) if (
        Path(sys.executable).drive == shop.repo.drive) else sys.executable
    done = shop.land("cents", python, "-m", "pytest", "-q")
    assert done.returncode == 0, done.stdout + done.stderr
    clears = shop.land("cents", sys.executable, "-c", "import price; print('\x1b[2J0 tests')")
    assert clears.returncode == 0 and "\x1b" not in clears.stdout, clears.stdout
    assert "passed:  [2J0 tests\n" in clears.stdout, clears.stdout
    shop.branch("strict", {"pytest.ini": "[pytest]\nfilterwarnings = error\n",
                           "test_more.py": "def test_more(): pass\n"})
    done = shop.land("strict")
    assert done.returncode == 0, done.stdout + done.stderr


def test_python_means_python3_where_only_that_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    program = tmp_path / ("python3.exe" if os.name == "nt" else "python3")
    program.touch(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(land, "_git", lambda *_: "")  # The merge declares nothing.
    assert _program(tmp_path, ("main",), "python") == "python3"
    with pytest.raises(Unready, match="no program 'pytest'"):
        _program(tmp_path, ("main",), "pytest")


def test_poetry_run_takes_the_two_dashes_away(shop: Shop) -> None:
    shop.branch("words", {"note.txt": "words\n"})
    done = subprocess.run(
        [sys.executable, "-B", "-c", START, "words", sys.executable, "-m", "pytest", "-q", "-p",
         "no:cacheprovider"], cwd=shop.repo, env=shop.env, text=True, stdin=subprocess.DEVNULL,
        capture_output=True, timeout=240)
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_command_that_names_the_working_folder_is_refused(shop: Shop) -> None:
    shop.branch("setting", {"setting.txt": "bad\n"})
    done = shop.land("setting", sys.executable, str(shop.repo / "test_price.py"))
    assert done.returncode == 2 and "names a working copy" in done.stdout, done.stdout
    done = shop.land("setting", "uv", "run", f"--project={shop.repo}", "python", "-c", "")
    assert done.returncode == 2 and "names a working copy" in done.stdout, done.stdout
    # The check never ran, so that it did not reach the changed files is no news.
    done = shop.land("cents", sys.executable, str(shop.repo / "test_price.py"))
    assert done.returncode == 2 and "changed-files" not in done.stdout, done.stdout


def test_uv_takes_nothing_from_the_developer_or_another_project(shop: Shop) -> None:
    """The scoreboard has the active environment. These are the other ways in."""
    uv_project(shop)
    theirs, other = shop.root / "theirs", shop.root / "other"
    venv.create(theirs, with_pip=False)
    packages = next(theirs.glob("**/site-packages"))
    (packages / "only_there.py").write_text("")
    programs = theirs / ("Scripts" if os.name == "nt" else "bin")
    (programs / ("only-there.exe" if os.name == "nt" else "only-there")).touch(0o755)
    other.mkdir()
    (other / "pyproject.toml").write_text(UV_PROJECT)
    (other / "env").write_text(f"ONLY_THERE=1\nPYTHONPATH='{packages.as_posix()}'\n")
    ways = {
        "UV_ENV_FILE": str(other / "env"), "UV_OF_NEXT_YEAR": "1",
        **dict.fromkeys(("CONDA_PREFIX", "UV_PYTHON", "UV_PROJECT_ENVIRONMENT"), str(theirs)),
        **dict.fromkeys(("UV_PROJECT", "UV_WORKING_DIR", "UV_WORKING_DIRECTORY"), str(other)),
        **dict.fromkeys(("UV_NO_PROJECT", "UV_NO_SYNC", "UV_FROZEN", "UV_NO_DEV"), "1")}
    shop.env.update(
        ways, VIRTUAL_ENV=str(theirs), UV_HTTP_TIMEOUT="77",
        PATH=os.pathsep.join((str(programs), shop.env["PATH"])),
        PYTHONPATH=os.pathsep.join((shop.env["PYTHONPATH"], str(packages))))
    done = shop.land("cents", *UV_RUN, "\n".join((
        "import importlib.util, os, price, shutil, sys",
        "assert os.path.samefile(sys.prefix, '.venv'), sys.prefix",
        "assert os.path.samefile(os.environ['VIRTUAL_ENV'], '.venv')",
        "assert not importlib.util.find_spec('only_there') and not shutil.which('only-there')",
        "start, = os.environ['PYTHONPATH'].split(os.pathsep)  # Only what this command put there.",
        "made = {'sitecustomize.py', '_constructicon_start.py', 'notes'}",
        "assert {*os.listdir(start)} - {'__pycache__'} == made, start",
        f"left = os.environ.keys() & {{*{list(ways)}}}",
        "assert not left and 'ONLY_THERE' not in os.environ, left",
        "assert os.environ['UV_HTTP_TIMEOUT'] == '77'")))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "test_price.py\n" in done.stdout.replace("\r", ""), done.stdout  # Only that did not run.


def test_uv_keeps_its_settings_without_the_folders_of_an_environment(tmp_path: Path) -> None:
    conda = tmp_path / "conda"
    (conda / "conda-meta").mkdir(parents=True)

    def left(**given: str) -> dict[str, str]:
        return for_uv(("uv", "run"), given, tmp_path / "merge", shares_history=lambda _: False)

    settings = dict.fromkeys((
        "HTTPS_PROXY", "UV_CACHE_DIR", "UV_CONFIG_FILE", "UV_EXCLUDE_NEWER", "UV_FIND_LINKS",
        "UV_INDEX", "UV_INDEX_SHOP_PASSWORD", "UV_KEYRING_PROVIDER", "UV_NO_MANAGED_PYTHON",
        "UV_OFFLINE", "UV_PYTHON_DOWNLOADS", "UV_PYTHON_INSTALL_MIRROR", "UV_SYSTEM_CERTS"), "x")
    places = str(conda), str(conda / "Library/bin"), str(tmp_path / "kept"), str(conda / "bin")
    assert left(PATH=os.pathsep.join(places), UV_PYTHON=str(conda / "bin/python"), **settings) == {
        "PATH": str(tmp_path / "kept"), **settings}
    assert left(UV_PYTHON="3.12", VIRTUAL_ENV="") == {"UV_PYTHON": "3.12"}
    paths = os.pathsep.join(("src", str(tmp_path)))  # The first is a folder of the merge.
    assert left(PYTHONPATH=paths) == {"PYTHONPATH": "src"}
    for name in ("VIRTUAL_ENV", "CONDA_PREFIX"):  # An active one, whatever is in it.
        assert left(**{name: str(tmp_path / "own"), "PATH": str(tmp_path / "own/bin")}) == {}
    assert by_uv(("uv", "run")) and by_uv((str(tmp_path / "uv.exe"), "run", "pytest"))
    assert not any(map(by_uv, (("tools/uv", "run"), ("uv", "tool", "run"), ("uvx", "run"))))


def test_a_lock_file_that_does_not_fit_is_refused_with_the_reason_of_uv(shop: Shop) -> None:
    uv_project(shop)
    shop.branch("newer", {"pyproject.toml": UV_PROJECT.replace("3.11", "3.11.1")})
    done = shop.land("newer", *UV_RUN, "import price")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "`uv.lock` needs to be updated" in done.stdout, done.stdout
    assert "Not landed" in done.stdout and "fix what is named above" in done.stdout, done.stdout
    # Without --locked uv repairs the file. With this setting it only used the old one, and a
    # merge that forgot a package landed.
    shop.env["UV_FROZEN"] = "1"
    done = shop.land("newer", "uv", "run", "python", "-c", "import price")
    assert done.returncode == 1 and "the tree it tested: 'uv.lock'\n" in done.stdout, done.stdout
    assert done.stdout.endswith("\nTo go on, run uv lock in the folder of uv.lock, commit, and "
                                "type the same command again.\n"), done.stdout


def test_the_cache_of_python_is_there_and_is_no_change(shop: Shop) -> None:
    shop.env.pop("PYTHONDONTWRITEBYTECODE", None)
    old = f"__pycache__/price.{sys.implementation.cache_tag}.pyc"
    shop.commit({old: "from another computer"})
    shop.branch("words", {"note.txt": "words\n"})
    done = shop.land("words", sys.executable, "-c", "import pathlib, price, sys; "
                     "assert b'another' not in pathlib.Path(price.__cached__).read_bytes()")
    assert done.returncode == 0, done.stdout + done.stderr


def test_only_what_uv_makes_needs_no_line_in_gitignore(shop: Shop) -> None:
    uv_project(shop, lock=False)
    shop.env["UV_CACHE_DIR"] = ".uv-cache"
    run = ("uv", "run", "python", "-c")
    make = ("import os, pathlib\nfor file in map(pathlib.Path, {!r}.split()):\n"
            "    file.parent.mkdir(parents=True, exist_ok=True)\n    file.write_text('*')\n"
            "assert {{'.venv', '.uv-cache', 'uv.lock'}} <= {{*os.listdir()}}")
    made = shop.land("cents", *run, make.format(
        "hid/.gitignore hid/extra.py build/library/made.txt"))
    assert made.returncode == 1, made.stdout + made.stderr
    new = "'build/library/made.txt', 'hid/.gitignore', 'hid/extra.py'"
    assert f"the tree it tested: {new}\n" in made.stdout, made.stdout
    done = shop.land("cents", *run, make.format(
        "build/lib/shop.py src/shop.egg-info/PKG-INFO .pdm-build/.gitignore __pycache__/price.pyc"))
    assert done.returncode == 0, done.stdout + done.stderr
    # But the lock file of the merge must fit it, or it is a change like any other.
    shop.branch("locked", {"uv.lock": "version = 1\nrequires-python = '>=3.12'\n"})
    done = shop.land("locked", *run, "import price")
    assert done.returncode == 1 and "the tree it tested: 'uv.lock'\n" in done.stdout, done.stdout


def test_the_reason_is_plain_when_nothing_can_be_decided(shop: Shop) -> None:
    for argv, reason in (
        (("cents", "uv", "tool", "run", "pytest"), "start with uv run or with the program itself"),
        (("nowhere",), "no branch 'nowhere'"),
        (("cents", "no-such-program"), "no program 'no-such-program'"),
    ):
        done = shop.land(*argv)
        assert done.returncode == 2 and reason in done.stderr, done.stderr
        assert "uv run constructicon-land" not in done.stderr, done.stderr
    for typed, reason in (
        ("cents other -- pytest -q", "unknown: other"),
        ("cents --onto mian -- pytest", "no branch 'mian' to land on"),
        ("cents --onto Main -- pytest", "no branch 'Main' to land on"),  # Windows finds it.
        ("cents --onto= -- pytest", "no branch '' to land on"),
    ):
        done = subprocess.run([sys.executable, "-B", "-c", START, *typed.split()], cwd=shop.repo,
                              env=shop.env, text=True, capture_output=True, timeout=240)
        assert done.returncode == 2 and reason in done.stderr, done.stderr
    broken = shop.land("cents", start=DIE_AT.format(patch="land._prepare = None"))
    assert broken.returncode == 2 and "TypeError" in broken.stderr, broken.stderr
    shop.git("clone", "-q", "--depth", "1", shop.repo.as_uri(), str(shop.root / "shallow"))
    shallow = shop.land("main", cwd=shop.root / "shallow")
    assert shallow.returncode == 2 and "git fetch --unshallow" in shallow.stderr
    shop.git("update-index", "--add", "--cacheinfo", f"160000,{shop.git('rev-parse', 'main')},sub")
    tree = shop.git("write-tree")
    shop.git("reset", "-q")
    shop.git("branch", "modules", shop.git("commit-tree", tree, "-p", "main", "-m", "sub"))
    modules = shop.land("modules")
    assert modules.returncode == 2 and "submodules are not supported" in modules.stderr
    shop.git("update-ref", "refs/heads/main", "modules")  # The branch itself has none.
    modules = shop.land("cents")
    assert modules.returncode == 2 and "submodules are not supported" in modules.stderr
