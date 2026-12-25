"""``constructicon-land BRANCH --repair CREW``, with crews that are small Python scripts."""

from __future__ import annotations

import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from constructicon.api.repair import CREW_TIMEOUT_S, _judges
from constructicon.api.system import Constructicon
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.e2e.test_land import PRICE, REPO_ROOT, START, Shop

SOON = ("from constructicon.api import land, repair\nrepair.CREW_TIMEOUT_S = 3\n"
        "if __name__ == '__main__':\n    land.main()")
# Fails while a program says "bad". Git has a shell everywhere.
FITS = "git", "-c", "alias.fits=!if grep bad *.py; then exit 1; fi", "fits"
CREW = """import os, pathlib, shutil, subprocess, sys, time
said = sys.stdin.read()
root = pathlib.Path(r'{root}')
with (root / 'crews').open('a') as crews:
    crews.write('{branch} ')
def git(*argv):
    return subprocess.run(['git', *argv], check=True, capture_output=True, text=True).stdout
def land(*argv):
    done = subprocess.run([sys.executable, '-c', {start!r}, *argv], cwd=root / 'my shop',
                          stdin=subprocess.DEVNULL, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
def write(name, text):
    pathlib.Path(name).write_text(text, newline='')
"""


@pytest.fixture
def shop(tmp_path: Path) -> Shop:
    return Shop(tmp_path)


def crew(shop: Shop, branch: str, does: str) -> tuple[str, str, str]:
    """The arguments for a crew that runs these lines."""
    script = shop.root / f"crew of {branch}.py"
    script.write_text(CREW.format(root=shop.root, branch=branch, start=START) + does)
    return branch, "--repair", f'"{sys.executable}" "{script}"'


def repair(shop: Shop, branch: str, does: str, *check: str, exits: int,
           start: str = START) -> list[str]:
    """The lines that the command says."""
    done = shop.typed(*crew(shop, branch, does), "--", *(check or FITS), start=start)
    assert done.returncode == exits, done.stdout + done.stderr
    return (done.stdout + done.stderr).rstrip().splitlines()


def crews(shop: Shop) -> str:
    noted = shop.root / "crews"
    return noted.read_text() if noted.exists() else ""


