"""The shards of one suite run it exactly once, or at least one gives no receipt."""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from constructicon import _verify

ROOT = Path(__file__).resolve().parents[1]
PYTEST = (sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider",
          "--import-mode=importlib")
FAULTS = {
    "late-deselect": "import pytest\n@pytest.hookimpl(wrapper=True, tryfirst=True)\n"
                     "def pytest_collection_modifyitems(items):\n"
                     "    yield\n    del items[-1]\n",
    "early-exit": "import pytest\ndef pytest_runtest_logfinish():\n"
                  "    pytest.exit('stopped', returncode=0)\n",
}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    package = tmp_path / "src" / "constructicon"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    (tmp_path / "conftest.py").write_bytes((ROOT / "conftest.py").read_bytes())
    (tmp_path / "pytest.ini").write_text("[pytest]\ntestpaths = tests\n", encoding="utf-8")
    tests = tmp_path / "tests"
    (tests / "nested").mkdir(parents=True)
    for number, name in enumerate(("test_a", "test_b", "nested/test_a", "test_c", "test_d")):
        (tests / f"{name}.py").write_text(
            "import os, pytest\n"
            f"@pytest.mark.parametrize('case', range({number + 1}))\n"
            "def test_case(case): pass\n"
            "@pytest.mark.skip\ndef test_skipped(): pass\n", encoding="utf-8")
    return tmp_path


def _pytest(project: Path, *arguments: str, addopts: str = "") -> tuple[int, set[str], str, str]:
    receipt = project / "receipt"
    receipt.unlink(missing_ok=True)
    done = subprocess.run(
        [*PYTEST, "-v", *arguments],
        cwd=project, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60,
        env={**os.environ, "PYTHONPATH": str(project / "src"), "GITHUB_OUTPUT": str(receipt),
             "PYTEST_ADDOPTS": addopts}, check=False)
    ran = {line.split(" ")[0] for line in done.stdout.splitlines()
           if " PASSED " in line or " SKIPPED " in line}
    published = receipt.read_text(encoding="utf-8") if receipt.exists() else ""
    return done.returncode, ran, published, done.stdout + done.stderr


def _shares(output: str) -> list[tuple[str, str, str]]:
    return re.findall(r"^  share (\d+): (\d+) tests, ([0-9a-f]{64})$", output, re.M)


def test_the_shards_run_the_unsplit_suite_exactly_once(project: Path) -> None:
    code, whole, published, output = _pytest(project)
    assert code == 0 and len(whole) == 20 and published == "", output
    seen: list[str] = []
    receipts = set()
    for number in (1, 2, 3):
        code, ran, published, output = _pytest(project, "--shard", f"{number}/3")
        assert code == 0, output
        name, _, receipt = published.partition("=")
        assert name == f"shard-{number}" and receipt.startswith("20 tests in 3 shares, ")
        assert f"\nshard {number}/3 receipt: {receipt}" in output
        # The log gives every share, so that differing receipts can be traced to one.
        shares = _shares(output)
        assert [int(count) for _, count, _ in shares] == [9, 8, 3]
        assert int(shares[number - 1][1]) == len(ran)
        receipts.add((receipt, *shares))
        seen += ran
    assert sorted(seen) == sorted(whole)
    assert len(receipts) == 1


def test_a_different_collection_or_split_gives_a_different_receipt(project: Path) -> None:
    before = _pytest(project, "--shard", "1/3")
    receipts = {before[2], _pytest(project, "--shard", "1/4")[2]}
    changed = project / "tests" / "test_d.py"
    # The same number of tests under another name: a count alone would agree.
    changed.write_text(changed.read_text(encoding="utf-8").replace("test_case", "test_other"),
                       encoding="utf-8")
    after = _pytest(project, "--shard", "1/3")
    receipts.add(after[2])
    assert len(receipts) == 3 and "" not in receipts
    assert [old[0] for old, new in zip(_shares(before[3]), _shares(after[3]), strict=True)
            if old != new] == ["2"]


def test_a_shard_refuses_pytest_addopts_by_name(project: Path) -> None:
    code, ran, published, output = _pytest(
        project, "--shard", "1/3", addopts="--deselect tests/test_a.py")
    assert code == 4 and not ran and published == ""
    assert "--shard 1/3: refused while PYTEST_ADDOPTS is set" in output


