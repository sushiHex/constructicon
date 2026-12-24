"""The scoreboard in traps/ is true: each file is a broken merge, with what the command does."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.test_land import REPO_ROOT, START

FOLDER = Path(__file__).with_name("traps")
TRAPS: dict[str, dict[str, Any]] = {
    file.stem: json.loads(file.read_text("utf-8")) for file in sorted(FOLDER.glob("*.json"))}
SYSTEM = {"linux": "linux", "win32": "windows"}.get(sys.platform, "")
# What this computer has on PATH, without the programs of an environment.
PROGRAMS = os.pathsep.join(
    place for place in os.environ["PATH"].split(os.pathsep)
    if place and not (Path(place).parent / "pyvenv.cfg").exists())
UV = shutil.which("uv", path=PROGRAMS)
Done = subprocess.CompletedProcess[str]


class Computer:
    """A new home folder without settings. Its folder "shop" has the repository."""

    def __init__(self, home: Path, trap: dict[str, Any], cache: str) -> None:
        self.home, self.folder, self.trap = home, home / "shop", trap
        self.folder.mkdir(parents=True)
        (home / "tmp").mkdir()
        programs = self.folder / ".venv" / ("Scripts" if os.name == "nt" else "bin")
        self.env = {
            **{name: os.environ[name] for name in ("SYSTEMROOT", "COMSPEC", "PATHEXT", "LANG")
               if name in os.environ},
            **dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"), str(home)),
            **dict.fromkeys(("TEMP", "TMP", "TMPDIR"), str(home / "tmp")),
            **{f"GIT_{who}_{what}": "t@test.invalid" for who in ("AUTHOR", "COMMITTER")
               for what in ("NAME", "EMAIL")},
            "PATH": os.pathsep.join((str(programs), str(home / ".local/bin"), PROGRAMS)),
            "VIRTUAL_ENV": str(programs.parent), "GIT_CONFIG_NOSYSTEM": "1",
            "UV_TOOL_DIR": str(home / ".local/tools"), "UV_TOOL_BIN_DIR": str(home / ".local/bin"),
            "UV_CACHE_DIR": cache, "UV_PYTHON_DOWNLOADS": "never",
            "UV_EXCLUDE_NEWER": "2026-12-01"}  # So a new release of a package changes nothing.

    def run(self, *argv: str) -> Done:
        return subprocess.run(
            [str(shutil.which(argv[0], path=self.env["PATH"])), *argv[1:]], cwd=self.folder,
            env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", timeout=240)

    def must(self, *argv: str) -> None:
        done = self.run(*argv)
        if done.returncode and argv[0] == "uv":  # A virus scanner can hold a new program.
            done = self.run(*argv)
        assert done.returncode == 0, f"{' '.join(argv)}\n{done.stdout}"

    def commit(self, files: dict[str, list[str] | None]) -> None:
        for name, lines in files.items():
            file = self.folder / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes("".join(f"{line}\n" for line in lines or ()).encode())
            if lines is None:
                file.unlink()
        self.must("git", "add", "-A")
        self.must("git", "commit", "-qm", "change")

    def clone(self, origin: Path, *branches: str) -> Done:
        """Run the command on each branch, one after another. Returns what the last one said."""
        self.must("git", "clone", "-q", str(origin), ".")
        self.must("uv", "venv", "-q", "--python", sys.executable)
        self.must("uv", "pip", "install", "-q", "pytest")
        for branch in branches:
            self.must("git", "switch", "-qf", branch)
            for argv in self.trap.get("setup", []):
                self.must(*(word.replace("{home}", str(self.home)) for word in argv))
            done = self.run(*self.trap["command"])
        return done


def measure(trap: dict[str, Any], root: Path, cache: str) -> list[Done]:
    """Each side and their merge in a clean clone, the landing, and if it is that merge."""
    author = Computer(root / "author", trap, cache)
    author.must("git", "init", "-q", "-b", "main")
    author.commit(trap["files"])
    for side in ("first", "second"):
        author.must("git", "switch", "-qc", side, "main")
        author.commit(trap[side])
    author.must("git", "switch", "-qc", "merged", "first")
    author.must("git", "merge", "-q", "--no-edit", "second")
    author.must("git", "switch", "-q", "main")
    clean = [Computer(root / side, trap, cache).clone(author.folder, side)
             for side in ("first", "second", "merged")]
    # The developer has tried both sides, and the first one is on main.
    developer = Computer(root / "developer", trap, cache)
    developer.clone(author.folder, "first", "second")
    developer.must("git", "branch", "-f", "main", "first")
    start = f"import sys; sys.path.insert(0, {str(REPO_ROOT / 'src')!r}); {START}"
    landing = developer.run(sys.executable, "-IBc", start, "second", "--", *trap["command"])
    return [*clean, landing, developer.run(
        "git", "diff", "--quiet", "origin/merged", "refs/constructicon/main")]


@pytest.fixture(scope="module")
def measured(request: pytest.FixtureRequest,
             tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    """The traps of this test run, four at once."""
    assert UV, "this test needs uv"
    cache = subprocess.check_output([UV, "cache", "dir"], text=True).strip()
    pool = ThreadPoolExecutor(4)
    yield {name: pool.submit(measure, trap, tmp_path_factory.mktemp("trap"), cache)
           for name, trap in TRAPS.items()
           if any(item.name.endswith(f"[{name}]") for item in request.session.items)}
    pool.shutdown(cancel_futures=True)


@pytest.mark.skipif(not SYSTEM, reason="was measured on Linux and Windows only")
@pytest.mark.parametrize("name", TRAPS)
def test_the_command_does_what_the_scoreboard_says(name: str, measured: dict[str, Any]) -> None:
    trap, (first, second, merged, landing, same) = TRAPS[name], measured[name].result()
    for side, done in (("first", first), ("second", second)):
        assert done.returncode == 0, f"{name}: the {side} side fails alone\n{done.stdout}"
    assert merged.returncode and trap["fails"] in merged.stdout, (
        f"{name}: the merge does not fail with {trap['fails']!r}\n{merged.stdout}")
    # Git compares what landed with the broken merge. 128 means that nothing landed.
    does = {(0, 0): "lands", (1, 128): "refused"}.get(
        (landing.returncode, same.returncode), "nothing decided")
    if does == "refused" and trap["fails"] not in landing.stdout:
        does = "refused for another reason"
    assert does == trap["says"][SYSTEM], (
        f"{name} on {SYSTEM}: the file says {trap['says'][SYSTEM]!r}, but now it is {does!r}. If a "
        f"hole is closed, change traps/{name}.json, the table beside it and the numbers in the "
        f"README.md of the project. If not, the command got worse.\n{landing.stdout}")


def test_the_table_and_the_readme_say_what_the_files_say() -> None:
    shown = {"refused": "refused", "lands": "**lands**"}
    table = [f"| [{name}]({name}.json) | {trap['note'].split('. ')[-1]} | "
             f"{shown[trap['says']['linux']]} | {shown[trap['says']['windows']]} |"
             for name, trap in TRAPS.items()]
    linux, windows = (sum(trap["says"][at] == "lands" for trap in TRAPS.values())
                      for at in ("linux", "windows"))
    numbers = (f"it lands {linux} of {len(TRAPS)} on Linux and "
               f"{windows} of {len(TRAPS)} on Windows")
    print(*table, numbers, sep="\n")  # What the two pages must say, ready to copy.
    page = (FOLDER / "README.md").read_text("utf-8").splitlines()
    assert [row for row in page if row.startswith("| [")] == table, "the table in traps/README.md"
    page = (REPO_ROOT / "README.md").read_text("utf-8").split()
    assert numbers in " ".join(page), "the numbers in the README.md of the project"
