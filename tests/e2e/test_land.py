"""The landing command, as a developer types it: real repositories, processes and deaths."""

from __future__ import annotations

import contextlib
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
import venv
from collections.abc import Iterator
from pathlib import Path

import pytest

from constructicon.api import land
from constructicon.api.land import Unready, _program

REPO_ROOT = Path(__file__).resolve().parents[2]
START = "from constructicon.api.land import main; main()"
# Dies at one named point, as a power cut would.
DIE_AT = """
import os
from constructicon.api import land
journal = land.SqliteJournal
def dying(path):
    made = journal(path)
    made.fault_probe = lambda name: os._exit(9) if name == 'effect.before_receipt_txn' else None
    return made
{patch}
land.main()
"""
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

    def typed(self, *argv: str, start: str = START) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", "-c", start, *argv], cwd=self.repo, env=self.env, text=True,
            encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, capture_output=True,
            timeout=240)

    def drop(self, start: str = START) -> subprocess.CompletedProcess[str]:
        return self.typed("--drop", start=start)

    def listed(self) -> str:
        done = self.typed("--list")
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    @contextlib.contextmanager
    def held(self, *argv: str) -> Iterator[subprocess.Popen[bytes]]:
        """The command, from the start of its check until the block lets the check end."""
        held = Path(self.env["HELD"])
        held.write_text("")
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", START, *argv], cwd=self.repo, env=self.env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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


def test_the_second_of_two_branches_that_break_together_is_refused(shop: Shop) -> None:
    before = shop.git("rev-parse", "main"), shop.git("for-each-ref", "refs/heads")
    first = shop.land("cents")
    assert first.returncode == 0, first.stdout + first.stderr
    commit, = shop.merges()
    assert f"git merge --ff-only {commit}" in first.stdout
    assert "with no sandbox" in first.stdout and "does not prove" in first.stdout
    assert "landed earlier" not in first.stdout

    # The developer has not taken the first one yet, and it counts all the same.
    second = shop.land("basket")
    assert second.returncode == 1, second.stdout + second.stderr
    assert "assert 600 == 6" in second.stdout and "Not landed" in second.stdout
    assert f"{commit[:12]} landed earlier and is not in main yet" in second.stdout
    assert f"To go on, merge {commit} into basket, fix " in second.stdout
    assert f"merge {commit} into basket" in second.stdout.splitlines()[-1]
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
    git, *take = shlex.split(landed.stdout.strip().splitlines()[-1])
    assert git == "git"
    shop.git(*take, cwd=here)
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


@pytest.mark.parametrize("ending", [
    "kill", pytest.param("interrupt", marks=pytest.mark.skipif(
        os.name == "nt", reason="Windows sends Ctrl+C to a whole console")),
])
def test_a_command_that_dies_in_its_check_finishes_the_same_run(shop: Shop, ending: str) -> None:
    with shop.held("cents", "--", *CHECK) as process:
        if ending == "kill":
            process.kill()
            process.wait()
        else:
            process.send_signal(signal.SIGINT)
            assert process.wait(30) == 130
            check = int(Path(shop.env["HELD"]).with_suffix(".started").read_text())
            deadline = time.monotonic() + 120
            while Path("/proc", str(check)).exists():  # Its check goes with it.
                assert time.monotonic() < deadline
                time.sleep(0.05)
    done = shop.land("cents")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Finishing the run that was interrupted." in done.stdout
    assert len(shop.merges()) == 1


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
    assert git == "git" and len(rows) == 12, said
    shop.git(*take)
    shop.git("branch", "-qD", "euros")
    taken = shop.listed()
    assert "  landed, in main  " in taken and "git merge" not in taken, taken
    assert f"  refused          {at['euros']} change\n" in taken, taken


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
        time.sleep(land.LEASE_TTL_S)  # No heartbeat comes while a check runs.
        running = shop.listed()
        assert process.poll() is None and "  running  " in running, running
        process.kill()
        process.wait()
        died = shop.listed()
    assert "  interrupted  " in died, died
    done = shop.typed(*argv)
    assert done.returncode == 0, done.stdout + done.stderr
    waits = shop.listed()
    assert "  landed, waits for develop  " in waits, waits
    assert waits.splitlines()[-1] == done.stdout.splitlines()[-1], waits


