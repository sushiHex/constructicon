"""What a program started stops with it, and nothing else does. The programs are small scripts."""

from __future__ import annotations

import ctypes
import os
import shlex
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from constructicon.substrate.gates import offspring

QUIET = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

BEAT = """import os, sys, time
if os.name == "nt":
    import ctypes
    assert not ctypes.windll.kernel32.GetConsoleWindow()
for _ in range(2400):
    if os.path.exists(sys.argv[1] + '.enough'): break
    open(sys.argv[1], 'a').write('.')
    time.sleep(.05)
"""
# Starts the rest of its arguments apart from itself, and ends. The other one stays.
APART = """import os, subprocess, sys
flags = ({'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
         if os.name == 'nt' else {'start_new_session': True})
subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                 stderr=subprocess.DEVNULL, **flags)
"""
STAYS = f"{APART}import time\ntime.sleep(120)\n"
WAIT = "import os, sys, time\nwhile not os.path.exists(sys.argv[1]): time.sleep(.02)\n"
alone = pytest.mark.skipif(sys.platform == "darwin", reason="macOS does not find it")


class Place:
    def __init__(self, root: Path) -> None:
        root.mkdir()
        self.beats = root / "beats"
        made = {"beat": BEAT, "apart": APART, "stays": STAYS, "wait": WAIT}
        for name, text in made.items():
            (root / f"{name}.py").write_text(text)
        self.beat, self.apart, self.stays, self.wait = (
            [sys.executable, str(root / f"{name}.py")] for name in made)
        self.beat.append(str(self.beats))
        self.wait.append(str(self.beats))

    def started(self) -> None:
        subprocess.run(self.wait, check=True, timeout=60, creationflags=QUIET)

    def silent(self) -> bool:
        """If nobody beats any more."""
        size = self.beats.stat().st_size
        time.sleep(0.4)
        return self.beats.stat().st_size == size


@pytest.fixture
def places(tmp_path: Path) -> Iterator[list[Place]]:
    made = [Place(tmp_path / name) for name in ("one", "two", "three")]
    yield made
    for place in made:  # Also when a test fails, nobody beats for ever.
        Path(f"{place.beats}.enough").touch()


@pytest.fixture
def place(places: list[Place]) -> Place:
    return places[0]


def shell(*steps: list[str]) -> str:
    return " && ".join(map(subprocess.list2cmdline if os.name == "nt" else shlex.join, steps))


@pytest.mark.parametrize("deep", [
    pytest.param((), id="the program itself"),
    pytest.param(("apart",), id="a helper", marks=alone),
    pytest.param(("apart",) * 3, id="one whose parents ended", marks=alone),
    pytest.param(("apart", "stays", "stays"), id="one whose parents stay", marks=alone)])
def test_everything_that_a_program_started_stops_with_it(
    place: Place, deep: tuple[str, ...],
) -> None:
    argv = [word for name in deep for word in getattr(place, name)] + place.beat
    process, stop = offspring.begin(shell(argv, place.wait))  # A helper is at work by its end.
    try:
        place.started()
        if deep:
            assert process.wait(60) == 0
        else:
            assert process.poll() is None
    finally:
        stop()
    assert place.silent() and process.poll() is not None


def test_what_others_start_goes_on(places: list[Place]) -> None:
    before, mine, after = places
    first = subprocess.Popen(before.beat, creationflags=QUIET)
    try:
        process, stop = offspring.begin(shell(mine.beat))
        try:
            subprocess.run(after.apart + after.beat, check=True, creationflags=QUIET, timeout=60)
            for each in places:
                each.started()
        finally:
            stop()
        assert mine.silent() and process.poll() is not None
        assert not before.silent() and not after.silent() and first.poll() is None
    finally:
        Path(f"{before.beats}.enough").touch()
        assert first.wait(60) == 0


@pytest.mark.parametrize("deep", [0, pytest.param(1, marks=alone)], ids=["itself", "a helper"])
def test_a_killed_command_takes_all_of_it_along(place: Place, deep: int) -> None:
    command = subprocess.Popen([sys.executable, "-c", (
        "import sys\nfrom constructicon.substrate.gates import offspring\n"
        "process, stop = offspring.begin(sys.argv[1])\nprocess.wait()"),
        shell(place.apart * deep + place.beat, [sys.executable, "-c", "input()"])],
        stdin=subprocess.PIPE, creationflags=QUIET)
    try:
        place.started()
        assert not place.silent()
    finally:
        command.kill()
        command.wait(timeout=60)
    deadline = time.monotonic() + 20
    while not place.silent():
        assert time.monotonic() < deadline