def test_plain_verify_never_reports_a_shard_from_pytest_addopts_as_the_suite(
    project: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(_verify, "STEPS", (("pytest", (*PYTEST, "-q")),))
    monkeypatch.setattr(sys, "argv", ["verify"])
    monkeypatch.chdir(project)
    monkeypatch.setenv("PYTHONPATH", str(project / "src"))
    monkeypatch.setenv("PYTEST_ADDOPTS", "")
    _verify.main()
    assert "\nverify OK: lint, types, layer contract, tests\n" in capfd.readouterr().out
    monkeypatch.setenv("PYTEST_ADDOPTS", "--shard=1/3")
    with pytest.raises(SystemExit) as refused:
        _verify.main()
    out, err = capfd.readouterr()
    assert refused.value.code == 1 and "verify OK" not in out
    assert "verify FAILED: pytest (returncode=4)" in out
    assert "refused while PYTEST_ADDOPTS is set" in err


@pytest.mark.parametrize(("name", "text", "said"), [
    ("tests/test_a.py", "def test_case(): pass\n",
     "verify OK: lint, types, layer contract, tests\n"),
    ("tests/test_b.py", "from pathlib import Path\nfirst = Path(__file__ + '.ran')\n"
     "def test_case():\n    if not first.exists():\n        first.touch()\n        assert 0\n",
     "verify OK, but shard 3/4 only alone: lint, types, layer contract, tests"),
    ("tests/test_c.py", "def test_case(): assert 6 == 600\n", "assert 6 == 600"),
    ("tests/conftest.py", "import os\ndef pytest_runtest_logfinish():\n    os._exit(0)\n",
     "The shards do not prove that they ran the whole suite."),
], ids=("passes", "passes alone", "fails", "stops early with exit code 0"))
def test_shards_side_by_side_are_the_whole_suite(
    project: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str],
    name: str, text: str, said: str,
) -> None:
    (project / name).write_text(text, encoding="utf-8")
    monkeypatch.setattr(_verify, "STEPS", (("pytest", (*PYTEST, "-q")),))
    monkeypatch.setattr(sys, "argv", ["verify", "--at-once", "1"])
    monkeypatch.chdir(project)
    monkeypatch.setenv("PYTHONPATH", str(project / "src"))
    monkeypatch.setenv("PYTEST_ADDOPTS", "")
    passes = said.startswith("verify OK")
    with contextlib.nullcontext() if passes else pytest.raises(SystemExit):
        _verify.main()
    out = capfd.readouterr().out
    assert said in out and out.count("\n-- shard ") == 4, out
    assert ("verify FAILED: pytest (returncode=1)\n" in out) is not passes, out


@pytest.mark.parametrize("fault", FAULTS)
def test_a_shard_that_ran_less_than_its_share_refuses(project: Path, fault: str) -> None:
    (project / "tests" / "conftest.py").write_text(FAULTS[fault], encoding="utf-8")
    code, _, published, output = _pytest(project, "--shard", "1/3")
    assert code == 1 and published == "" and "shard 1/3 refused" in output, output


def test_a_failing_test_or_a_mere_collection_gives_no_receipt(project: Path) -> None:
    code, _, published, output = _pytest(project, "--shard", "1/3", "--collect-only")
    assert code == 1 and published == ""
    assert "shard 1/3 refused, no receipt: the 0 tests that ran are not the 9 of" in output
    (project / "tests" / "nested" / "test_a.py").write_text(
        "def test_fails(): assert False\n", encoding="utf-8")
    code, _, published, output = _pytest(project, "--shard", "1/3")
    assert code == 1 and published == ""
    assert "shard 1/3 publishes no receipt: pytest exit status 1" in output


def test_a_test_that_ends_the_process_leaves_exit_code_0_but_no_receipt(project: Path) -> None:
    """pytest cannot refuse here, so the workflow step after it must (test_merge_ci_gates)."""
    (project / "tests" / "nested" / "test_a.py").write_text(
        "import os\ndef test_ends(): os._exit(0)\n", encoding="utf-8")
    code, _, published, output = _pytest(project, "--shard", "1/3")
    assert code == 0 and published == "", output


def test_the_tests_of_a_shard_cannot_reach_the_receipt_file(project: Path) -> None:
    (project / "tests" / "nested" / "test_a.py").write_text(
        "import os\ndef test_hidden(): assert 'GITHUB_OUTPUT' not in os.environ\n",
        encoding="utf-8")
    code, _, published, output = _pytest(project, "--shard", "1/3")
    assert code == 0 and published.startswith("shard-1="), output


@pytest.mark.parametrize("name", ["0/3", "4/3", "1", "1/0", "a/b", "-1/3", ""])
def test_a_malformed_shard_is_refused(project: Path, name: str) -> None:
    code, ran, published, output = _pytest(project, f"--shard={name}")
    assert code == 4 and not ran and published == ""
    assert "expected K/N with 1 <= K <= N" in output


def _git(project: Path, *arguments: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *arguments],
                   cwd=project, stdin=subprocess.DEVNULL, capture_output=True, check=True)