@pytest.mark.parametrize("patch", [
    # After the merge is in the private repository, before the journal knows.
    "land.SqliteJournal = dying",
    # After the run is finished, before the developer gets the commit.
    "land._report = lambda *_: os._exit(9)",
], ids=["before-the-receipt", "before-the-delivery"])
def test_a_landing_that_the_developer_never_heard_of_is_delivered(shop: Shop, patch: str) -> None:
    died = shop.land("cents", start=DIE_AT.format(patch=patch))
    assert died.returncode == 9, died.stdout + died.stderr
    commit, = shop.merges()
    done = shop.land("cents")
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"git merge --ff-only {commit}" in done.stdout
    assert shop.merges() == [commit]


def test_the_module_finishes_what_the_command_started(shop: Shop) -> None:
    died = shop.land("cents", start=DIE_AT.format(
        patch="import constructicon.runtime.walker as walker\n"
              "walker.Walker._execute = lambda *_, **__: os._exit(9)"))
    assert died.returncode == 9, died.stdout + died.stderr
    argv = shop.argv("cents")
    argv[2:4] = "-m", "constructicon.api.land"
    done = subprocess.run(argv, cwd=shop.repo, env=shop.env, text=True, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=240)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Finishing the run that was interrupted." in done.stdout
    assert len(shop.merges()) == 1


def test_a_landing_with_a_narrow_check_does_not_answer_for_a_wider_one(shop: Shop) -> None:
    shop.branch("work", {"price.py": PRICE.format(4), "narrow.py": "import price\n"})
    assert shop.land("work", sys.executable, "narrow.py").returncode == 0
    commit, = shop.merges()
    full = shop.land("work")  # Its price test still wants 3.
    assert full.returncode == 1 and "assert 4 == 3" in full.stdout, full.stdout + full.stderr
    assert "It had landed before, and what is there now does not pass this check." in full.stdout
    assert "takes exactly the tested commit" not in full.stdout
    again = shop.land("work", sys.executable, "narrow.py")
    assert again.returncode == 0 and f"git merge --ff-only {commit}" in again.stdout
    assert shop.merges() == [commit]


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
    assert first == commit and f"merge {both} into basket" in done.stdout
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
        f"To go on, merge {commit} into more, install exactly its locked packages (with uv: "
        "uv sync), and type the same command again.")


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


def test_a_uv_project_is_not_tested_without_its_environment(shop: Shop) -> None:
    shop.commit({"uv.lock": "version = 1\n"})
    (shop.repo / ".venv").mkdir()  # Another system made it, so nothing in it starts here.
    (shop.repo / ".venv/pyvenv.cfg").write_text("")
    (shop.repo / "python.exe").write_text("")  # Windows looks in the current folder first.
    shop.env = {name: value for name, value in shop.env.items()
                if name not in ("VIRTUAL_ENV", "CONDA_PREFIX")}
    done = shop.land("cents")
    assert done.returncode == 2 and "Run uv sync" in done.stderr, done.stderr
    assert "uv run" not in done.stderr  # That needs an install, and uvx makes none.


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
    assert "No environment is active, so this uses " in done.stdout, done.stdout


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
        assert f"No environment is active, so python is {programs}" in done.stdout, done.stdout


def test_the_command_is_not_tried_in_the_folder_of_the_developer(shop: Shop) -> None:
    shop.branch("own", {"own.py": "import price\nopen('ran.txt', 'w').close()\n"})
    shop.git("merge", "-q", "own")
    shop.branch("words", {"note.txt": "words\n"})
    done = shop.land("words", sys.executable, "-m", "own")
    assert done.returncode == 1, done.stdout  # It writes into the merge that it tests.
    assert not (shop.repo / "ran.txt").exists()


