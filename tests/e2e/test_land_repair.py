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

from constructicon.api.repair import BLOCK, CREW_TIMEOUT_S, _judges
from constructicon.api.system import Constructicon
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.e2e.test_land import CHECK, PRICE, REPO_ROOT, START, Shop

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


def line(*argv: str) -> str:
    """A command as the output has it."""
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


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
        assert said[-1].strip() == line("git", "merge", "--ff-only", f"{ODD}-repair")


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
            (f"write('mine.py', '')\nsubprocess.run([sys.executable, '-c', r'''import time\n"
             f"while True:\n  open(r'{beats}', 'a').write('.')\n  time.sleep(.05)'''])",
             "the crew was stopped after 0.05 minutes")):
        said = repair(shop, ODD, does, exits=1, start=SOON)
        assert said[-2] == f"No repair: {why}.", said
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
    assert len(runs) == 3 and len(recorded) == 1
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


@pytest.mark.skipif(os.name == "nt", reason="Windows does not find it without its parent")
def test_what_a_crew_leaves_at_work_stops_with_the_crew(shop: Shop) -> None:
    shop.branch("mine", {"mine.py": "'bad'\n"})
    beats = shop.root / "beats"
    repair(shop, "mine", f"""
subprocess.Popen([sys.executable, '-c', r'''import time
for _ in range(600):
  open(r'{beats}', 'a').write('.')
  time.sleep(.05)'''])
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
    then, repaired = said.strip().partition("To go on, type")[2], "repair" in works
    assert then == (": " + line("constructicon-land", "mine-repair", "--", *check) if repaired else
                    " the same command again."), said
    done = shop.typed(*(("mine-repair", "--", *check) if repaired else argv))
    assert done.returncode == 0, done.stdout + done.stderr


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
        "doc.py": ("def tea():\n    '''\n    >>> 1, tea()\n    1\n    3\n    '''\n", "3", "4"),
        "check_tea.py": ("def test_tea():\n    x = 1\n    same(tea, 3)\n", "3", "4"),
        "raises.py": ("def no(f):\n    with pytest.raises(E):\n        f()\n",
                      "    with pytest.raises(E):\n        f()\n", "    f()\n"),
        "qa/price.py": ("x = 1\nassert price('tea') == 3\n", "3", "4"),
        "a.cs": ("class A {\n  [Test]\n  void Tea() {\n    Same(3);\n  }\n}\n", "3", "4"),
        "a.cc": ("TEST_F(Shop, Tea) {\n  same(tea, 3);\n}\n", "3", "4")}
    program = {
        "nested.py": ("def tea():\n    def test():\n        return 3\n    x()\n", "3", "4"),
        "next.rs": (RUST, "no test here", "a test"),
        "words.py": ("# What the test wants.\nlatest = contest(3)\ntest = load(3)\n", "3", "4"),
        "above.py": ("def tea():\n    assert ok\n    return 3\n\n\ndef test_it():\n    x()\n",
                     "3", "4"),
        "shift.js": ("function n(a) {\n  // Test for 3.\n  return /3/.test(a) && a >>> 3\n}\n",
                     "3", "4"),
        "a.tsx": ("const a = () =>\n  <b data-test=\"3\">tea</b>\n", "3", "4")}
    both = looks | program
    shop.commit({name: text for name, (text, _, _) in both.items()})
    shop.commit({name: text.replace(old, new) for name, (text, old, new) in both.items()})
    assert [*_judges(both, ("make", "check"), lambda name: shop.git(
        *BLOCK, "HEAD~", "HEAD", "--", name))] == [
        f"{name} has a change that looks like one of a test" for name in sorted(looks)]


def test_the_readme_names_the_time_of_a_crew() -> None:
    readme = " ".join((REPO_ROOT / "README.md").read_text("utf-8").split())
    assert f"for at most {CREW_TIMEOUT_S / 60:g} minutes" in readme
