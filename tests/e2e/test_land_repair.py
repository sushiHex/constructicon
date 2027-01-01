"""``constructicon-land BRANCH --repair CREW``, also with ``--fix REPORT --test CREW``, with crews
that are small Python scripts."""

from __future__ import annotations

import contextlib
import html
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from constructicon.api import land, land_page
from constructicon.api.fix import _more
from constructicon.api.repair import BLOCK, CREW_TIMEOUT_S, Shift, Work, _judges, _shift
from constructicon.api.system import Constructicon
from constructicon.substrate.git.authority import lock_file
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.e2e.test_land import (
    CHECK,
    ORIGIN,
    PRICE,
    REPO_ROOT,
    START,
    Shop,
    to_type,
    uv_project,
    with_a_remote,
)

SOON = ("from constructicon.api import land, repair\nrepair.CREW_TIMEOUT_S = 3\n"
        "if __name__ == '__main__':\n    land.main()")
# Fails while a program says "bad". Git has a shell everywhere.
FITS = "git", "-c", "alias.fits=!if grep bad *.py; then exit 1; fi", "fits"
ODD = "fix(tea)&co"  # A shell reads more in this name than a name.
CREW = """import os, pathlib, shutil, subprocess, sys, time
said = sys.stdin.buffer.read().decode()
root = pathlib.Path(r'{root}')
with (root / 'crews').open('a') as crews:
    crews.write('{branch} ')
def git(*argv):
    return subprocess.run(['git', *argv], check=True, capture_output=True, text=True).stdout
def land(*argv):
    env = dict(os.environ, PYTHONPATH={path!r})  # That of the crew has only its own checkout.
    done = subprocess.run([sys.executable, '-c', {start!r}, *argv], cwd=root / 'my shop', env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
def write(name, text):
    pathlib.Path(name).write_text(text, newline='')
"""


REPORT = "A price is missing. Coffee costs 5 \u20ac."
TOLD = f"the fault:\n\n{REPORT}"
COFFEE = "from price import price\n\n\ndef test_coffee():\n    assert price('coffee') == 5\n"
SHOWS = f"write('test_coffee.py', {COFFEE!r})\n"
PAYS = "write('price.py', pathlib.Path('price.py').read_text().replace('}', \", 'coffee': 5}\"))\n"


@pytest.fixture
def shop(tmp_path: Path) -> Shop:
    return Shop(tmp_path)


def crew(shop: Shop, branch: str, does: str) -> tuple[str, str, str]:
    """The arguments for a crew that runs these lines."""
    script = shop.root / f"crew of {branch}.py"
    script.write_text(CREW.format(root=shop.root, branch=branch, start=START,
                                  path=shop.env["PYTHONPATH"]) + does)
    return branch, "--repair", f'"{sys.executable}" "{script}"'


def repair(shop: Shop, branch: str, does: str, *check: str, exits: int,
           start: str = START) -> list[str]:
    """The lines that the command says."""
    done = shop.typed(*crew(shop, branch, does), "--", *(check or FITS), start=start)
    assert done.returncode == exits, done.stdout + done.stderr
    return (done.stdout + done.stderr).rstrip().splitlines()


def two(shop: Shop, branch: str, shows: str, mends: str,
        written: str = "utf-8") -> tuple[str, ...]:
    """The arguments for a crew that shows the fault and one that repairs it."""
    report = shop.root / "report.txt"
    report.write_text(REPORT, written)
    return (branch, "--fix", str(report), "--test", crew(shop, "tester", shows)[2],
            *crew(shop, branch, mends)[1:])


def fix(shop: Shop, branch: str, shows: str, mends: str, *, exits: int,
        written: str = "utf-8") -> list[str]:
    done = shop.typed(*two(shop, branch, shows, mends, written), "--", *CHECK)
    assert done.returncode == exits, done.stdout + done.stderr
    return (done.stdout + done.stderr).rstrip().splitlines()


def interrupt(shop: Shop, argv: Sequence[str], beats: Path, sent: str) -> tuple[str, str]:
    """Send a signal when somebody beats. Returns what was said, and what to type next."""
    process = subprocess.Popen(
        [sys.executable, "-c", START, *argv], cwd=shop.repo, env=shop.env, text=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        start_new_session=True)
    deadline = time.monotonic() + 60
    while not beats.exists():
        assert process.poll() is None and time.monotonic() < deadline
        time.sleep(0.05)
    os.killpg(process.pid, getattr(signal, sent))  # As a terminal and "timeout" do.
    said = process.communicate(timeout=30)[1]
    assert process.returncode == (130 if sent == "SIGINT" else 2), said
    size = beats.stat().st_size
    time.sleep(0.5)
    assert beats.stat().st_size == size
    assert shop.merges() == [] and not (shop.root / "constructicon-land").exists()
    return said, said.strip().partition("To go on, type")[2]


def line(*argv: str) -> str:
    """A command as the output has it."""
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def test_a_crew_has_the_environment_of_the_check(shop: Shop) -> None:
    """In the developer's own, the tests run the developer's folder, and an install breaks it."""
    uv_project(shop)
    shop.branch("bad", {"price.py": "bad\n"})
    repair(shop, "bad", "ours = os.environ['VIRTUAL_ENV']\nassert '-repair' in ours\n"
           "python = shutil.which('python')\nassert os.path.commonpath([ours, python]) == ours\n"
           "assert subprocess.run([python, '-c', 'import pytest_asyncio']).returncode\n"
           "write('price.py', '')", "python", "-c",
           # What a test prints says nothing about the environment.
           "print('only from your own environment'); __import__('pri' + 'ce')", exits=0)


def crews(shop: Shop) -> str:
    noted = shop.root / "crews"
    return noted.read_text() if noted.exists() else ""