def test_a_refusal_says_what_the_copy_of_the_merge_does_not_have(shop: Shop) -> None:
    copy = "a copy that has only committed files, and it must leave that copy as it is."
    failed = shop.land("cents", sys.executable, "-c", "import price, _version")
    assert failed.returncode == 1 and copy in failed.stdout.splitlines()[-2], failed.stdout
    writes = shop.land("cents", sys.executable, "-c", "import os, price; os.chmod('.', 0o700); "
                       "open('new.txt', 'w').close()")
    assert writes.returncode == 1 and "'new.txt'" in writes.stdout, writes.stdout
    assert copy not in writes.stdout and writes.stdout.splitlines()[-1] == (
        "To go on, let the command write nothing into the project's folder (pytest's tmp_path "
        "works), commit, and type the same command again.")


def test_a_conflict_names_the_file_and_the_way_out(shop: Shop) -> None:
    shop.branch("euros", {"price.py": PRICE.format(4), "test_price.py": PRICE_TEST.format(4)})
    assert shop.land("cents").returncode == 0
    commit, = shop.merges()
    done = shop.land("euros")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "CONFLICT (content): Merge conflict in price.py" in done.stdout
    assert "100644" not in done.stdout  # Git's own list of stages is not for people.
    assert f"merge {commit} into euros" in done.stdout


def test_a_run_that_dies_before_it_starts_does_not_block_the_next(shop: Shop) -> None:
    died = shop.land("cents", start=DIE_AT.format(
        patch="import constructicon.runtime.walker as walker\n"
              "walker.Walker._execute = lambda *_, **__: os._exit(9)"))
    assert died.returncode == 9, died.stdout + died.stderr
    authority, = shop.root.glob(".constructicon/land/*/authority.git")
    (authority / "config.lock").write_text("")  # And a Git died in the same moment.
    assert shop.land("cents").returncode == 0
    assert len(shop.merges()) == 1


def test_a_newer_release_goes_on_where_an_older_one_died(shop: Shop) -> None:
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


def test_changed_files_that_no_check_runs_are_named_or_refused(shop: Shop) -> None:
    shop.branch("unused", {"unused.py": "X = 1\n"})
    refused = shop.land("unused")
    assert refused.returncode == 1 and "changed-files: failed" in refused.stdout
    assert "unused.py" in refused.stdout
    # The command failed, so that it did not reach the changed files is no news.
    broken = shop.land("unused", sys.executable, "-c", "raise SystemExit('broken')")
    assert broken.returncode == 1 and ": failed\nbroken\n" in broken.stdout, broken.stdout
    assert "changed-files" not in broken.stdout and "unused.py" not in broken.stdout

    shop.branch("partly", {"unused.py": "X = 1\n", "price.py": PRICE.format(3) + "\nX = 1\n"})
    named = shop.land("partly")
    assert named.returncode == 0, named.stdout + named.stderr
    assert "Note: these changed Python files were not seen running:\nunused.py" in (
        named.stdout.replace("\r", ""))

    shop.branch("words", {"README.md": "Tea.\n"})
    words = shop.land("words")
    assert words.returncode == 0 and "changed-files" not in words.stdout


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
    landed = shop.land("cents")
    del shop.env["GIT_DIR"]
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
    # The check never ran, so that it did not reach the changed files is no news.
    done = shop.land("cents", sys.executable, str(shop.repo / "test_price.py"))
    assert done.returncode == 2 and "changed-files" not in done.stdout, done.stdout


def test_the_reason_is_plain_when_nothing_can_be_decided(shop: Shop) -> None:
    for argv, reason in (
        (("cents", "uv", "run", "pytest"), "start with the program itself, as in: -- pytest -q"),
        (("nowhere",), "no branch 'nowhere'"),
        (("cents", "no-such-program"), "no program 'no-such-program'"),
    ):
        done = shop.land(*argv)
        assert done.returncode == 2 and reason in done.stderr, done.stderr
        assert "uv run constructicon-land" not in done.stderr, done.stderr
    for typed, reason in (
        ("cents other -- pytest -q", "unknown: other"),
        ("cents --onto mian -- pytest", "no branch 'mian' to land on"),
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