def test_a_crew_repairs_what_two_branches_break_together(shop: Shop) -> None:
    assert shop.land("cents").returncode == 0 and not (shop.repo / ".gitignore").exists()
    shop.env["PWD"] = str(shop.repo)
    shop.git("branch", "-f", "cents", "main")  # Only the landing has it now.
    before = shop.git("for-each-ref", "refs/heads")
    said = repair(shop, "basket", """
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
    assert "basket-repair is basket with the repair." in said[-3]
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


@pytest.mark.parametrize(("does", "whys"), [
    ("write('test_mine.py', '')\nwrite('mine.toml', '')\nwrite('fits.py', '')", (
        "test_mine.py looks like a test or a setting", "mine.toml is not program code",
        "fits.py is named by your command")),
    ("write('new.py', '')\nwrite('.gitignore', 'new.py')", (".gitignore is not program code",)),
    ("write('other.py', '')", ("the crew changed what others wrote",)),
    # Git finds no conflict in this one: the branch still has what the crew brought back.
    ("write('price.py', git('show', 'HEAD^2:price.py'))", (
        "the crew changed what others wrote",)),
], ids=["a test, a setting and a check", "what Git ignores", "a new file of others",
        "a line of others is undone"])
def test_a_person_looks_at_a_change_that_can_decide(
    shop: Shop, does: str, whys: tuple[str, ...],
) -> None:
    shop.branch("other", {"other.py": "'good'\n", "price.py": PRICE.format(4)})
    assert shop.land("other", *FITS).returncode == 0
    shop.branch("mine", {"mine.py": "'bad'\n"})
    said = repair(shop, "mine", f"{does}\nwrite('mine.py', '')", exits=1)
    assert all(f"    {why}" in "\n".join(said) for why in whys) and "-'bad'" in said, said
    assert len(shop.merges()) == 1
    argv = "constructicon-land", "mine-repair", "--", *FITS
    typed = subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)
    assert said[-1].startswith("An agent stops here") and said[-1].endswith(f" types: {typed}")
    assert shop.land("mine-repair", *FITS).returncode == 0
    shop.git("merge-base", "--is-ancestor", "mine-repair", "refs/constructicon/main")


@pytest.mark.parametrize("wrong", [1, 2])
def test_a_second_crew_gets_the_new_refusal(shop: Shop, wrong: int) -> None:
    shop.branch("mine", {"mine.py": "'bad'\n"})
    said = repair(shop, "mine", f"""
write('mine.py', '' if {wrong} == 1 and 'bad again' in said else f"'bad again{{len(said)}}'")
""", exits=wrong - 1)
    assert crews(shop) == "mine mine "
    assert shop.git("rev-list", "--count", "mine..mine-repair") == "2"
    assert len(shop.merges()) == 2 - wrong
    if wrong == 2:
        assert said[-1].startswith("To go on, fix what is named above, commit, and type: constr")
        assert "mine-repair" in said[-1], said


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
    shop.branch("mine", {"mine.py": "'bad'\n"})
    beats = shop.root / "beats"
    for does, why in (
            ("print('I found nothing')", "the crew changed nothing"),
            ("write('mine.py', '')\nsys.exit(3)", "the crew ended with exit code 3"),
            (f"write('mine.py', '')\nsubprocess.run([sys.executable, '-c', r'''import time\n"
             f"while True:\n  open(r'{beats}', 'a').write('.')\n  time.sleep(.05)'''])",
             "the crew was stopped after 0.05 minutes")):
        said = repair(shop, "mine", does, exits=1, start=SOON)
        assert said[-2] == f"No repair: {why}.", said
        assert said[-1].endswith("commit, and type the same command again."), said
    size = beats.stat().st_size
    time.sleep(0.5)
    assert size and beats.stat().st_size == size  # No process stays.
    assert "mine-repair" not in shop.git("for-each-ref") and shop.merges() == []
    assert not (shop.root / "constructicon-land").exists()
    state, = shop.root.glob(".constructicon/land/*")
    journal = SqliteJournal(state / "repair.db")
    runs = [run.run_id for run in journal.run_records()]
    recorded = {Constructicon(journal=journal).manifest_for_run(run).model_dump_json()
                for run in runs}
    assert len(runs) == 3 and len(recorded) == 1
    kept = str([journal.checkpoint(run, event.path) for run in runs
                for event in journal.events(run, limit=400) if event.kind == "NodeCompleted"])
    assert "I found nothing" in kept and "Not landed" in kept, kept


def test_no_crew_starts_when_none_can_help(shop: Shop) -> None:
    shop.branch("fine", {"fine.py": "1\n"})
    repair(shop, "fine", "", exits=0)
    shop.branch("clash", {"fine.py": "2\n"})
    said = repair(shop, "clash", "", exits=1)
    assert "need somebody who knows both" in said[-2] and "merge " in said[-1], said
    shop.commit({"old.py": "'bad'\n"})
    shop.git("branch", "old")
    assert shop.typed("--drop").returncode == 0
    said = repair(shop, "old", "", exits=1)
    assert "No repair: old landed before" in said[-2], said
    shop.git("branch", "clash-repair")
    said = repair(shop, "clash", "", exits=2)
    assert len(said) == 1 and said[0].endswith("type: git branch -D clash-repair"), said
    assert crews(shop) == ""


@pytest.mark.skipif(os.name == "nt", reason="Windows sends Ctrl+C to a whole console")
@pytest.mark.parametrize("works", ["the crew", "the landing"])
def test_an_interrupted_repair_leaves_nobody_at_work(shop: Shop, works: str) -> None:
    shop.branch("mine", {"mine.py": "'bad'\n"})
    beats = shop.root / "beats"
    beat = f"import time\nwhile True:\n  open(r'{beats}', 'a').write('.')\n  time.sleep(.05)"
    check = FITS if works == "the crew" else (sys.executable, "-c", beat)
    process = subprocess.Popen(
        [sys.executable, "-c", START, *crew(shop, "mine", beat), "--", *check], cwd=shop.repo,
        env=shop.env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    deadline = time.monotonic() + 60
    while not beats.exists():
        assert process.poll() is None and time.monotonic() < deadline
        time.sleep(0.05)
    process.send_signal(signal.SIGINT)
    assert process.wait(30) == 130
    size = beats.stat().st_size
    time.sleep(0.5)
    assert beats.stat().st_size == size
    assert not (shop.root / "constructicon-land").exists()


def test_what_decides_is_known_by_its_name() -> None:
    check = "python", "-m", "shop._verify", "--cov=shop/checks", "run.all.js"
    program = {
        "shop/price.py", "latest.py", "inspect/special.ts", "Contest.java", "ToolTip.tsx",
        "Testimonials.tsx", "city.go", "src/toolbox.rs", "buildings.py", "verify.py", "every.js",
        "shop/__init__.py2/x.py", "lib/__init__.py"}
    decides = {
        "test_price.py", "price_test.go", "src/test/Shop.java", "FooTest.java", "HTTPTests.cs",
        "testing.py", "TESTS/x.py", "x.spec.ts", "spec/x.rb", "spec_helper.rb", "__tests__/x.js",
        "conftest.py", "a/fixtures/x.py", "testdata/x.go", "mocks/x.go", "MockShop.java",
        "e2e/x.ts", "scripts/x.py", "tools/x.go", "ci/x.py", ".hooks/x.py", "a/.x.js",
        "jest.config.js", "globalSetup.ts", "setup.py", "noxfile.py", "sitecustomize.py",
        "build.rs", "Package.swift", "settings.py", "unittests/x.py", "pytest.py", "ShopIT.java",
        "_verify.py", "shop/_Verify.py", "a/_verify/__main__.py", "shop/__init__.py", "checks.py",
        "run.all.js", "README.md", "Makefile", "x.sh", "build.gradle.kts", "x.json", "py"}
    assert {line.split()[0] for line in _judges(program | decides, check)} == decides


def test_the_readme_names_the_time_of_a_crew() -> None:
    readme = " ".join((REPO_ROOT / "README.md").read_text("utf-8").split())
    assert f"for at most {CREW_TIMEOUT_S / 60:g} minutes" in readme
