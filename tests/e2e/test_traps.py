"""The scoreboard in traps/ is true: each file is a broken merge and its good twin, with what the
command does with both."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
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
ROOM = threading.Semaphore(min(16, os.cpu_count() or 4))  # So many programs at once.
MERGES = {"broken": "second", "good": "repaired"}  # Each has the first side and this one.
Done = subprocess.CompletedProcess[str]
Landed = dict[str, tuple[Done, Done]]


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
            # So a new release of a package changes nothing. A date alone is in local time, and
            # a uv.lock that uv writes with this setting has the moment.
            "UV_EXCLUDE_NEWER": "2026-12-01T00:00:00Z"}

    def run(self, *argv: str) -> Done:
        with ROOM:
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

    def check(self, branch: str, command: str = "command") -> Done:
        """Run the command on the branch. The first time, this makes the clone for it."""
        if not (self.folder / ".git").exists():
            self.must("git", "clone", "-q", str(self.home.with_name("author") / "shop"), ".")
            self.must("uv", "venv", "-q", "--python", sys.executable)
            self.must("uv", "pip", "install", "-q", "pytest")
        self.must("git", "switch", "-qf", branch)
        for argv in self.trap.get("setup", []):
            self.must(*(word.replace("{home}", str(self.home)) for word in argv))
        return self.run(*self.trap[command])


def land(trap: dict[str, Any], root: Path, cache: str) -> Landed:
    """Both landings in one folder, and if Git finds that what landed is the merge."""
    developer = Computer(root / "developer", trap, cache)
    command = (sys.executable, "-IBc",
               f"import sys; sys.path.insert(0, {str(REPO_ROOT / 'src')!r}); {START}")
    developer.check("first")
    landed: Landed = {}
    for merge, side in MERGES.items():
        # The developer has tried both sides. Each merge lands on its own branch, which has the
        # first side, so no landing waits there. A new folder gives the same answers, but slower.
        developer.check(side)
        developer.must("git", "branch", f"for-{merge}", "first")
        landed[merge] = (
            developer.run(*command, side, "--onto", f"for-{merge}", "--", *trap["command"]),
            developer.run("git", "diff", "--quiet", f"origin/{merge}",
                          f"refs/constructicon/for-{merge}"))
    return landed


def measure(trap: dict[str, Any], root: Path, cache: str) -> tuple[dict[str, Done], Landed]:
    """What the sides and the merges do in clean clones, and what the command does with both."""
    author = Computer(root / "author", trap, cache)
    author.must("git", "init", "-q", "-b", "main")
    author.commit(trap["files"])
    for side, files in (("first", trap["first"]), ("second", trap["second"]),
                        ("repaired", {**trap["second"], **trap["repair"]})):
        author.must("git", "switch", "-qc", side, "main")
        author.commit(files)
    for merge, side in MERGES.items():
        author.must("git", "switch", "-qc", merge, "first")
        author.must("git", "merge", "-q", "--no-edit", side)
    author.must("git", "switch", "-q", "main")
    with ThreadPoolExecutor() as pool:
        landed = pool.submit(land, trap, root, cache)
        clean = {side: pool.submit(Computer(root / side, trap, cache).check, side)
                 for side in ("first", "second", *MERGES)}
        if "shows" in trap:
            clean["shown"] = pool.submit(
                Computer(root / "shown", trap, cache).check, "broken", "shows")
        return {side: done.result() for side, done in clean.items()}, landed.result()


@pytest.fixture(scope="module")
def measured(request: pytest.FixtureRequest,
             tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    """The traps of this test run, eight at once."""
    assert UV, "this test needs uv"
    cache = subprocess.check_output([UV, "cache", "dir"], text=True).strip()
    pool = ThreadPoolExecutor(8)
    yield {name: pool.submit(measure, trap, tmp_path_factory.mktemp("trap"), cache)
           for name, trap in TRAPS.items()
           if any(item.name.endswith(f"[{name}]") for item in request.session.items)}
    pool.shutdown(cancel_futures=True)


@pytest.mark.skipif(not SYSTEM, reason="was measured on Linux and Windows only")
@pytest.mark.parametrize("name", TRAPS)
def test_the_command_does_what_the_scoreboard_says(name: str, measured: dict[str, Any]) -> None:
    trap, (clean, landed) = TRAPS[name], measured[name].result()
    for side, what in (("first", "the first side"), ("second", "the second side"),
                       ("good", "the good twin, with its repair,")):
        assert clean[side].returncode == 0, f"{name}: {what} fails\n{clean[side].stdout}"
    broken = clean["broken"]
    if "shows" in trap:  # One side turned off a test, so only another command shows the break.
        assert broken.returncode == 0, f"{name}: the merge fails without 'shows'\n{broken.stdout}"
        broken = clean["shown"]
    assert broken.returncode and trap["fails"] in broken.stdout, (
        f"{name}: the merge does not fail with {trap['fails']!r}\n{broken.stdout}")
    assert trap["fails"] not in landed["good"][0].stdout, (
        f"{name}: the good merge prints {trap['fails']!r} too. Choose words that only the "
        f"broken one prints\n{landed['good'][0].stdout}")
    wrong = []
    for merge, (landing, same) in landed.items():
        # Git compares what landed with this merge. 128 means that nothing landed.
        does = {(0, 0): "lands", (1, 128): "refused"}.get(
            (landing.returncode, same.returncode), "nothing decided")
        if (merge, does) == ("broken", "refused") and trap["fails"] not in landing.stdout:
            does = "refused for another reason"
        if does != trap[merge][SYSTEM]:
            wrong.append(f"{name}, the {merge} merge on {SYSTEM}: the file says "
                         f"{trap[merge][SYSTEM]!r}, but now it is {does!r}.\n{landing.stdout}")
    assert not wrong, "\n".join((
        *wrong, f"If the command got better, change traps/{name}.json, the table beside it and "
        "the numbers in the README.md of the project. If not, it got worse."))


def test_the_table_and_the_readme_say_what_the_files_say() -> None:
    places = [(merge, at) for merge in MERGES for at in ("linux", "windows")]
    bad = {"broken": "lands", "good": "refused"}  # The wrong answers.
    table = [" | ".join((
        f"| [{name}]({name}.json)", trap["note"].split(". ")[-1],
        *(f"**{trap[merge][at]}**" if trap[merge][at] == bad[merge] else trap[merge][at]
          for merge, at in places))) + " |" for name, trap in TRAPS.items()]
    lands, lands_too, refuses, refuses_too = (
        sum(trap[merge][at] == bad[merge] for trap in TRAPS.values()) for merge, at in places)
    numbers = (f"it lands {lands} of {len(TRAPS)} broken merges on Linux and {lands_too} of "
               f"{len(TRAPS)} on Windows, and refuses {refuses} of the {len(TRAPS)} good ones on "
               f"Linux and {refuses_too} on Windows")
    print(*table, numbers, sep="\n")  # What the two pages must say, ready to copy.
    page = (FOLDER / "README.md").read_text("utf-8").splitlines()
    assert [row for row in page if row.startswith("| [")] == table, "the table in traps/README.md"
    page = (REPO_ROOT / "README.md").read_text("utf-8").split()
    assert numbers in " ".join(page), "the numbers in the README.md of the project"