@pytest.mark.parametrize(("ends", "says"), [("exit 7", 7), pytest.param(
    "kill -9 $$", 137, marks=pytest.mark.skipif(os.name == "nt", reason="it has no signals"))])
def test_the_exit_code_is_that_of_the_program(ends: str, says: int) -> None:
    process, stop = offspring.begin(ends)
    assert process.wait(60) == says
    stop()
    assert process.returncode == says


def test_the_program_has_what_the_caller_gives_it(tmp_path: Path) -> None:
    """Also an open lock, and not the pipe."""
    with (tmp_path / "given").open("w+") as given, (tmp_path / "said").open("w+") as said, (
            tmp_path / "lock").open("w") as lock:
        given.write("a word")
        given.seek(0)
        more: dict[str, Any] = {} if os.name == "nt" else {"pass_fds": (lock.fileno(),)}
        look = "import os, sys; print(sys.stdin.read(), os.getcwd(), os.environ['ODD'])"
        if sys.platform == "linux":
            look += "; print(sorted(os.readlink(f'/proc/self/fd/{n}') for n in range(3, 40) if " \
                    "os.path.lexists(f'/proc/self/fd/{n}')))"
        process, stop = offspring.begin(
            shell([sys.executable, "-c", look]), cwd=tmp_path, stdin=given, stdout=said,
            env=dict(os.environ, ODD="1 = 1"), **more)
        assert process.wait(60) == 0
        stop()
        said.seek(0)
        lines = said.read().splitlines()
    assert lines[0] == f"a word {tmp_path} 1 = 1"
    assert sys.platform != "linux" or lines[1] == str([str(tmp_path / "lock")])


@pytest.mark.skipif(sys.platform != "linux", reason="only there it asks for each process")
def test_a_process_that_we_may_not_stop_does_not_hold_us(place: Place) -> None:
    """As one that sudo started."""
    ends, held = os.pipe()
    subprocess.run([sys.executable, "-c", (
        "import os, sys\nfrom constructicon.substrate.gates import offspring\n"
        "def refuse(pid, number):\n    raise PermissionError\n"
        "os.kill = refuse\nsys.exit(offspring._keep(int(sys.argv[1]), sys.argv[2]))"),
        str(ends), shell(place.apart + place.beat, place.wait)],
        check=True, pass_fds=(ends,), timeout=60)
    os.close(ends)
    os.close(held)
    assert not place.silent()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux alone has it")
def test_without_a_keeper_nothing_starts(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ctypes, "CDLL", lambda _: SimpleNamespace(prctl=lambda *_: -1))
    with pytest.raises(OSError, match="does not let"):
        offspring._keep(0, shell(place.beat))
    time.sleep(0.4)
    assert not place.beats.exists()


@pytest.mark.skipif(os.name != "nt", reason="these are of Windows")
@pytest.mark.parametrize("fails", ["CreateJobObjectW", "SetInformationJobObject",
                                   "AssignProcessToJobObject", "NtResumeProcess"])
def test_a_job_that_windows_refuses_starts_nothing(
    place: Place, monkeypatch: pytest.MonkeyPatch, fails: str,
) -> None:
    real, begun, closed = getattr(ctypes, "WinDLL"), [], []  # noqa: B009

    class Library:
        def __init__(self, name: str, **how: Any) -> None:
            self.real = real(name, **how)

        def __getattr__(self, name: str) -> Any:
            if name == fails:
                return Refusal(name)
            if name == "CloseHandle":
                return lambda job: closed.append(self.real.CloseHandle(job))
            return getattr(self.real, name)

    class Refusal:
        restype = None

        def __init__(self, name: str) -> None:
            self.name = name

        def __call__(self, *_: Any) -> int:
            return -1 if self.name == "NtResumeProcess" else 0

    class Noted(subprocess.Popen):  # type: ignore[type-arg]
        def __init__(self, *argv: Any, **how: Any) -> None:
            super().__init__(*argv, **how)
            begun.append(self)

    monkeypatch.setattr(ctypes, "WinDLL", Library)
    monkeypatch.setattr(offspring.subprocess, "Popen", Noted)
    with pytest.raises(OSError):
        offspring.begin(shell(place.beat))
    time.sleep(0.4)
    assert not place.beats.exists()
    assert all(process.returncode is not None for process in begun)
    assert len(begun) == (fails in ("AssignProcessToJobObject", "NtResumeProcess"))
    assert closed == [1] * (fails != "CreateJobObjectW")