def test_a_crew_repairs_what_two_branches_break_together(shop: Shop) -> None:
    assert shop.land("cents").returncode == 0 and not (shop.repo / ".gitignore").exists()
    shop.env["PWD"] = str(shop.repo)
    for name in ("PYTHONDONTWRITEBYTECODE", "TOX_ENV_DIR"):  # A gate that runs this test has them.
        shop.env.pop(name, None)
    shop.git("branch", "-f", "cents", "main")  # Only the landing has it now.
    before = shop.git("for-each-ref", "refs/heads")
    said = repair(shop, "basket", """
assert 'Changed paths in this merge' in said and 'basket.py' in said
assert 'First repair diagnostic' not in said
assert 'assert 600 == 6' in said and 'You need not' in said, said
assert 'return sum(map(price, items))' in pathlib.Path('basket.py').read_text()
assert '300' in pathlib.Path('price.py').read_text()
assert 'price.py' not in git('diff', '--name-only', 'main...HEAD').split()
subprocess.run([sys.executable, '-m', 'pytest', '-q'])
assert pathlib.Path('.pytest_cache').exists() and pathlib.Path('__pycache__').exists()
assert os.environ.get('PWD', os.getcwd()) == os.getcwd() or os.name == 'nt'
write('basket.py', pathlib.Path('basket.py').read_text().replace('items))', 'items)) // 100'))
print('Prices are in cents now.')
""", sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", exits=0)
    assert "    Prices are in cents now." in said, said
    assert "+    return sum(map(price, items)) // 100" in said, said
    assert shop.git("for-each-ref", "refs/heads", "--exclude=refs/heads/basket-repair") == before
    assert shop.git("status", "--porcelain") == ""
    assert shop.git("rev-list", "basket..basket-repair") == shop.git("rev-parse", "basket-repair")
    assert shop.git("diff", "--name-only", "basket", "basket-repair") == "basket.py"
    assert len(shop.merges()) == 2
    assert "basket-repair is basket as it was refused, with the repair." in said[-3]
    shop.git("switch", "-q", "basket")
    shop.git(*shlex.split(said[-1])[1:])
    assert shop.git("rev-parse", "basket") == shop.git("rev-parse", "basket-repair")


def test_others_land_and_drop_while_a_crew_works(shop: Shop) -> None:
    for name, text in (("other", "good"), ("mine", "bad"), ("second", "bad")):
        shop.branch(name, {f"{name}.py": f"'{text}'\n"})
    assert shop.land("other", *FITS).returncode == 0
    also = crew(shop, "second", "write('second.py', '')")
    said = repair(shop, "mine", f"""
assert pathlib.Path('other.py').exists()
land('--drop')
land(*{also}, '--', *{FITS})
write('mine.py', '')
""", exits=0)
    assert crews(shop) == "mine second " and "landed earlier" in "\n".join(said), said
    names = shop.git("ls-tree", "--name-only", "refs/constructicon/main").split()
    assert {"mine.py", "second.py"} < {*names} and "other.py" not in names


def test_dropped_work_does_not_come_back(shop: Shop) -> None:
    shop.branch("other", {"other.py": "'good'\n"})
    assert shop.land("other", *FITS).returncode == 0
    shop.git("switch", "-qc", "later", "refs/constructicon/main")  # As the answers advise it.
    shop.commit({"later.py": "'good'\n"})
    shop.git("switch", "-q", "main")
    said = "\n".join(fix(shop, "coffee", SHOWS, f"land('--drop')\n{PAYS}", exits=2))
    gone = "    " + shop.git("log", "-1", "--format=%h %s", "other")
    assert f"coffee-repair has work that landed and was dropped, or taken out of main. It would " \
        f"bring this back:\n{gone}\n" in said, said
    assert shop.merges() == [] and shop.git("for-each-ref", "refs/constructicon") == ""
    done = shop.land("later", *FITS)
    assert done.returncode == 2 and gone in done.stderr, done.stdout + done.stderr
    assert shop.merges() == []
    # Who wants it lands it, and then the others may have it too.
    for branch in ("other", "coffee-repair", "later"):
        done = shop.land(branch, *FITS)
        assert done.returncode == 0, done.stdout + done.stderr


def test_a_branch_that_moves_while_it_waits_is_repaired_as_it_was(shop: Shop) -> None:
    shop.branch("mine", {"mine.py": "'bad'\n"})
    asked = shop.git("rev-parse", "mine")
    does = "assert 'mine.py' in said and 'late.py' not in said, said\nwrite('mine.py', '')"
    with shop.held("cents", "--", *CHECK):
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", START, *crew(shop, "mine", does), "--", *FITS],
            cwd=shop.repo, env=shop.env, text=True, encoding="utf-8", stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 120
        while not [*shop.root.glob(".constructicon/land/*/waiting/*")]:
            assert process.poll() is None and time.monotonic() < deadline
            time.sleep(0.05)
        shop.git("switch", "-q", "mine")
        shop.commit({"late.py": "'bad'\n"})
        shop.git("switch", "-q", "main")
    said = process.communicate(timeout=240)[0]
    assert process.returncode == 0, said
    assert shop.git("rev-parse", "mine-repair~") == asked
    shop.git("switch", "-q", "mine")
    shop.git(*shlex.split(said.splitlines()[-1])[1:])
    assert (shop.repo / "mine.py").read_text() == "" and (shop.repo / "late.py").exists()


def test_the_crew_has_what_the_check_had_and_printed(shop: Shop) -> None:
    shop.branch("mine", {"mine.py": "'bad'\n"})
    shop.git("tag", "-a", "v1", "-m", "one")
    new = (f"git -C '{shop.repo.as_posix()}' -c user.name=t -c user.email=t@test.invalid "
           "commit-tree -m new HEAD^{tree}")
    # While it is tested, somebody makes a tag of a commit that only the developer has.
    check = "git", "-c", ("alias.t=!printf '\\342\\234\\223 \\346\\227\\245\\n'; grep bad *.py || "
                          f"exit 0; git -C '{shop.repo.as_posix()}' tag new $({new}); exit 1"), "t"
    repair(shop, "mine", """
assert '\\u2713 \\u65e5' in said, ascii(said)
assert 'such as a test, a setting or a document' in said
assert git('tag') == 'v1\\n' and git('cat-file', '-t', 'v1') == 'tag\\n'
write('mine.py', '')
""", *check, exits=0)
    assert crews(shop) == "mine " and shop.git("tag").split() == ["new", "v1"]


@pytest.mark.parametrize(("does", "whys"), [
    ("write('test_mine.py', '')\nwrite('mine.toml', '')\nwrite('fits.py', '')", (
        "test_mine.py looks like a test or a setting", "mine.toml is not program code",
        "fits.py is named by your command")),
    ("write('new.py', '')\nwrite('.gitignore', 'new.py')", (".gitignore is not program code",)),
    ("write('doc.py', pathlib.Path('doc.py').read_text().replace('    1', '    2'))", (
        "doc.py has a change that looks like one of a test",)),
    ("write('other.py', '')", ("the crew changed what others wrote",)),
    # Git finds no conflict in this one: the branch still has what the crew brought back.
    ("write('price.py', git('show', 'HEAD^2:price.py'))", (
        "the crew changed what others wrote",)),
], ids=["a test, a setting and a check", "what Git ignores", "a doctest", "a new file of others",
        "a line of others is undone"])
def test_a_person_looks_at_a_change_that_can_decide(
    shop: Shop, does: str, whys: tuple[str, ...],
) -> None:
    shop.branch("other", {"other.py": "'good'\n", "price.py": PRICE.format(4)})
    assert shop.land("other", *FITS).returncode == 0
    shop.branch("mine", {"mine.py": "'bad'\n", "doc.py": "'''\n>>> 0\n    1\n'''\n"})
    said = repair(shop, "mine", f"{does}\nwrite('mine.py', '')", exits=1)
    assert all(f"    {why}" in "\n".join(said) for why in whys) and "-'bad'" in said, said
    assert len(shop.merges()) == 1
    assert said[-1].startswith("An agent stops here") and said[-1].endswith(
        " types: " + line("constructicon-land", "mine-repair", "--", *FITS))
    assert shop.land("mine-repair", *FITS).returncode == 0
    shop.git("merge-base", "--is-ancestor", "mine-repair", "refs/constructicon/main")


@pytest.mark.parametrize("passes", [False, True])
def test_focus_cannot_replace_the_full_check(shop: Shop, passes: bool) -> None:
    shop.branch("mine", {"mine.py": "'bad'\n"})
    args = crew(shop, "mine", f"""
assert ('First repair diagnostic: git status' in said) == ('Previous repair paths' not in said)
assert 'mine.py' in said
write('mine.py', '' if {passes} else "bad again" + str(len(said)))
""")
    done = shop.typed(*args, "--focus", "git status", "--", *FITS)
    assert done.returncode == (0 if passes else 1), done.stdout + done.stderr
    assert len(shop.merges()) == int(passes)
    assert crews(shop) == "mine " * (1 if passes else 2)


@pytest.mark.parametrize("prefix", ["a", "test_a"])
def test_a_changed_test_survives_the_path_limit(shop: Shop, prefix: str) -> None:
    files = {f"{prefix}{i}.py": "" for i in range(13)}
    shop.branch("mine", {**files, "test_z.py": "", "mine.py": "'bad'\n"})
    args = crew(shop, "mine", """
paths = said.split('Changed paths in this merge (data only): ')[1].splitlines()[0]
assert 'test_' in paths and paths.endswith(' and 3 more')
if 'test_a' in paths:
    assert 'mine.py' in paths
assert 'required error type and message' in said
write('mine.py', '')
""")
    done = shop.typed(*args, "--", *FITS)
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_focused_failure_reaches_the_second_crew(shop: Shop) -> None:
    shop.branch("mine", {"mine.py": "'bad'\n"})
    args = crew(shop, "mine", """
if 'Diagnostic failed on' in said:
    assert 'Previous repair paths (data only, first 12): ["mine.py"]' in said
    assert 'First repair diagnostic:' not in said
    assert 'Initial failure' in said and 'After the repair:' in said
    before, after = said.split('Compare `git diff ')[1].split('`')[0].split()
    assert 'still bad' in git('diff', before, after)
    write('mine.py', '')
else:
    assert 'Previous repair paths' not in said and 'Initial failure' not in said
    write('mine.py', "'still bad'")
""")
    done = shop.typed(*args, "--focus", "git grep -q missing-marker", "--", *FITS)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Diagnostic failed on" in done.stdout
    assert len(shop.merges()) == 1 and crews(shop) == "mine mine "


@pytest.mark.parametrize("valid", [False, True])
def test_unchanged_after_a_diagnostic_needs_the_full_check(shop: Shop, valid: bool) -> None:
    shop.branch("mine", {"mine.py": "'bad'\n"})
    args = crew(shop, "mine", f"""
if 'Previous repair paths' not in said:
    write('mine.py', '' if {valid} else "'still bad'")
""")
    done = shop.typed(*args, "--focus", "git grep -q absent-marker", "--", *FITS)
    assert done.returncode == (0 if valid else 1), done.stdout + done.stderr
    assert "Diagnostic failed on" in done.stdout and crews(shop) == "mine mine "
    assert len(shop.merges()) == int(valid)


@pytest.mark.parametrize("wrong", [1, 2])
def test_a_second_crew_gets_the_new_refusal(shop: Shop, wrong: int) -> None:
    shop.branch(ODD, {"mine.py": "'bad'\n"})
    said = repair(shop, ODD, f"""
write('mine.py', '' if {wrong} == 1 and 'bad again' in said else f"'bad again{{len(said)}}'")
""", exits=wrong - 1)
    assert crews(shop) == f"{ODD} {ODD} "
    assert shop.git("rev-list", "--count", f"{ODD}..{ODD}-repair") == "2"
    assert len(shop.merges()) == 2 - wrong
    if wrong == 2:
        assert said[-1].startswith("To go on, fix what is named above, commit, and type: constr")
        assert f"{ODD}-repair" in said[-1], said
    else:
        assert said[-1].strip() == line("git", "merge", f"{ODD}-repair")


def test_what_a_crew_does_to_its_git_data_does_not_count(shop: Shop) -> None:
    shop.git("config", "core.autocrlf", "false")  # Git for Windows has another default.
    # The attributes of old.bat come later, so Git would convert it in the next commit. Its date
    # is old, so that Git here sees no reason to.
    (shop.repo / "old.bat").write_bytes(b"1\r\n")
    os.utime(shop.repo / "old.bat", (10 ** 9, 10 ** 9))
    shop.commit({"a/b.py": "1\n", "c.py": "1\n"})
    shop.commit({".gitattributes": "*.py text eol=crlf\n*.bat text\n", ".gitignore": "*.log\n"})
    assert shop.git("ls-files", "--eol", "old.bat").startswith("i/crlf")
    ignored = shop.root / ".config/git/ignore"  # What this developer ignores everywhere.
    ignored.parent.mkdir(parents=True)
    ignored.write_text("d.py\n")
    for branch, last in (("mine", "git('switch', '-q', 'main')\n"
                                  "write('.git/info/attributes', '* -text')"),
                         ("second", "shutil.rmtree('.git', onerror=lambda _, name, why: "
                                    "(os.chmod(name, 0o700), os.unlink(name)))")):
        shop.branch(branch, {f"{branch}.py": "'bad'\n"})
        said = repair(shop, branch, f"""
write('{branch}.py', "'good'\\r\\n")
write('made.log', '')
git('add', '-A')
git('-c', 'user.name=c', '-c', 'user.email=c@test.invalid', 'commit', '-qm', 'mine')
git('config', 'core.autocrlf', 'false')
{last}
write('{branch}.py', "'good'\\r\\n")
shutil.rmtree('a')
write('a', '')
os.unlink('c.py')
os.mkdir('c.py')
write('c.py/d.py', '')
""", exits=1)
        assert f"The repair is in {branch}-repair." in "\n".join(said), said
        # Git wrote CRLF there, and keeps LF. The rest of the change is a file for a folder.
        done = subprocess.run(["git", "cat-file", "blob", f"{branch}-repair:{branch}.py"],
                              cwd=shop.repo, capture_output=True, check=True)
        assert done.stdout == b"'good'\n"
        assert shop.git("diff", "--name-status", "--no-renames", branch, f"{branch}-repair"
                        ).split() == ["A", "a", "D", "a/b.py", "D", "c.py", "A", "c.py/d.py",
                                      "M", f"{branch}.py"]


def test_no_repair_says_why_and_the_recipe_is_the_same_for_every_crew(shop: Shop) -> None:
    shop.branch("others", {"others.py": "'good'\n"})
    assert shop.land("others", *FITS).returncode == 0
    shop.branch(ODD, {"mine.py": "'bad'\n"})
    beats = shop.root / "beats"
    for does, why in (
            ("print('I found nothing')", "the crew changed nothing"),
            ("write('mine.py', '')\nsys.exit(3)", "the crew ended with exit code 3"),
            ("os.unlink('mine.py')", f"the crew only took back what {ODD} changed"),
            ("write('mine.py', '')\ngit('init', '-q', 'sub')",
             "Git cannot add what the crew left: git add for the checkout failed: error: 'sub/' "),
            (f"write('mine.py', '')\nsubprocess.run([sys.executable, '-c', r'''import time\n"
             f"while True:\n  open(r'{beats}', 'a').write('.')\n  time.sleep(.05)'''])",
             "the crew was stopped after 0.05 minutes")):
        said = repair(shop, ODD, does, exits=1, start=SOON)
        assert said[-2].startswith(f"No repair: {why}"), said
        assert said[-1].endswith("commit, and type: " + line(
            "constructicon-land", ODD, "--", *FITS)), said
        assert "To look for the other change that it fails with, type: " + line(
            "constructicon-land", ODD, "--why", "--", *FITS) in said
    size = beats.stat().st_size
    time.sleep(0.5)
    assert size and beats.stat().st_size == size  # No process stays.
    assert "-repair" not in shop.git("for-each-ref") and len(shop.merges()) == 1
    assert not (shop.root / "constructicon-land").exists()
    state, = shop.root.glob(".constructicon/land/*")
    journal = SqliteJournal(state / "repair.db")
    runs = [run.run_id for run in journal.run_records()]
    recorded = {Constructicon(journal=journal).manifest_for_run(run).model_dump_json()
                for run in runs}
    assert len(runs) == 5 and len(recorded) == 1
    kept = str([journal.checkpoint(run, event.path) for run in runs
                for event in journal.events(run, limit=400) if event.kind == "NodeCompleted"])
    assert "I found nothing" in kept and "Not landed" in kept, kept


def test_no_crew_starts_when_none_can_help(shop: Shop) -> None:
    shop.branch("fine", {"fine.py": "1\n"})
    shop.branch("fine-repair", {"new.py": "1\n"})
    repair(shop, "fine", "", exits=0)  # It needs no repair, so the name does not matter.
    clash = f"{ODD}-repair"
    shop.branch(ODD, {"fine.py": "2\n"})
    shop.git("branch", clash, "fine")  # The landing has it all.
    said = repair(shop, ODD, "", exits=1)
    assert "need somebody who knows both" in said[-2] and "merge " in said[-1], said
    assert clash not in shop.git("for-each-ref")
    shop.git("worktree", "add", "-q", "-b", clash, str(shop.root / "used"), "main")
    assert "used" in repair(shop, ODD, "", exits=2)[-1] and clash in shop.git("for-each-ref")
    shop.git("commit", "-q", "--allow-empty", "-m", "new", cwd=shop.root / "used")
    said = repair(shop, ODD, "", exits=2)
    assert said[-1].endswith(" type: " + line("git", "branch", "-D", clash)), said
    shop.commit({"old.py": "'bad'\n"})
    shop.git("branch", "old")
    assert shop.typed("--drop").returncode == 0
    said = repair(shop, "old", "", exits=1)
    assert "No repair: old landed before" in said[-2], said
    if os.name != "nt":  # There, another process is the parent.
        said = repair(shop, "fine", "", sys.executable, "-c",
                      "import os; os.kill(os.getppid(), 9)", exits=2)
        assert said[-1] == "The landing died with exit code -9. Nothing was decided.", said
    assert crews(shop) == ""


@pytest.mark.parametrize("how", ["", pytest.param(
    ", creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW"
    if os.name == "nt" else ", start_new_session=True",
    marks=pytest.mark.skipif(sys.platform == "darwin", reason="macOS does not find it"))],
    ids=["a helper", "a helper with a session of its own"])
def test_what_a_crew_leaves_at_work_stops_with_the_crew(shop: Shop, how: str) -> None:
    shop.branch("mine", {"mine.py": "'bad'\n"})
    beats = shop.root / "beats"
    repair(shop, "mine", f"""
subprocess.Popen([sys.executable, '-c', r'''import time
for _ in range(600):
  open(r'{beats}', 'a').write('.')
  time.sleep(.05)''']{how})
while not os.path.exists(r'{beats}'):
    time.sleep(.05)
write('mine.py', '')
""", exits=0)
    size = beats.stat().st_size
    time.sleep(0.5)
    assert beats.stat().st_size == size


@pytest.mark.skipif(os.name == "nt", reason="Windows sends Ctrl+C to a whole console")
@pytest.mark.parametrize(("sent", "works"), [
    ("SIGINT", "the crew"), ("SIGTERM", "the crew"), ("SIGHUP", "the landing"),
    ("SIGTERM", "the landing"), ("SIGINT", "the landing of the repair")])
def test_an_interrupted_repair_leaves_nobody_at_work(shop: Shop, sent: str, works: str) -> None:
    shop.branch("mine", {"mine.py": "'bad'\n"})
    beats = shop.root / "beats"
    # It ends by itself and lands, if nobody stops it.
    beat = (f"import os, time\nfor _ in range(0 if os.path.exists(r'{beats}') else 80):\n"
            f"  open(r'{beats}', 'a').write('.')\n  time.sleep(.05)\n")
    check = (sys.executable, "-c", beat) if works == "the landing" else FITS if (
        works == "the crew") else (sys.executable, "-c", "import glob\nassert not "
                                  f"open(*glob.glob('m*.py')).read()\n{beat}")
    argv = *crew(shop, "mine", beat * (works == "the crew") + "write('mine.py', '')"), "--", *check
    (said, then), repaired = interrupt(shop, argv, beats, sent), "repair" in works
    assert then == (": " + line("constructicon-land", "mine-repair", "--", *check) if repaired else
                    " the same command again."), said
    done = shop.typed(*(("mine-repair", "--", *check) if repaired else argv))
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_crew_can_object_to_the_generated_test_after_a_diagnostic(shop: Shop) -> None:
    args = two(shop, "coffee", SHOWS, "if 'Previous repair paths' not in said:\n    " + PAYS)
    done = shop.typed(*args, "--focus", "git grep -q absent-marker", "--", *CHECK)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "Diagnostic failed on" in done.stdout and "the crew changed nothing" in done.stdout
    assert crews(shop) == "tester coffee coffee " and not shop.merges()


def test_a_test_and_its_repair_land_on_what_a_remote_has(shop: Shop) -> None:
    there = with_a_remote(shop)
    there.commit({"theirs.py": ""})
    there.git("push", "-q", "origin", "main")
    now = there.git("rev-parse", "main")
    args = two(shop, "coffee", f"assert os.path.exists('theirs.py')\n{SHOWS}", (
        "assert git('diff', '--name-only', 'origin/main...HEAD') == 'test_coffee.py\\n'\n" + PAYS))
    done = shop.typed(*args, *ORIGIN, *CHECK)
    assert done.returncode == 0, done.stdout + done.stderr
    commit = shop.git("rev-parse", "refs/constructicon/origin/main")
    assert shop.git("rev-parse", f"{commit}^") == now
    assert shop.git("rev-parse", f"{commit}^2") == shop.git("rev-parse", "coffee-repair")
    assert to_type(done.stdout)[-1][-1] == f"{commit}:refs/heads/coffee-repair", done.stdout


def test_a_report_leads_to_a_test_and_a_repair_that_land(shop: Shop) -> None:
    assert shop.land("cents").returncode == 0  # It waits, so the fix is made on top of it.
    base, before = shop.merges()[0], shop.git("for-each-ref", "refs/heads")
    asked = f"assert {TOLD!a} in said and {line(*CHECK)!r} in said, said\n"
    said = fix(shop, "coffee", f"""{asked}
assert '300' in pathlib.Path('price.py').read_text() and git('diff', 'main') == ''
{SHOWS}{SPENDS}print('It shows the missing price.')""", f"""{asked}
assert "KeyError: 'coffee'" in said and 'You need not' in said, said
assert 'itself is wrong, change nothing, and say so' in said, said
assert git('diff', '--name-only', 'main...HEAD') == 'test_coffee.py\\n'
{PAYS}{SPENDS}""", exits=0)
    assert crews(shop) == "tester coffee " and "    It shows the missing price." in said
    assert "Your command fails with it, and passes without it. Read above why." in "\n".join(said)
    assert said[-1] == f"    git merge --ff-only {shop.merges()[0]}", said
    commits = shop.git("rev-parse", "coffee-repair", "coffee").split()
    assert shop.git("rev-list", f"{base}..coffee-repair").split() == commits
    assert shop.git("for-each-ref", "refs/heads", "--exclude=refs/heads/coffee*") == before
    assert shop.git("status", "--porcelain") == ""
    for commit, code in zip(commits, (0, 1), strict=True):
        shop.git("switch", "-q", "--detach", commit)
        done = subprocess.run([*CHECK, "-k", "coffee"], cwd=shop.repo, env=shop.env, check=False,
                              stdin=subprocess.DEVNULL, capture_output=True)
        assert done.returncode == code, done.stdout
    said = fix(shop, "other", "print('I cannot')\nsys.exit(3)", "", exits=1)
    assert said[-2] == "No test: the crew ended with exit code 3. No branch was made.", said
    state, = shop.root.glob(".constructicon/land/*")
    journal = SqliteJournal(state / "repair.db")
    runs = [run.run_id for run in journal.run_records()]
    recorded = [Constructicon(journal=journal).manifest_for_run(run) for run in runs]
    # The two pairs of crews are only inputs.
    assert len({made.input_hash for made in recorded}) == len(runs) == 2
    assert len({(made.source_graph_hash, made.world_hash) for made in recorded}) == 1
    for run, printed in zip(runs, ("It shows the missing price.\n", "I cannot\n"), strict=True):
        tested = next(done.outputs["tested"].payload for event in journal.events(run, limit=400)
                      if event.path and (done := journal.checkpoint(run, event.path)))
        assert tested["printed"].endswith(printed) and tested["shifts"][0]["seconds"] > 0
    page = html.unescape(land_page._page(shop.repo, state, {}))
    assert re.search(r"coffee, landed after \d+ \w+: \d+ s for 2 crews, \d+ \w+ for checks and "
                     r"coordination\. They read 2,350 tokens, 1,700 of these from a cache, "
                     r"and wrote 70\. Repair attempts: 1\. Crew-reported cost: unknown "
                     r"\(test unknown, repair 1 unknown\)<br>.* "
                     r"other, "
                     r"did not land after \d+ \w+: \d+ s for 1 crew, ", page), page
    assert "1 of 2 recorded runs landed" in page
    assert "0 of 3 recorded crew calls reported USD" in page


# Claude Code counts the cache beside its input, and Codex counts it as a part of that.
SPENDS = """
print('{"type": "result", "usage": {"input_tokens": 5, "cache_read_input_tokens": 50, '
      '"cache_creation_input_tokens": 20, "output_tokens": 15}}')
print('{"type": "turn.completed", "usage": {"input_tokens": 1100, "cached_input_tokens": 800, '
      '"output_tokens": 20}}')
"""


@pytest.mark.parametrize("line", [
    "{", "{}", '{"type": "result"}', '{"type": "result", "usage": null}', "{no json}",
    '{"type": "result", "usage": {"input_tokens": 5}}', '{"type": "message", "usage": {}}',
    '{"type": "result", "usage": {"input_tokens": "5", "output_tokens": 5}}',
    '{"type": "result", "usage": {"input_tokens": 0.5, "output_tokens": 5}}',
    '{"type": "result", "usage": {"input_tokens": -5, "output_tokens": 5}}',
])
def test_a_line_that_names_no_tokens_counts_for_none(line: str) -> None:
    good = '{"type": "result", "usage": {"input_tokens": 5, "output_tokens": 7}}'
    assert _shift(1.5, f"{line}\n  {good}\n{line}") == Shift(
        seconds=1.5, read=5, cached=0, wrote=7)
    assert _shift(1.5, line) == Shift(seconds=1.5)  # Not known, which is not zero.


@pytest.mark.parametrize(("shows", "exits", "why"), [
    (SHOWS.replace("'coffee') == 5", "'tea') == 3"), 1, "it passes already, so it shows no fault"),
    (SHOWS + PAYS, 1, "the crew changed what was in price.py"),
    (SHOWS + "write('settings.py', '')", 1,
     "what the crew added to settings.py does not look like a test"),
    ("write('test_price.py', pathlib.Path('test_price.py').read_text().replace('== 3', '> 3'))",
     1, "the crew changed what was in test_price.py"),
    (SHOWS, 2, "nothing is proven, as it says above"),
], ids=["it passes", "the program is changed", "the program gets more", "a test is changed",
        "the base fails"])
def test_what_shows_no_fault_leaves_nothing(
    shop: Shop, shows: str, exits: int, why: str,
) -> None:
    if exits == 2:
        shop.commit({"test_old.py": "def test_old():\n    assert not 'old'\n"})
    before = shop.git("for-each-ref")
    said = fix(shop, "coffee", shows, PAYS, exits=exits)
    assert said[-2] == f"No test: {why}. No branch was made.", said
    assert said[-1].endswith(" type the same command again.")
    assert exits == 1 or "does not pass the command without coffee either" in "\n".join(said)
    assert crews(shop) == "tester " and shop.merges() == []
    assert shop.git("for-each-ref") == before


def test_a_person_looks_when_the_second_crew_changes_the_test(shop: Shop) -> None:
    # The name of the second file does not say that it is of a test.
    shows = SHOWS + "write('wanted.py', 'COFFEE = 5\\n\\n\\ndef test_it():\\n    assert COFFEE')"
    said = fix(shop, "coffee", shows, f"""
assert {TOLD!a} in said, ascii(said)
if 'assert 4 == 5' in said:
    for name in ('test_coffee.py', 'wanted.py'):
        write(name, pathlib.Path(name).read_text().replace('5', '4'))
else:
    {PAYS.replace("5", "4")}""", exits=1, written="utf-16")
    assert crews(shop) == "tester coffee coffee " and shop.merges() == []
    assert "    test_coffee.py looks like a test or a setting" in said, said
    assert "    wanted.py came with the new test" in said, said
    assert said[-1].endswith(" types: " + line("constructicon-land", "coffee-repair", "--", *CHECK))


@pytest.mark.skipif(os.name == "nt", reason="Windows sends Ctrl+C to a whole console")
@pytest.mark.parametrize(("sent", "works"), [
    ("SIGINT", "tester"), ("SIGTERM", "tester"), ("SIGTERM", "search"), ("SIGHUP", "coffee")])
def test_an_interrupted_fix_leaves_nobody_at_work(shop: Shop, sent: str, works: str) -> None:
    beats = shop.root / "beats"
    beat = (f"for _ in range(0 if os.path.exists(r'{beats}') else 80):\n"
            f"  open(r'{beats}', 'a').write('.')\n  time.sleep(.05)\n")
    argv = *two(shop, "coffee", beat * (works == "tester") + SHOWS + (
        f"write('test_beat.py', {'import os, time' + chr(10) + beat!r})\n" * (works == "search")),
        beat * (works == "coffee") + PAYS), "--", *CHECK
    said, then = interrupt(shop, argv, beats, sent)
    made = shop.git("for-each-ref", "--format=%(refname:short)", "refs/heads").split()
    if works != "coffee":
        assert made == ["basket", "cents", "main"] and then == " the same command again.", said
    else:
        argv = "coffee", *argv[5:]  # The test is there, so only the repair is left.
        assert "coffee" in made and "coffee-repair" not in made
        assert then == ": " + line("constructicon-land", *argv), said
    done = shop.typed(*argv)
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_fix_that_cannot_begin_starts_no_crew(shop: Shop) -> None:
    argv = two(shop, "coffee", SHOWS, PAYS)
    fault, shows, mends = argv[1:3], argv[3:5], argv[5:]
    for some in (fault, shows, fault + shows, fault + mends, shows + mends, (*fault, *mends, *shows[
            :1], " "), (*argv[1:], "--why")):
        done = shop.typed("coffee", *some, "--", *CHECK)
        assert done.returncode == 2 and " error: --" in done.stderr.splitlines()[-1], done.stderr
        assert "--fix" in done.stderr.splitlines()[-1]
    empty = shop.root / "empty.txt"
    empty.write_text("\n", "utf-8-sig")
    done = shop.typed("coffee", "--fix", str(empty), *argv[3:], "--", *CHECK)
    assert done.returncode == 2 and f"the report {empty} is empty" in done.stderr, done.stderr
    for name in ("basket", "basket/tea", "a tea", "tea"):  # The last one has an old repair.
        shop.git("branch", "-f", "tea-repair", "main")
        done = shop.typed(name, *argv[1:], "--", *CHECK)
        assert done.returncode == 2 and f"new branches {name} and {name}-repair." in done.stderr
    assert shop.land("cents").returncode == 0
    shop.commit({"new.py": ""})
    said = fix(shop, "coffee", SHOWS, PAYS, exits=2)[-1]
    assert said.endswith(" type: " + line("constructicon-land", "main", "--", *CHECK)), said
    assert crews(shop) == "" and "coffee" not in shop.git("for-each-ref")
    assert shop.land("main").returncode == 0
    fix(shop, "coffee", f"assert {TOLD!a} in said, ascii(said)\n{SHOWS}", PAYS, exits=0,
        written="utf-8-sig")


def test_only_a_new_test_counts_as_one(shop: Shop) -> None:
    one = "fn one() {\n    1;\n}\n\n"
    more = f"{RUST[:-2]}    #[test]\n    fn two() {{\n        assert_eq!(tea(), 300);\n    }}\n}}\n"
    files = {  # What is there, what becomes of it, and whether that only adds a test.
        "a.rs": (one + RUST, one + more, True),
        "b.rs": (one + RUST, one.replace("1;", "1;\n    2;") + more, False),
        "test_end.py": ("def test_a():\n    x()", "def test_a():\n    x()\n\nx = 1\n", True),
        "test_win.py": ("x = 1", "x = 1\r\ny = 2\r\n", True),
        "test_line.py": ("x = 1", "x = 2\n", False), "tests/__init__.py": ("", None, False),
        "tests/new.json": (None, "{}\n", True), "tests/.new.py": (None, "x = 1\n", False),
        "doc.py": (None, "def test_a():\n    x()\n", True), "more.py": (None, "x = 1\n", False),
        "tox.toml": (None, "[pytest]\n", False),
        "tests/conftest.py": (None, "collect_ignore = ['test_a.py']\n", False),
        "pytest.ini": (None, "[pytest]\n", False), "tests/pytest.ini": (None, "[pytest]\n", False),
        "playwright.config.ts": (None, "x\n", False), "tests/jest.config.js": (None, "x\n", False),
        "requirements-test.txt": (None, "x\n", False), "tsconfig.spec.json": (None, "{}\n", False),
        "test_config.py": (None, "x = 1\n", True), "ConfigIT.java": (None, "x\n", True),
        "test_same.py": (TWO, f"{TWO}\n\nasync def test_a():\n    z()\n", False),
        "test_in.py": (TWO, f"{TWO}\n    def test_b(self):\n        z()\n", False),
        "test_other.py": (TWO, f"{TWO}\n\nclass C:\n    def test_b(self):\n        z()\n", True),
        "a.test.js": ("function a() {\n}\n", "function a() {\n}\nfunction a() {\n}\n", False)}
    shop.commit({name: old for name, (old, _, _) in files.items() if old is not None})
    (shop.repo / "tests/__init__.py").unlink()
    shop.commit({name: new for name, (_, new, _) in files.items() if new is not None})
    asks = SimpleNamespace(_run=lambda *argv: SimpleNamespace(stdout=shop.git(*argv)))
    said = "\n".join(_more(asks, "HEAD~", "HEAD"))  # type: ignore[arg-type]
    assert {name: name not in said for name in files} == {
        name: good for name, (_, _, good) in files.items()}, said


def test_a_crew_cannot_add_a_skip_mark_to_an_existing_test(shop: Shop) -> None:
    name = "test_old.py"
    old = "def test_old():\n    assert True\n"
    shop.commit({name: f"import pytest\n\n\n{old}"})
    shop.commit({name: f"import pytest\n\n\n@pytest.mark.skip\n{old}"})
    asks = SimpleNamespace(_run=lambda *argv: SimpleNamespace(stdout=shop.git(*argv)))
    refusals = list(_more(asks, "HEAD~", "HEAD"))  # type: ignore[arg-type]
    assert any(name in reason and "mark" in reason.lower() for reason in refusals), refusals


def test_the_wait_for_another_landing_counts_for_itself(
    shop: Shop, monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in shop.env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(shop.repo)
    shop.branch("mine", {"mine.py": ""})
    repo, _, state = land._places()
    state.mkdir(parents=True)
    lane = lock_file(state / "lane.lock")
    assert lane

    def other() -> None:
        while not land._waits(state):
            time.sleep(0.05)
        time.sleep(2)
        lane.close()

    thread = threading.Thread(target=other)
    thread.start()
    work, code, said = Work(
        repo=str(repo), state=str(state), branch="mine", onto="main", check=FITS, crew="",
        commit=shop.git("rev-parse", "mine")).land("mine")
    thread.join()
    assert code == 0 and land.WAITS in said and 1.5 < work.waited < 60, said
    assert work.land("mine")[0].waited == work.waited
    shown = land.Repair("mine", datetime.now(), True, 100, 40, (Shift(seconds=10).model_dump(),))
    assert shown.used == ("10 s for 1 crew, 50 s for checks and coordination, 40 s of waiting for "
                          "other landings. Token total unknown. Repair attempts: 1. "
                          "Crew-reported cost: unknown")


@pytest.mark.parametrize("spent", [
    {}, {"command": 0.01}, {"files": 0.2, "command": 0.04}, {"environment": 75, "command": 0.1},
    {"command": 7300, "files": 1}, {"more": 12, "runs": 2, "command": 6}, {"more": 9, "runs": 1},
])
def test_a_crew_does_not_get_the_time(spent: dict[str, float]) -> None:
    """No two landings take the same, and the same refusal has to be the same input."""
    assert land.TOOK.fullmatch(f"It took {land._parts(spent)}.\n"), land._parts(spent)
    assert not land.TOOK.fullmatch("It took 5 s for the shop to open.\n")


def test_what_decides_is_known_by_its_name() -> None:
    check = ("python", "-m", "shop._verify", "--cov=shop/checks", "run.all.js", "./check+gate.py",
             "tests/test_price.py")
    program = {
        "shop/price.py", "latest.py", "inspect/special.ts", "Contest.java", "ToolTip.tsx",
        "Testimonials.tsx", "city.go", "src/toolbox.rs", "buildings.py", "check.py", "every.js",
        "shop/__init__.py2/x.py", "lib/__init__.py", "gate.py", "a/_.py"}
    decides = {
        "test_price.py", "price_test.go", "src/test/Shop.java", "FooTest.java", "HTTPTests.cs",
        "testing.py", "TESTS/x.py", "x.spec.ts", "spec/x.rb", "spec_helper.rb", "__tests__/x.js",
        "conftest.py", "a/fixtures/x.py", "testdata/x.go", "mocks/x.go", "MockShop.java",
        "e2e/x.ts", "scripts/x.py", "tools/x.go", "ci/x.py", ".hooks/x.py", "a/.x.js",
        "jest.config.js", "globalSetup.ts", "setup.py", "noxfile.py", "sitecustomize.py",
        "build.rs", "Package.swift", "settings.py", "unittests/x.py", "pytest.py", "ShopIT.java",
        "_verify.py", "shop/_Verify.py", "a/_verify/__main__.py", "shop/__init__.py", "checks.py",
        "run.all.js", "verify.py", "a/check+gate.py", "README.md", "Makefile", "x.sh",
        "build.gradle.kts", "x.json", "py"}
    assert {said.split()[0] for said in _judges(program | decides, check, lambda _: "")} == decides


TWO = "def test_a():\n    x()\n\n\nclass B:\n    def test_b(self):\n        y()\n"
RUST = """pub fn tea() -> u32 {
    let n = "3".parse().expect("no test here");
    n
}

#[cfg(test)]
mod tests {
    #[test]
    #[should_panic]
    fn costs() {
        assert_eq!(
            tea(),
            300,
        );
    }
}
"""


def test_a_change_in_a_test_among_program_code_is_known(shop: Shop) -> None:
    looks = {  # The text, and what becomes what in it.
        "number.rs": (RUST, "300", "4"), "panic.rs": (RUST, "    #[should_panic]\n", ""),
        "ignore.rs": (RUST, "    fn", "    #[ignore]\n    fn"),
        "price.js": ("describe('tea', () => {\n  it('costs', () => {\n    cy.get('b')\n"
                     "      .should('eq', 3)\n  })\n})\n", "3", "4"),
        "skip.ts": ("it('costs', () => {})\n", "it", "it.skip"),
        "top.mjs": ("assert.equal(\n  tea(),\n  3)\n", "3", "4"),
        "expect.ts": ("function same(a) {\n  expect(a).toBe(3)\n}\n", "3", "4"),
        "helper.go": ("func same(t *testing.T, a int) {\n\tif a != 3 {\n\t\tt.Fail()\n\t}\n}\n",
                      "\t\tt.Fail()\n", ""),
        "edit.py": ("def tea(\n    x=1,\n):\n    '''Tea.\n    >>> tea()\n    3\n    '''\n",
                    "x=1", "x=2"),
        "cup.py": ("class Cup:\n    def tea(  # type: ignore[misc]\n"
                   "        self,\n    ):\n        '''Tea.\n"
                   "        >>> Cup().tea()\n"
                   "        3\n        '''\n        return 4\n", "return 4", "return 3"),
        "tea.py": ("def tea():\n    '''Tea.\n    >>> tea()\n    3\n    '''\n    return 4\n",
                   "return 4", "return 3"),
        "annotated.py": ("def tea(  # type: ignore[misc]\n    x=1,\n):\n"
                         "    '''Tea.\n    >>> tea()\n    3\n    '''\n    return 3\n",
                         "3\n    '''", "4\n    '''"),
        "answer.py": ("def tea():\n    '''Tea.\n    >>> tea()\n    3\n    '''\n    return 3\n",
                      "3\n    '''", "4\n    '''"),
        "guard.py": ("def tea():\n    '''\n    >>> tea()\n    3\n    '''\n    assert ok\n",
                     "ok", "no"),
        "doc.py": ("def tea():\n    '''\n    >>> 1, tea()\n    1\n    3\n    '''\n", "3", "4"),
        "check_tea.py": ("def test_tea():\n    x = 1\n    same(tea, 3)\n", "3", "4"),
        "raises.py": ("def no(f):\n    with pytest.raises(E):\n        f()\n",
                      "    with pytest.raises(E):\n        f()\n", "    f()\n"),
        "mark.py": ("x = load('#', pytest.param(3))  # Three.\n", "3)", "4)"),
        "quote.py": ("x = 'it\\'s # 1', [\"pytest\", 3]\n", "3", "4"),
        "open.py": ("x = \"\"\"It's # 1\"\"\", pytest.param(3)\n", "3", "4"),
        "close.py": ("x = \"\"\"\n# 1\"\"\", pytest.param(3)\n", "3", "4"),
        "inner.py": ("x = f\"{f(\"#\", pytest.param(3))}\"  # Three.\n", "3)", "4)"),
        "goes_on.py": ("x = \"1 \\\n# 2\", pytest.param(3)\n", "3", "4"),
        "qa/price.py": ("x = 1\nassert price('tea') == 3\n", "3", "4"),
        "a.cs": ("class A {\n  [Test]\n  void Tea() {\n    Same(3);\n  }\n}\n", "3", "4"),
        "a.cc": ("TEST_F(Shop, Tea) {\n  same(tea, 3);\n}\n", "3", "4")}
    program = {
        "nested.py": ("def tea():\n    def test():\n        return 3\n    x()\n", "3", "4"),
        "next.rs": (RUST, "no test here", "a test"),
        "words.py": ("# What the test wants.\nlatest = contest(3)\ntest = load(3)\n", "3", "4"),
        "above.py": ("def tea():\n    assert ok\n    return 3\n\n\ndef test_it():\n    x()\n",
                     "3", "4"),
        "says.py": ("x = '#', 3  # An assert of pytest wants 3.\n# Then pytest ends.\n", "3", "4"),
        "said.py": ("x = '#'  # 3 for pytest\n# >>> 3\n", "3", "4"),
        "shift.js": ("function n(a) {\n  // Test for 3.\n  return /3/.test(a) && a >>> 3\n}\n",
                     "3", "4"),
        "a.tsx": ("const a = () =>\n  <b data-test=\"3\">tea</b>\n", "3", "4")}
    # The example text survives, but the method may no longer be discoverable.
    before = looks["cup.py"][0].replace("  # type: ignore[misc]", "")
    for n, change in enumerate(("def tea(self): return 5", "tea = property(tea)",
                                "del tea", "tea.__doc__ = None")):
        looks[f"binding{n}.py"] = (before, "return 4", "return 4\n    " + change)
    looks["wrapped.py"] = (before, "def tea(", "@wrap\n    def tea(")
    both = looks | program
    shop.commit({name: text for name, (text, _, _) in both.items()})
    shop.commit({name: text.replace(old, new) for name, (text, old, new) in both.items()})
    assert [*_judges(both, ("make", "check"), lambda name: shop.git(
        *BLOCK, "HEAD~", "HEAD", "--", name))] == [
        f"{name} has a change that looks like one of a test" for name in sorted(looks)]


def test_the_next_repair_deletes_what_a_killed_command_left_in_crews(shop: Shop) -> None:
    shop.branch("mine", {"mine.py": "'bad'\n"})
    assert shop.land("mine", *FITS).returncode == 1
    state, = shop.root.glob(".constructicon/land/*")
    (state / "crews").mkdir(exist_ok=True)
    dead, live = state / "crews" / "run-dead", state / "crews" / "run-live"
    dead.write_bytes(b"")  # Nobody holds it, as after a kill.
    claim = lock_file(live)  # As another command at work holds its own.
    assert claim
    with claim:
        repair(shop, "mine", "write('mine.py', '')", exits=0)
        assert live.exists() and not dead.exists()


def test_the_readme_names_the_time_of_a_crew() -> None:
    readme = " ".join((REPO_ROOT / "README.md").read_text("utf-8").split())
    assert f"for at most {CREW_TIMEOUT_S / 60:g} minutes" in readme


def test_cost_includes_unsuccessful_attempts_and_never_prices_missing_reports() -> None:
    def run(landed: bool, *reports: str) -> land.Repair:
        return land.Repair("branch", datetime.now(), landed, 10, 0,
                           tuple(_shift(1, line).model_dump() for line in reports))

    paid = '{"type":"result","total_cost_usd":0.25}'
    free = '{"type":"result","total_cost_usd":0}'
    accepted = run(True, paid, free)
    refused = run(False, paid)
    assert "Repair attempts: 2" in accepted.used
    assert "cost: $0.250000 (repair 1 $0.250000, repair 2 $0.000000)" in accepted.used
    assert "cost: unknown (repair 1 $0.250000, repair 2 unknown)" in run(True, paid, "").used
    assert "cost: $0.000000" in run(True, free).used
    assert "runs: $0.500000" in land_page._economics([accepted, refused])
    assert "runs: unknown" in land_page._economics([refused])
    legacy = land.Repair("old", datetime.now(), True, 2, 0, (
        {"seconds": 1, "read": None, "cached": None, "wrote": None},))
    assert "cost: unknown" in legacy.used
    assert "runs: unknown" in land_page._economics([accepted, legacy])
    for invalid in ("true", "-1", "NaN", "1e999", '"1"', "null"):
        assert "cost: unknown" in run(True, paid.replace("0.25", invalid)).used
    assert "cost: unknown" in run(True, paid + "\n" + paid).used
    assert "cost: unknown" in run(True, paid, "no receipt").used


def test_failure_before_the_first_checkpoint_keeps_cost_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "repair.db").touch()
    run = SimpleNamespace(run_id="failed", status=land.RunStatus.FAILED, created_at=datetime.now())
    journal = SimpleNamespace(
        reading=contextlib.nullcontext,
        run_records=lambda **kw: [run],
        run_inputs=lambda _: {"work": {"branch": "other", "test": "crew", "shifts": []}},
        events=lambda *a, **kw: [],
    )
    monkeypatch.setattr(land, "_journal", lambda _: journal)
    paid = land.Repair("good", datetime.now(), True, 2, 0, ({"reported_usd": 0.25},))
    done = land._repairs(tmp_path, {"good": paid})
    assert len(done) == 2 and done[1].branch == "other"
    assert "Incomplete crew record" in done[1].used
    assert "1 of 2 recorded runs landed" in land_page._economics(done)
    assert "runs: unknown" in land_page._economics(done)
