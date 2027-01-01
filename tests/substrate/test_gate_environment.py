"""A check is evidence only about the code it used: the gate's Python must find the merge.

Regression for issue #660: a check started in the prepared merge, but imported the
project from the developer's checkout through an editable install, and a broken
merge passed. Every case here uses a real virtual environment and a real check.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import venv
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from constructicon.core.address import GitSha
from constructicon.core.effect import CheckResult
from constructicon.substrate.gates import environment, renewed, runner
from constructicon.substrate.gates.runner import CheckSpec, GateRunner, Which, _Said
from constructicon.substrate.git.authority import GitAuthority
from tests.gitworld import push_to_main, seed_authority

SOURCE = "src/calcdemo/__init__.py"
MAIN = "\n\ndef main():\n    return add(1, 2) != 3\n"
GOOD = "def add(a, b):\n    return a + b\n" + MAIN
BETTER = "def add(a, b):\n    return b + a\n" + MAIN
BROKEN = "def add(a, b):\n    return a - b\n" + MAIN
CHECK = "from calcdemo import add\n\nassert add(1, 2) == 3, 'add is broken'\n"
PROJECT = ('[project]\nname = "calcdemo"\nversion = "0"\n[project.scripts]\n'
           'calcrun = "calcdemo:main"\n[build-system]\nrequires = ["{0}"]\n'
           'build-backend = "{1}"\n')
HATCHLING = PROJECT.format("hatchling", "hatchling.build")
SETUPTOOLS = PROJECT.format("setuptools", "setuptools.build_meta")
LOCK = "[[package]]\nname = 'calcdemo'\nsource = { editable = '.' }\n"
SCRIPTS = "Scripts" if os.name == "nt" else "bin"


class World:
    """A developer's checkout, their environment, and the authority that gates merges."""

    def __init__(self, root: Path, files: dict[str, str]) -> None:
        self.root, self.checkout = root, root / "checkout"
        self.repo = seed_authority(root, files)
        self.base = self._git("rev-parse", "main", cwd=self.repo)
        self._git("clone", "-q", str(self.repo), str(self.checkout), cwd=root)
        self.install(root / "venv")
        self.authority = GitAuthority(self.repo, root / "workspaces")

    def install(self, folder: Path) -> None:
        """Make a new environment, which the next checks use."""
        venv.create(folder, with_pip=False)
        self.scripts = folder / SCRIPTS
        self.python = str(self.scripts / ("python.exe" if os.name == "nt" else "python"))
        self.site = next(folder.glob("**/site-packages"))

    @staticmethod
    def _git(*argv: str, cwd: Path) -> str:
        return subprocess.run(["git", *argv], cwd=cwd, check=True, capture_output=True,
                              text=True).stdout.strip()

    def link(self, folder: Path | None = None) -> None:
        """What an editable install leaves: a path file that its record names."""
        self.record("calcdemo", {"_calcdemo.pth": f"{folder or self.checkout / 'src'}\n"},
                    editable=True)

    def forget_the_name(self) -> None:
        """Leave the history of the linked folder as the only sign of whose it is."""
        (self.site / "calcdemo-0.dist-info/METADATA").write_text(
            "Metadata-Version: 2.1\nName: another-name\nVersion: 0\n")

    def record(self, name: str, files: dict[str, str], *, editable: bool | None = None) -> None:
        info = self.site / f"{name}-0.dist-info"
        for file, text in files.items():
            (self.site / file).parent.mkdir(parents=True, exist_ok=True)
            (self.site / file).write_text(text, "utf-8")
        info.mkdir()
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 0\n")
        (info / "RECORD").write_text("".join(f"{file},,\n" for file in files))
        if editable is not None:
            (info / "direct_url.json").write_text(json.dumps({
                "url": self.checkout.as_uri(), "dir_info": {"editable": editable}}))

    def runner(self, *argv: str, checkout: bool = False) -> GateRunner:
        def mint(_lease: object, draft: object) -> SimpleNamespace:
            return SimpleNamespace(attestation_id="minted")

        journal: Any = SimpleNamespace(mint_attestation=mint)
        return GateRunner(journal=journal, authority=self.authority, target_ref="refs/heads/main",
                          checks=(CheckSpec("check", argv or (self.python, "tests/check.py")),),
                          checkout=checkout)

    def checks(self, changes: dict[str, str], *argv: str) -> tuple[CheckResult, ...]:
        """Gate a merge that makes these changes. The checkout never sees them."""
        candidate = push_to_main(self.repo, changes, "candidate")
        self._git("update-ref", "refs/heads/main", self.base, cwd=self.repo)
        context: Any = SimpleNamespace(run_lease=None, manifest_hash="sha256:" + "a" * 64)
        return self.runner(*argv)._verify(context, candidate).checks

    def only(self, changes: dict[str, str], *argv: str) -> CheckResult:
        result, = self.checks(changes, *argv)
        return result

    def refusal(self, changes: dict[str, str] | None = None) -> str:
        result = self.only(changes or {SOURCE: BROKEN})
        assert result.status == "infrastructure_error", result
        assert result.detail.startswith("refused: these checks would not test the merge: ")
        return result.detail


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    monkeypatch.delenv("PYTHONPATH", raising=False)
    return World(tmp_path, {
        SOURCE: GOOD, "tests/check.py": CHECK, "pyproject.toml": HATCHLING})


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv to install a project")
@pytest.mark.parametrize(("project", "source"), [
    (HATCHLING, SOURCE), (SETUPTOOLS, SOURCE),
    (SETUPTOOLS, "calcdemo/__init__.py"),  # served by an import hook, not by a path
], ids=["hatchling", "setuptools", "setuptools-hook"])
def test_a_real_editable_install_tests_the_merge(
    tmp_path: Path, project: str, source: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PYTHONPATH", raising=False)
    world = World(tmp_path, {source: GOOD, "tests/check.py": CHECK, "pyproject.toml": project})
    subprocess.run(["uv", "pip", "install", "-q", "--python", world.python, "-e",
                    str(world.checkout)], check=True, capture_output=True, timeout=300)
    good = world.only({source: BETTER})
    assert good.status == "passed", good.detail
    broken = world.only({source: BROKEN})
    assert broken.status == "failed" and "add is broken" in broken.detail
    calcrun = str(world.scripts / "calcrun")  # the script names the developer's Python
    assert world.only({source: BETTER}, calcrun).status == "passed"
    assert world.only({source: BROKEN}, calcrun).status == "failed"


CHILD = ("import os, shutil, subprocess, sys\n\n"
         "code = 'from calcdemo import add; assert add(1, 2) == 3'\n"
         "keep = {{k: os.environ[k] for k in ('PATH', 'SYSTEMROOT') if k in os.environ}}\n"
         "subprocess.run([{0}, '-c', code], check=True, env={1})\n")


@pytest.mark.parametrize(("program", "env"), [
    ("sys.executable", "None"), ("sys.executable, '-I'", "None"),
    ("sys.executable, '-E'", "keep"), ("shutil.which('python')", "keep"),
])
def test_a_child_python_finds_the_merge_too(world: World, program: str, env: str) -> None:
    world.link()
    child = CHILD.format(program, env)
    # The good case has one result, so a child with cleared variables wrote no bytecode.
    good = world.only({SOURCE: BETTER, "tests/check.py": child})
    assert good.status == "passed", good.detail
    assert world.checks({SOURCE: BROKEN, "tests/check.py": child})[0].status == "failed"


@pytest.mark.parametrize("argv", [
    ("python", "tests/check.py"), ("python", "-I", "tests/check.py"),
    ("git", "-c", "alias.check=!python -I tests/check.py", "check"),
])
def test_a_check_that_names_no_folder_uses_the_same_environment(
    world: World, argv: tuple[str, ...], monkeypatch: pytest.MonkeyPatch,
) -> None:
    world.link()
    monkeypatch.setenv("PATH", f"{world.scripts}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("PYTHONPATH", str(world.checkout / "src"))
    good = world.only({SOURCE: BETTER}, *argv)
    assert good.status == "passed", good.detail
    broken = world.only({SOURCE: BROKEN}, *argv)
    assert broken.status == "failed" and "add is broken" in broken.detail


def test_a_relative_program_is_the_merges_or_the_callers_environment(
    world: World, monkeypatch: pytest.MonkeyPatch,
) -> None:
    world.link()
    monkeypatch.chdir(world.root)
    python = os.path.join("venv", SCRIPTS, "python")
    assert world.only({SOURCE: BETTER}, python, "tests/check.py").status == "passed"
    assert world.only({SOURCE: BROKEN}, python, "tests/check.py").status == "failed"


def test_a_program_that_the_merge_does_not_have_is_not_taken_from_the_callers_folder(
    world: World, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(world.checkout)
    program = world.checkout / "check.bat"
    program.write_text("@exit /b 0\n" if os.name == "nt" else "#!/bin/sh\n")
    program.chmod(0o755)
    result = world.only({SOURCE: BETTER}, os.path.join(".", "check.bat"))
    assert result.status == "infrastructure_error", result
    assert "the merge has no program" in result.detail


@pytest.mark.skipif(os.name != "nt", reason="only Windows starts it from the gate's own folder")
def test_a_relative_script_is_the_merges_not_the_checkouts(
    world: World, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(world.checkout)
    (world.checkout / "check.bat").write_text("@exit /b 0\n")
    result = world.only({"check.bat": "@exit /b 7\n"}, ".\\check.bat")
    assert result.status == "failed", result


def test_a_python_outside_any_environment_is_replaced_too(
    world: World, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The link is in the user's own packages, and the command names a system Python."""
    base = Path(sys.base_prefix, "python.exe" if os.name == "nt" else "bin/python3")
    monkeypatch.setenv("PYTHONUSERBASE", str(world.root / "user"))
    asked = subprocess.run([str(base), "-c", "import site; print(site.getusersitepackages())"],
                           check=True, capture_output=True, text=True).stdout.strip()
    world.site = Path(asked)
    world.site.mkdir(parents=True)
    world.link()
    world.record("tool", {"tool.py": "X = 1\n"})  # Its lock file says nothing about these.
    good = world.only({SOURCE: BETTER, "uv.lock": LOCK}, str(base), "tests/check.py")
    assert good.status == "passed", good.detail
    broken = world.only({SOURCE: BROKEN}, str(base), "tests/check.py")
    assert broken.status == "failed" and "add is broken" in broken.detail


@pytest.mark.skipif(os.name == "nt", reason="Windows does not read a script's first line")
def test_a_script_keeps_its_options_but_not_its_python(world: World) -> None:
    world.link()
    tool = world.scripts / "tool"
    tool.write_text(f"#!/usr/bin/env -S {world.python} -W error\n"
                    "import calcdemo, sys, warnings\n"
                    "warnings.warn('careful') if sys.argv[1:] else None\n"
                    "assert calcdemo.add(1, 2) == 3, 'add is broken'\n")
    tool.chmod(0o755)
    child = "import subprocess\n\nsubprocess.run(['tool', *{0}], check=True)\n"
    for argv in ((str(tool),), (world.python, "tests/check.py")):
        quiet = {"tests/check.py": child.format([])}
        good = world.only({SOURCE: BETTER, **quiet}, *argv)
        assert good.status == "passed", good.detail
        assert "add is broken" in world.only({SOURCE: BROKEN, **quiet}, *argv).detail
    loud = world.only({SOURCE: BETTER, "tests/check.py": child.format(["loud"])})
    assert loud.status == "failed" and "UserWarning: careful" in loud.detail


@pytest.mark.skipif(os.name == "nt", reason="needs symbolic links")
def test_a_linked_package_that_the_merge_deletes_is_refused(world: World) -> None:
    (world.site / "calcdemo").symlink_to(world.checkout / "src/calcdemo")
    assert world.only({SOURCE: BETTER}).status == "passed"
    assert world.only({SOURCE: BROKEN}).status == "failed"
    World._git("mv", "src/calcdemo", "src/moved", cwd=world.checkout)
    World._git("-c", "user.name=t", "-c", "user.email=t@test.invalid", "commit", "-qm", "moved",
               cwd=world.checkout)
    moved = GitSha(World._git("rev-parse", "HEAD", cwd=world.checkout))
    World._git("fetch", "-q", str(world.checkout), "HEAD", cwd=world.repo)
    World._git("reset", "-q", "--hard", "HEAD~1", cwd=world.checkout)
    context: Any = SimpleNamespace(run_lease=None, manifest_hash="sha256:" + "a" * 64)
    result, = world.runner()._verify(context, moved).checks
    assert "links to code that the merge does not have" in result.detail


def test_a_second_python_in_a_command_is_refused(world: World) -> None:
    world.link()
    base = Path(sys.base_prefix, "python.exe" if os.name == "nt" else "bin/python3")
    result = world.only({SOURCE: BROKEN}, world.python, "tests/check.py", str(base))
    assert "names a second Python" in result.detail


def test_code_that_only_the_checkout_has_is_not_there_for_a_check(world: World) -> None:
    world.link()
    (world.checkout / "src/leftover.py").write_text("X = 1\n")
    result = world.only({"tests/check.py": "import leftover\n"})
    assert result.status == "failed" and "No module named 'leftover'" in result.detail


def test_what_the_merge_cannot_replace_is_refused_by_name(world: World) -> None:
    copied = {"calcdemo/__init__.py": GOOD}
    world.record("calcdemo", copied)
    assert "calcdemo is not linked to a folder" in world.refusal()
    shutil.rmtree(world.site / "calcdemo-0.dist-info")
    shutil.rmtree(world.site / "calcdemo")

    # Another name proves nothing when the copy was made from this repository.
    world.record("renamed", copied, editable=False)
    assert "renamed is not linked to a folder" in world.refusal()
    shutil.rmtree(world.site / "renamed-0.dist-info")
    shutil.rmtree(world.site / "calcdemo")

    world.link()
    assert "the merge does not have that folder" in _without_source(world)
    (world.site / "_table.py").write_text("X = 1\n")
    (world.site / "calcdemo-0.dist-info/RECORD").write_text("_calcdemo.pth,,\n_table.py,,\n")
    assert "built _table.py" in world.refusal()


def _without_source(world: World) -> str:
    (world.checkout / "other").mkdir()
    path = world.site / "_calcdemo.pth"
    before = path.read_text()
    path.write_text(f"{world.checkout / 'other'}\n")
    try:
        return world.refusal()
    finally:
        path.write_text(before)


def test_an_import_hook_for_a_folder_with_another_name_is_refused(world: World) -> None:
    hook = f"MAPPING: dict[str, str] = {{'calcdemo': {str(world.checkout / 'src')!r}}}\n"
    world.record("calcdemo", {"__editable___calcdemo_0_finder.py": hook}, editable=True)
    assert "maps the package calcdemo to" in world.refusal()

    # The hook that setuptools makes, as pip leaves it.
    shutil.rmtree(world.site / "calcdemo-0.dist-info")
    world.record("calcdemo", {
        "__editable___calcdemo_0_finder.py": hook.replace("src", f"src{os.sep}calcdemo".replace(
            "\\", "\\\\")),
        "__pycache__/__editable___calcdemo_0_finder.cpython-312.pyc": ""}, editable=True)
    result = world.only({SOURCE: BROKEN}, world.python, "tests/check.py")
    assert result.status == "failed", result.detail


def test_a_command_may_not_keep_a_path_into_the_callers_environment(world: World) -> None:
    world.link()
    for argv in ((world.python, "-c", "pass", f"--with={world.scripts / 'tool'}"),
                 (world.python, str(world.scripts / "missing"))):
        result = world.only({SOURCE: BROKEN}, *argv)
        assert result.status == "infrastructure_error"
        assert "the command names the caller's environment" in result.detail


def test_a_folder_with_an_equals_sign_is_a_working_copy_too(world: World) -> None:
    copy = world.root / "a=b" / "shop"
    copy.parent.mkdir()
    world._git("worktree", "add", "-q", "--detach", copy.as_posix(), cwd=world.checkout)
    for word in ("--rootdir={}", "{}/tests", "--override-ini=cache_dir={}/c"):
        result = world.only({SOURCE: BROKEN}, world.python, "-c", "", word.format(copy.as_posix()))
        assert result.status == "infrastructure_error", result
        assert "names a working copy" in result.detail
    elsewhere = (world.root / "x=y" / "shop").as_posix()
    result = world.only({SOURCE: BETTER}, world.python, "-c", "", f"--rootdir={elsewhere}")
    assert result.status == "passed", result.detail


@pytest.mark.parametrize("options", ["--rootdir={0} -c {0}/pyproject.toml", "{0}/tests"],
                         ids=["settings", "tests"])
def test_pytest_addopts_may_not_name_a_working_copy(
    world: World, monkeypatch: pytest.MonkeyPatch, options: str,
) -> None:
    world.record("pytest", {"pytest.py": ""})  # Whether the check starts is all that counts.
    command = (world.python, "-m", "pytest")
    elsewhere = (world.root / "elsewhere").as_posix()
    monkeypatch.setenv("PYTEST_ADDOPTS", f"-q --maxfail=1 --rootdir={elsewhere}")
    allowed = world.only({SOURCE: BETTER}, *command)
    assert allowed.status == "passed", allowed.detail

    monkeypatch.setenv("PYTEST_ADDOPTS", "-q " + options.format(world.checkout.as_posix()))
    result = world.only({SOURCE: BROKEN}, *command)
    assert result.status == "infrastructure_error", result
    assert "PYTEST_ADDOPTS" in result.detail
    with pytest.raises(environment.Unprovable, match="PYTEST_ADDOPTS"):
        runner.start(world.authority, ("uv", "run", "pytest"), world.root / "merge", {}, (),
                     None, [])


def test_a_link_out_of_any_repository_is_refused(world: World) -> None:
    folder = world.root / "loose/src"
    folder.mkdir(parents=True)
    world.link(folder)
    assert "is in no Git repository" in world.refusal()


def test_a_workspace_inside_the_checkout_is_refused(world: World) -> None:
    world.link()
    world.authority = GitAuthority(world.repo, world.checkout / "workspaces")
    assert "is inside a working copy" in world.refusal()


def test_a_clone_that_is_behind_and_ahead_is_still_the_merges_own(world: World) -> None:
    """Found on a public project: the clone lacked the newest commit, so its code was used."""
    world.link()
    world.forget_the_name()
    world._git("-c", "user.name=t", "-c", "user.email=t@test.invalid", "commit", "-q",
               "--allow-empty", "-m", "only here", cwd=world.checkout)
    world.base = push_to_main(world.repo, {"note.txt": "only there\n"}, "newer")
    good = world.only({SOURCE: BETTER})
    assert good.status == "passed", good.detail
    assert world.only({SOURCE: BROKEN}).status == "failed"


def test_a_shallow_clone_that_shows_no_common_commit_is_refused(world: World) -> None:
    world.link()
    head = World._git("-c", "user.name=t", "-c", "user.email=t@test.invalid", "commit-tree",
                      "HEAD^{tree}", "-p", "HEAD", "-m", "newer", cwd=world.checkout)
    World._git("reset", "-q", "--hard", head, cwd=world.checkout)
    (world.checkout / ".git/shallow").write_text(f"{head}\n")
    world.forget_the_name()
    assert "is a shallow clone" in world.refusal()


def test_a_working_copy_that_git_cannot_read_is_refused(world: World) -> None:
    world.link()
    world.forget_the_name()
    (world.checkout / ".git/HEAD").write_text("damaged\n")
    assert "rev-list" in world.refusal()


def test_other_projects_of_the_caller_stay_available(world: World) -> None:
    """A dependency from another folder, and a fixture that borrows its name, are not the merge."""
    world.link()
    other = world.root / "helper/src"
    other.mkdir(parents=True)
    (other / "helper.py").write_text("X = 1\n")
    (world.site / "helper.pth").write_text(f"{other}\n")
    world.record("borrowed", {"borrowed.py": "X = 1\n"})
    result = world.only({
        "tests/check.py": CHECK + "import borrowed, helper\n",
        "tests/data/pyproject.toml": HATCHLING.replace("calcdemo", "borrowed")})
    assert result.status == "passed", result.detail


def test_a_folder_of_an_installed_package_is_not_the_merges(world: World) -> None:
    """Found on FastAPI: uv puts the environment in the checkout, and a package names itself."""
    world.install(world.checkout / ".venv")
    world.link()
    world.record("vendor", {"vendor.pth": "_vendor\n", "_vendor/inner.py": "X = 1\n"})
    good = world.only({SOURCE: BETTER, "tests/check.py": CHECK + "import inner\n"})
    assert good.status == "passed", good.detail
    assert world.only({SOURCE: BROKEN}).status == "failed"


def test_a_project_without_code_has_no_copy_that_a_check_could_use(world: World) -> None:
    """Found on FastMCP, whose top project only names the other ones."""
    world.link()
    world.record("workspace", {}, editable=True)
    assert "workspace is not linked to a folder" in world.refusal()  # No record, no proof.
    (world.site / "workspace-0.dist-info/RECORD").write_text("workspace-0.dist-info/METADATA,,\n")
    assert world.only({SOURCE: BETTER}).status == "passed"
    assert world.only({SOURCE: BROKEN}).status == "failed"


def test_a_package_that_the_merge_does_not_lock_is_refused(world: World) -> None:
    world.link()
    world.record("humanize", {"humanize.py": "X = 1\n"})
    with_it = LOCK + "[[package]]\nname = 'humanize'\nversion = '0'\n"
    assert world.only({SOURCE: BETTER, "uv.lock": with_it}).status == "passed"
    for lock in (LOCK, with_it.replace("'0'", "'1'")):
        result = world.only({SOURCE: BETTER, "uv.lock": lock})
        assert (result.name, result.status) == ("packages", "failed"), result
        assert "not in the lock file of the merge: humanize 0\n" in result.detail
    assert "uv.lock of the merge cannot be read" in world.refusal({"uv.lock": "<<<<<<< main\n"})


FOLDER: dict[str, Any] = {"dir_info": {}}
COMMIT = {"vcs_info": {"vcs": "git", "commit_id": "c0ffee"}}


@pytest.mark.parametrize(("name", "version", "origin", "locked", "known"), [
    ("Zope.Interface", "2024.07.04", {}, "name = 'zope-interface'\nversion = '2024.7.4'", True),
    ("one", "1.0.post1", {}, "name = 'one'\nversion = '1.0-1'", True),
    ("one", "1.0", {}, "name = 'one'\nversion = '1.0.0'", True),
    ("one", "1.0", {}, "name = 'one'\nversion = '1.0rc1'", False),
    ("one", "1.0rc1", {}, "name = 'one'\nversion = '1.0.0-c1'", True),
    ("one", "1.0.alpha", {}, "name = 'one'\nversion = '1.0a0'", True),
    ("one", "1.0.post1", {}, "name = 'one'\nversion = '1.0.1'", False),
    ("one", "1.0.post0", {}, "name = 'one'\nversion = '1.0'", False),
    ("one", "1!1.0", {}, "name = 'one'\nversion = '1.1'", False),
    ("one", "1.0+cu118", {}, "name = 'one'\nversion = '1.0'", False),
    ("one", "1", FOLDER, "name = 'one'\nversion = '2'\nsource = { editable = 'one' }", True),
    ("one", "1", FOLDER, "name = 'one'\nsource = { editable = 'one' }", True),
    ("one", "1", FOLDER, "name = 'two'\nversion = '1'", False),
    ("one", "1", COMMIT, "name = 'one'\nversion = '1'\nsource = { git = 'u#c0ffee' }", True),
    ("one", "1", COMMIT, "name = 'one'\nversion = '1'\nsource = { git = 'u#decade' }", False),
    ("pip", "26", {}, "name = 'two'\nversion = '1'", True),
])
def test_a_lock_file_names_a_package_in_any_usual_spelling(
    tmp_path: Path, name: str, version: str, origin: dict[str, Any], locked: str, known: bool,
) -> None:
    found = [{"name": name, "version": version, "origin": origin}]
    assert environment._unlocked(found, tmp_path) == []  # Nothing is known without a lock file.
    (tmp_path / "poetry.lock").write_text(f"[[package]]\n{locked}\n")
    assert environment._unlocked(found, tmp_path) == ([] if known else [f"{name} {version}"])


def test_a_check_without_python_runs_as_it_is(world: World) -> None:
    assert world.only({SOURCE: BETTER}, "git", "--version").status == "passed"


def test_a_check_is_told_the_folder_of_the_merge(
    world: World, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: a Makefile that uses $(PWD) tested the caller's folder, not the merge."""
    monkeypatch.setenv("PWD", str(world.checkout))
    told = "import os\nassert os.path.samefile(os.environ['PWD'], '.'), os.environ['PWD']\n"
    result = world.only({"tests/check.py": told})
    assert result.status == "passed", result.detail


def test_what_hypothesis_stores_stays_out_of_the_merge(
    world: World, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression for issue #662. Hypothesis finds its folder in the same way."""
    monkeypatch.delenv("HYPOTHESIS_STORAGE_DIRECTORY", raising=False)
    result = world.only({"tests/check.py": (
        "import os\nfrom pathlib import Path\n"
        "store = Path(os.getenv('HYPOTHESIS_STORAGE_DIRECTORY', '.hypothesis'), 'examples')\n"
        "store.mkdir(parents=True)\n(store / 'one').write_text('stored')\n")})
    assert result.status == "passed", result.detail


def test_a_check_that_changes_the_merge_fails_and_names_what_changed(world: World) -> None:
    damage = (
        "import os\nfrom pathlib import Path\n"
        "for path in (Path('.'), Path('pyproject.toml'), Path('src/calcdemo/__init__.py')):\n"
        "    os.chmod(path, 0o755)\n"
        "Path('pyproject.toml').unlink()\n"
        "Path('src/calcdemo/__init__.py').write_text('changed')\n"
        "for number in range({0}):\n    Path(f'new{{number}}').write_text('created')\n")
    check, integrity = world.checks({"tests/check.py": damage.format(1)})
    assert check.status == "passed", check.detail
    assert (integrity.name, integrity.status) == ("snapshot-integrity", "failed")
    assert integrity.detail == ("the gate run mutated the tree it tested: "
                                "'new0', 'pyproject.toml', 'src/calcdemo/__init__.py'")
    _, integrity = world.checks({"tests/check.py": damage.format(9)})
    assert integrity.detail.endswith(": 'new0', 'new1', 'new2', 'new3', 'new4', ...")


HAD = "merge new failed, base new failed, base own passed"
NOT_NAMED = f"{HAD}, base named failed"
NOT_MISSING = f"{NOT_NAMED}, base loaded+named failed, base loaded+named+old"


@pytest.mark.parametrize(("runs", "says", "note"), [
    ("merge new passed", "merge new", ""),
    ("merge new timeout", "merge new", ""),
    ("merge new failed, base new passed", "merge new", "Without this change, base passes in such"),
    ("merge new install, base new passed", "merge new", "Without this change, base passes in such"),
    ("merge new failed, base new failed, base own failed", "merge new", "also not with your own"),
    # The fewest of the developer's packages that the commit before needs are all that the merge
    # gets of them.
    (f"{HAD}, base named passed, merge named passed", "merge named",
     "base needs named==1 too, and has it only from your own environment. Declare"),
    (f"{HAD}, base named passed, merge named failed", "merge named",
     "base passes in such an environment with named==1, which it does not declare"),
    (f"{HAD}, base named passed, merge named install", "merge named", "with named==1, which"),
    # To declare what does not fit what is declared is no advice.
    (f"{HAD}, base named passed, merge named unfit passed", "merge named",
     "base passes in such an environment with named==1, which it does not declare"),
    (f"{HAD}, base named unfit passed, merge named unfit passed", "merge named",
     "base passes in such an environment with named==1, which it does not declare"),
    (f"{NOT_NAMED}, base loaded+named passed, base loaded passed, merge loaded passed",
     "merge loaded", "base needs loaded==1 too"),
    (f"{NOT_NAMED}, base loaded+named passed, base loaded failed, merge loaded+named failed",
     "merge loaded+named", "passes in such an environment with loaded==1, named==1, which"),
    (f"{NOT_MISSING} passed, base old passed, merge old passed", "merge old",
     "base needs old==1 too"),
    (f"{NOT_MISSING} passed, base old failed, base named+old install, base loaded+old passed, "
     "merge loaded+old failed", "merge loaded+old", "and has only from your own environment."),
    (f"{NOT_MISSING} install", "merge new",
     "does not pass in such an environment either: why: base new. It passes with"),
    # Without an answer nothing tells what the merge may have.
    ("merge new failed, base new timeout", "merge new", "gets no answer in such an environment"),
    ("merge new failed, base new infrastructure_error", "merge new", "gets no answer in such an"),
    ("merge new install, base new install", "merge new", "either: why: base new. To use your own"),
    # It has no file that declares a package, so it always has the developer's.
    ("merge new failed, base new alone passed", "merge new",
     "Without this change, base passes, and it uses no package"),
    ("merge new failed, base new none passed, base named failed, "
     "base loaded+named+old install", "merge new", "in such an environment either. It passes with"),
    ("merge new failed, base new none failed", "merge new", "does not pass either"),
    ("merge new failed, base new none passed, base named passed, merge named passed",
     "merge named", "needs named==1"),
    ("merge new failed, base new none passed, base named failed, base loaded+named+old passed, "
     "base loaded+named failed, base old failed, base named+old passed, merge named+old passed",
     "merge named+old",
     "base needs named==1, old==1 too"),
    ("merge new more passed, merge yaml passed", "merge new", "passes with --extra yaml too."),
    ("merge new more passed, merge yaml failed", "merge yaml", "not pass with --extra yaml"),
    ("merge new more passed, merge yaml timeout", "merge yaml", "not pass with --extra yaml"),
    ("merge new more passed, merge yaml install, base yaml passed", "merge yaml", "not pass with"),
    ("merge new more passed, merge yaml install, base yaml timeout", "merge yaml", "not pass wi"),
    ("merge new more passed, merge yaml install, base yaml install", "merge new", "not for base"),
    ("merge new more passed, merge yaml infrastructure_error", "merge yaml", "not pass with"),
    ("merge new more failed, base new passed", "merge new", "base passes in such an environment"),
    (f"{HAD}, base named passed, merge named more passed, base named+yaml passed, "
     "merge named+yaml failed", "merge named+yaml",
     "base needs named==1 too|It does not pass with --extra yaml"),
])
def test_a_comparison_tells_what_the_merge_may_have(
    monkeypatch: pytest.MonkeyPatch, runs: str, says: str, note: str,
) -> None:
    monkeypatch.setattr(GateRunner, "_compute_check_set_hash", lambda _: "")
    gates = GateRunner(journal=cast(Any, None), authority=cast(Any, None),
                       target_ref="refs/heads/main", checks=(), checkout=True)
    left = [run.split() for run in runs.split(", ")]
    named, fits = {"named": "named==1"}, dict[str, bool]()

    def once(commit: str, _subject: object, _tags: str, older: object, which: Which) -> _Said:
        assert older == ("base", "mine")  # Each looks for the same extras.
        kinds = [*(name for name, *_ in which.yours), *["yaml"] * bool(which.more)
                 ] if which else ["own"]
        assert which is None or {need[0]: need[1] for need in which.yours}.get("old", had) == had
        who, asked, *more, status = left.pop(0)
        if which and which.yours:  # The merge is told if these fit the base.
            assert which.fits == (who == "merge" and fits[asked])
            fits.setdefault(asked, "unfit" not in more)
        assert (commit, "+".join(kinds) or "new") == (who, asked)
        made = asked != "own" and more not in (["none"], ["alone"])
        return _Said((CheckResult.model_validate({
            "name": "install" if status == "install" else "check", "elapsed_s": 0,
            "status": "failed" if status == "install" else status, "detail": f"why: {who} {asked}",
        }),), made, (("--extra", "yaml"),) * (more == ["more"]),
            {"old": "old==2"} if made and status in ("passed", "failed", "timeout") else None,
            ({}, {}) if made or more == ["alone"] else (
                named, {"old": "old==1", **named, "loaded": "loaded==1"}),
            fits="unfit" not in more)

    had = "" if "base new none" in runs else "old==2"  # What a new environment of main has.
    monkeypatch.setattr(gates, "_once", once)
    subject = cast(Any, SimpleNamespace(expected_base="base", candidate="mine"))
    first, *notes = gates._check(cast(Any, "merge"), subject, "")
    assert first.detail == f"why: {says}" and not left
    words = [*filter(None, note.split("|"))]
    assert len(notes) == len(words), notes
    assert all(word in each.detail for word, each in zip(words, notes, strict=True)), notes

    # To compare it with other commits, --why keeps the environment. A landing asks anew.
    left.append([*says.split(), "failed"])
    only, = gates._check(cast(Any, "merge"), subject, "", again=True)
    assert only.detail == f"why: {says}"
    left += [["merge", "new", "passed"]]
    assert [each.ok for each in gates._check(cast(Any, "merge"), subject, "")] == [True]


@pytest.mark.parametrize("needs", [{0}, {11}, {4, 5}, {0, 6, 11}, {*range(12)}])
def test_a_merge_gets_no_package_that_the_commit_before_does_not_need(
    monkeypatch: pytest.MonkeyPatch, needs: set[int],
) -> None:
    """Regression for issue #662. pytest loads each plugin that is installed. A merge landed that
    had forgotten one, because the commit before it had forgotten another one."""
    monkeypatch.setattr(GateRunner, "_compute_check_set_hash", lambda _: "")
    gates = GateRunner(journal=cast(Any, None), authority=cast(Any, None),
                       target_ref="refs/heads/main", checks=(), checkout=True)
    ran: list[set[int]] = []
    plugins = {f"p{at:02}": f"p{at:02}==1" for at in range(12)}

    def once(commit: str, _subject: object, _tags: str, _older: object, which: Which) -> _Said:
        has = {int(name[1:]) for name, *_ in which.yours} if which else needs
        ran.append(has)
        # The merge needs all, so it passes only if it gets too many.
        ok = has >= (needs if commit == "base" else {*range(12)})
        return _Said((CheckResult(name="check", status="passed" if ok else "failed", elapsed_s=0,
                                  detail="why: it"),), which is not None, (), {}, ({}, plugins))

    monkeypatch.setattr(gates, "_once", once)
    subject = cast(Any, SimpleNamespace(expected_base="base", candidate="mine"))
    first, _ = gates._check(cast(Any, "merge"), subject, "")
    assert ran[-1] == needs and first.ok == (len(needs) == 12)
    assert len(ran) <= 5 + 5 * len(needs)

    # When that takes too long, nothing is lent.
    ran.clear()
    monkeypatch.setattr(runner, "SEARCH_S", 0)
    first, note = gates._check(cast(Any, "merge"), subject, "")
    assert ran == [set(), set(), needs] and not first.ok
    assert "it is not clear which of them it needs" in note.detail


@pytest.mark.parametrize("own_passes", [False, True])
@pytest.mark.parametrize(("has", "loaded", "named", "says"), [
    ("numpy==2.5, rich==15.1, six==2, tea==2, cup==1",
     "scipy==1, pytest-xdist==3, numpy==2.4, rich==14.3, six==1, tea==1, cup==1",
     "numpy, rich, scipy, cup",
     "no pytest-xdist, scipy. It has numpy 2.5 (yours: 2.4), rich 15.1 (yours: 14.3), "
     "and 2 more not the same as yours."),
    ("", "scipy==1", "scipy", "no scipy."),
    ("rich==15.1", "rich==14.3", "rich", "rich 15.1 (yours: 14.3)."),
    ("six==2", "six==1", "", "1 not the same as yours."),
    (", ".join(f"p{at}==2" for at in range(50)), ", ".join(f"p{at}==1" for at in range(50)),
     ", ".join(f"p{at}" for at in range(50)), ", ".join(
         f"{name} 2 (yours: 1)" for name in sorted(f"p{at}" for at in range(50))[:20])
     + ", and 30 more not the same as yours."),
    # An address can have a password in it.
    ("one==1, two @ https://a.test/two==1", "one @ file:///a/one, two==1, cup @ https://a.test/cup",
     "one, two, cup", "no cup. It has one (not the same as yours), two (not the same as yours)."),
    ("one==1", "one==C:/a", "one", "one (not the same as yours)."),  # So can a broken version.
    (None, "scipy==1", "scipy", ""),  # It could not be made.
    ("scipy==1", "", "", ""),
    ("scipy==1, six==1", "scipy==1", "scipy", ""),
])
def test_a_refusal_says_what_the_new_environment_lacks(
    has: str | None, loaded: str, named: str, says: str, own_passes: bool,
) -> None:
    """Regression for issue #693. Nobody could learn from two notes which package was missing."""
    def needs(lines: str) -> dict[str, str]:
        return {line.split(" @ ")[0].split("==")[0]: line for line in lines.split(", ") if line}

    def said(ok: bool, *more: Any) -> _Said:
        return _Said((CheckResult(name="check", status="passed" if ok else "failed", elapsed_s=0,
                                  detail="why: it"),), True, (), *more)

    mine = needs(loaded)
    used = {name: need for name, need in mine.items() if name in named.split(", ")}, mine
    says = says and f" Of your packages that it loaded, the new environment of the merge has {says}"
    _, about = GateRunner._with_yours(
        cast(Any, None), said(False, None if has is None else needs(has)), cast(Any, None),
        lambda which: said(False, {}) if which else said(own_passes, {}, used), "abc", True)
    note = (f"which of them it needs.{says} Declare what it needs. Or, to use your own packages, "
            f"{runner._OWN}.") if own_passes else f"also not with your own packages: why: it.{says}"
    assert about.endswith(note), about
    assert runner.NEW not in about and runner.YOURS not in about  # --repair looks for these.


def test_a_package_from_a_folder_of_a_repository_is_installed_from_there() -> None:
    origin = {"url": "https://a.test/b.git", "subdirectory": "packages/one", **COMMIT}
    assert renewed._need("one", {"version": "1", "origin": origin}) == (
        "one @ git+https://a.test/b.git@c0ffee#subdirectory=packages/one")


WHEEL = "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"


def _packages(at: Path, *packages: tuple[str, int, str]) -> None:
    """Empty packages in a folder that uv takes them from: name, version and what each needs."""
    at.mkdir(exist_ok=True)
    for name, version, needs in packages:
        with zipfile.ZipFile(at / f"{name}-{version}-py3-none-any.whl", "w") as wheel:
            info = f"{name}-{version}.dist-info"
            wheel.writestr(f"{info}/METADATA",
                           f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
                           + f"Requires-Dist: {needs}\n" * bool(needs))
            wheel.writestr(f"{info}/WHEEL", WHEEL)
            wheel.writestr(f"{info}/RECORD", "")


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv to make an environment")
def test_the_members_of_a_workspace_say_what_a_lent_package_has_to_fit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression for issue #693. Only a member declares pp>=4, and the extra that is installed."""
    merge, own = tmp_path / "merge", tmp_path / "own"
    _packages(tmp_path / "packages", ("pp", 4, ""), ("pp", 3, ""), ("qq", 1, ""), ("new", 1, ""),
              ("old", 1, "pp<4"))
    monkeypatch.setenv("UV_FIND_LINKS", str(tmp_path / "packages"))
    monkeypatch.setenv("UV_NO_INDEX", "1")
    (own / "part").mkdir(parents=True)
    (own / "pyproject.toml").write_text(
        '[project]\nname = "shop"\nversion = "1"\nrequires-python = ">=3.11"\n'
        '[tool.uv.workspace]\nmembers = ["part", "leaf"]\n')
    (own / "part/pyproject.toml").write_text(
        '[project]\nname = "part"\nversion = "1"\nrequires-python = ">=3.11"\n'
        'dependencies = ["pp>=4", "leaf"]\n[project.optional-dependencies]\nfast = ["qq"]\n'
        '[tool.uv.sources]\nleaf = { workspace = true }\n'
        '[build-system]\nrequires = []\nbuild-backend = "build"\nbackend-path = ["."]\n')
    (own / "leaf").mkdir()
    (own / "leaf/pyproject.toml").write_text(
        '[project]\nname = "leaf"\nversion = "1"\nrequires-python = ">=3.11"\n')
    (own / "part/build.py").write_text(
        "import zipfile\n\n\ndef build_editable(folder, *_):\n"
        "    with zipfile.ZipFile(f'{folder}/part-1-py3-none-any.whl', 'w') as wheel:\n"
        "        for name in ('METADATA', 'WHEEL', 'RECORD'):\n"
        "            wheel.write(name, f'part-1.dist-info/{name}')\n"
        "    return 'part-1-py3-none-any.whl'\n")
    (own / "part/METADATA").write_text(
        "Metadata-Version: 2.1\nName: part\nVersion: 1\nRequires-Dist: pp>=4\n"
        "Provides-Extra: fast\nRequires-Dist: qq; extra == 'fast'\n")
    (own / "part/WHEEL").write_text(WHEEL)
    (own / "part/RECORD").write_text("")
    venv.create(tmp_path / "venv", with_pip=False)
    python = tmp_path / "venv" / SCRIPTS / ("python.exe" if os.name == "nt" else "python")
    uv = shutil.which("uv") or ""
    subprocess.run([uv, "lock", "-q", "--python", str(python)], cwd=own, check=True)
    shutil.copytree(own, merge)
    subprocess.run(["git", "init", "-q", str(own)], check=True)
    subprocess.run([uv, "pip", "install", "-q", "--python", str(python), "-e",
                    f"{own / 'part'}[fast]"], check=True)
    for name, packages in (("new", ("leaf 1", "new 1", "part 1", "pp 4", "qq 1")),
                           ("old", ("leaf 1", "part 1", "pp 4", "qq 1"))):
        made = renewed.make(
            uv, ("python", "check.py"), python, merge, tmp_path / f"env-{name}",
            shares_history=lambda _: True, older=(),
            which=renewed.Which(yours=((name, "", f"{name}==1"),), fits=True))
        assert "--all-packages" in made.made_by and "--extra fast" in made.made_by
        assert (made.packages, made.fits) == (packages, name == "new"), made.made_by


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv to make an environment")
def test_a_lent_package_does_not_replace_what_the_merge_declares(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression for issue #693. A branch that raised pp to 4 landed after a run with pp 3, or
    with one that needs pp 3. But it is not to blame when pp 3 does not fit what main declares."""
    merge = tmp_path / "merge"
    _packages(tmp_path / "packages", ("pp", 3, ""), ("pp", 4, ""), ("qq", 1, ""),
              ("old", 1, "pp<4"))
    monkeypatch.setenv("UV_FIND_LINKS", str(tmp_path / "packages"))
    monkeypatch.setenv("UV_NO_INDEX", "1")
    merge.mkdir()
    (merge / "pyproject.toml").write_text(
        '[project]\nname = "shop"\nversion = "1"\nrequires-python = ">=3.11"\n'
        '[dependency-groups]\ndev = ["pp>=4"]\n')  # "uv sync" installs this group too.
    venv.create(tmp_path / "venv", with_pip=False)
    python = tmp_path / "venv" / SCRIPTS / ("python.exe" if os.name == "nt" else "python")
    uv = shutil.which("uv") or ""
    pp, qq, old = ("pp", "pp==4", "pp==3"), ("qq", "", "qq==1"), ("old", "", "old==1")
    for number, (locked, fits, yours, packages) in enumerate((
            (False, False, (pp, qq), ("pp 3", "qq 1")), (False, True, (pp, qq), ("pp 4", "qq 1")),
            (False, True, (old, qq), ("pp 4", "qq 1")), (False, True, (qq,), ("pp 4", "qq 1")),
            (True, False, (pp, qq), ("pp 3", "qq 1")), (True, True, (pp, qq), ("pp 4", "qq 1")),
            (True, True, (old, qq), ("pp 4", "qq 1")), (True, True, (qq,), ("pp 4", "qq 1")))):
        if locked:
            subprocess.run([uv, "lock", "-q", "--python", str(python)], cwd=merge, check=True)
        made = renewed.make(
            uv, ("python", "check.py"), python, merge, tmp_path / f"env{number}",
            shares_history=lambda _: False, older=(),
            which=renewed.Which(yours=yours, fits=fits, more=(("--group", "dev"),)))
        assert (made.packages, made.fits) == (packages, yours == (qq,)), made.made_by
        assert ("without" in made.made_by) == (fits and not made.fits), made.made_by


def test_the_import_rule_is_part_of_the_check_set(
    world: World, monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = world.runner(sys.executable, "-V").check_set_hash
    assert world.runner(sys.executable, "-V").check_set_hash == before
    monkeypatch.setattr(environment, "RULE", environment.RULE + 1)
    assert world.runner(sys.executable, "-V").check_set_hash != before


def test_only_a_check_that_uv_runs_has_a_check_set_of_its_own(
    world: World, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def digests() -> list[str]:
        return [world.runner(*argv, checkout=checkout).check_set_hash for argv, checkout in (
            (("uv", "run", "pytest"), True), (("uv", "run", "pytest"), False),
            ((sys.executable, "-V"), True))]

    now = digests()
    monkeypatch.setattr(environment, "by_uv", lambda argv: False)  # As before `uv run` counted.
    before = digests()
    assert now[0] != before[0] and now[1:] == before[1:]


def test_reason_includes_the_exception_from_the_pytest_summary() -> None:
    assert "RuntimeError: the shop is closed" in runner.reason(
        "E       RuntimeError: the shop is closed\n"
        "conftest.py:6: RuntimeError\n"
        "=========================== short test summary info ============================\n"
        "ERROR test_price.py::test_tea - RuntimeError: the shop is closed\n"
        "1 error in 0.02s\n"
    )
    assert "AssertionError: assert 300 == 3" in runner.reason(
        "FAILED test_price.py::test_tea - AssertionError: assert 300 == 3\n"
        "1 failed in 0.02s\n"
        "py: exit 1 (0.31 seconds) /tmp/shop> pytest pid=4242\n"
        "  py: FAIL code 1 (0.47=setup[0.16]+cmd[0.31] seconds)\n"
        "  evaluation failed :( (0.52 seconds)\n"
    )


def test_the_reason_is_not_what_tox_says_of_a_package_or_another_python() -> None:
    """As tox 4 prints it. It packages a project unless the project says no."""
    assert runner.reason(
        "py: install_package> python -I -m pip install --no-deps shop-1.0.tar.gz\n"
        "py: commands[0]> pytest -q\n"
        "FAILED test_price.py::test_tea - assert 300 == 3\n"
        "1 failed in 0.06s\n"
        "py: exit 1 (0.60 seconds) /tmp/shop> pytest -q pid=36433\n"
        "py: FAIL \u2716 in 3.53 seconds\n"
        "py35: skipped because could not find python interpreter with spec(s): py35\n"
        ".pkg: _exit> python /tmp/pyproject_api/_backend.py True hatchling.build\n"
        "  py: FAIL code 1 (3.53=setup[2.93]+cmd[0.60] seconds)\n"
        "  py35: SKIP (0.35 seconds)\n"
        "  evaluation failed :( (3.93 seconds)\n"
    ) == "FAILED test_price.py::test_tea - assert 300 == 3"


@pytest.mark.parametrize("why", [
    "ToolError: FAIL code 7", "deploy: exit 3 (the shop is closed)", "price: OK (but not tea)",
    "tea: skipped because nobody wants it", "Error: tea> coffee"])
def test_a_reason_that_only_looks_like_the_end_of_tox_stays(why: str) -> None:
    assert runner.reason(f"{why}\n1 failed\n") == why


@pytest.mark.parametrize("encoding", ["cp1252", "utf-8"])
def test_check_output_keeps_utf8_around_bad_bytes(monkeypatch, encoding):
    monkeypatch.setattr(runner.locale, "getencoding", lambda: encoding)
    before, after = "失敗", "café"
    raw = before.encode() + b" \x96\x81 " + after.encode() + b"\r\n"
    fallback = b"\x96\x81".decode(encoding, errors="replace")
    assert runner._text(raw) == f"{before} {fallback} {after}\n"
    assert runner._text(None) == ""


def test_local_characters_can_end_in_ascii(monkeypatch):
    monkeypatch.setattr(runner.locale, "getencoding", lambda: "cp932")
    raw = "失敗 ".encode() + "テスト ソ".encode("cp932") + " café".encode()
    assert runner._text(raw) == "失敗 テスト ソ café"
    sentence = "日本語のテストです"
    assert runner._text(sentence.encode("cp932")) == sentence