def _land_like(
    project: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str],
    branch: str, step: str = "",
) -> tuple[bool, str]:
    """Verify, as a landing does, a branch that adds `branch` to a committed project."""
    (project / ".gitignore").write_text("ignored*\n", encoding="utf-8")
    old = project / "tests" / "test_new.py"
    old.write_text("def test_old(): pass\n", encoding="utf-8")
    _git(project, "init", "-b", "main")
    _git(project, "add", ".")
    _git(project, "commit", "-m", "base")
    _git(project, "checkout", "-b", "work")
    old.write_text("def test_old(): pass\n" + branch, encoding="utf-8")
    _git(project, "commit", "-am", "work")
    # A developer's own ignore file must hide nothing: a landing does not have it.
    (project / ".git" / "mine").write_text("left*\n", encoding="utf-8")
    _git(project, "config", "core.excludesFile", str(project / ".git" / "mine"))
    (project / "before.txt").touch()
    monkeypatch.setattr(_verify, "STEPS", (
        ("lint", (sys.executable, "-c", step)), ("pytest", (*PYTEST, "-q"))))
    monkeypatch.setattr(sys, "argv", ["verify", "--at-once", "1"])
    monkeypatch.chdir(project)
    monkeypatch.setenv("PYTHONPATH", str(project / "src"))
    monkeypatch.setenv("PYTEST_ADDOPTS", "")
    try:
        _verify.main()
    except SystemExit:
        return False, capfd.readouterr().out
    return True, capfd.readouterr().out


@pytest.mark.parametrize(("branch", "step", "last"), [
    ("import pytest\nclass TestA:\n    @pytest.mark.skipif(False, reason='')\n"
     "    async def test_bad(self): assert 0\n", "",
     "verify FAILED: changed tests (returncode=1). The suite did not start."),
    ("def test_new(): pass\n",
     "for name in ['ignored', *(f'left{n}' for n in range(6))]: open(name, 'w')",
     "verify FAILED: new files, name them in .gitignore: left0, left1, left2, left3, left4, ...."
     " The suite did not start."),
    ("def test_new(): pass\n", "raise SystemExit(2)",
     "verify FAILED: lint (returncode=2). The suite did not start."),
], ids=("a changed test fails", "a step leaves files", "a step fails"))
def test_a_bad_branch_is_refused_before_the_suite(
    project: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str],
    branch: str, step: str, last: str,
) -> None:
    passed, out = _land_like(project, monkeypatch, capfd, branch, step)
    assert not passed and out.rstrip().endswith(last) and "-- shard " not in out, out
    assert ("FAILED tests/test_new.py::TestA::test_bad" in out) is ("changed" in last), out


@pytest.mark.parametrize(("branch", "ran"), [
    ("def test_new(): pass\n", "tests/test_new.py::test_new\n"),
    # Too long for a command line on Windows, so the file stands for its tests.
    ("".join(f"def test_{'x' * 900}{n}(): pass\n" for n in range(40)), "tests/test_new.py\n"),
    ("class TestNone:\n    def __init__(self): pass\n    def test_no(self): assert 0\n",
     "tests/test_new.py\n"),
    ("def test_new():\n    try: open('ignored', 'x')\n"
     "    except FileExistsError: return\n    assert 0\n",
     "tests/test_new.py::test_new\n"),
], ids=("by name", "by file", "one that pytest does not collect", "one that fails once"))
def test_a_good_change_runs_its_tests_and_then_the_whole_suite(
    project: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str],
    branch: str, ran: str,
) -> None:
    passed, out = _land_like(project, monkeypatch, capfd, branch)
    assert passed and f"-q {ran}" in out and out.count("\n-- shard ") == 4, out
    assert "test_old" not in out.split("-- shard ")[0], out


def test_the_changed_tests_of_a_merge_are_those_that_differ_from_its_first_parent(
    project: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str],
) -> None:
    _git(project, "init", "-b", "main")
    _git(project, "add", ".")
    _git(project, "commit", "-m", "base")
    # The target is not `main`, and it has a test that `main` does not have.
    _git(project, "checkout", "-b", "develop")
    (project / "tests" / "test_theirs.py").write_text("def test_theirs(): pass\n",
                                                      encoding="utf-8")
    _git(project, "add", ".")
    _git(project, "commit", "-m", "theirs")
    _git(project, "checkout", "-b", "work")
    (project / "tests" / "test_ours.py").write_text("def test_ours(): pass\n", encoding="utf-8")
    _git(project, "add", ".")
    _git(project, "commit", "-m", "ours")
    # As a landing does: HEAD is the merge, and `develop` stays where it was before it.
    _git(project, "checkout", "--detach", "develop")
    _git(project, "merge", "--no-ff", "-m", "merge", "work")
    monkeypatch.chdir(project)
    monkeypatch.setenv("PYTHONPATH", str(project / "src"))
    monkeypatch.setenv("PYTEST_ADDOPTS", "")
    _verify._refuse_early((*PYTEST, "-q"), [], None)
    out = capfd.readouterr().out
    assert "-q tests/test_ours.py::test_ours\n" in out, out


def test_a_changed_sample_that_is_no_python_has_no_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("test_sample.py").write_text("def (", encoding="utf-8")
    assert _verify._changed_tests("diff --git a b\n+++ b/test_sample.py\n@@ -0,0 +1 @@\n") == []
