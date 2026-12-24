"""Real trusted-Git pumping, cancellation handoff, and native parser limits."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from constructicon.core.errors import ContractViolation
from constructicon.core.workspace import acquisition_id_for
from constructicon.substrate.executors.linux import ProcessLimits
from constructicon.substrate.git import process as process_module
from constructicon.substrate.git.acquisition import AcquisitionPaths, acquisition_guard
from constructicon.substrate.git.process import GitProcess
from tests.substrate.test_contained_workspace import LINUX


@pytest.mark.parametrize("mask", (None, 0o077), ids=("default", "private"))
async def test_private_creation_mask_reaches_only_the_posix_child(
    tmp_path, monkeypatch, mask,
):
    observed = []
    spawn = asyncio.create_subprocess_exec

    async def child(*args, **kwargs):
        observed.append(kwargs["umask"])
        # Substitute only the POSIX-only spawn option on Windows; actual Git
        # pumping, result and teardown still execute on every platform.
        if os.name != "posix":
            kwargs.pop("umask")
        return await spawn(*args, **kwargs)

    monkeypatch.setattr(process_module, "os", SimpleNamespace(
        name="posix", environ=os.environ, defpath=os.defpath, devnull=os.devnull))
    monkeypatch.setattr(process_module, "git_interpreter", lambda: None)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", child)
    output = await GitProcess(shutil.which("git"), ProcessLimits()).run(
        "--version", cwd=tmp_path, creation_mask=mask,
    )
    assert output.startswith(b"git version ")
    assert observed == [-1 if mask is None else 0o077]
    assert "os.umask(" not in Path(process_module.__file__).read_text(encoding="utf-8")


async def test_fixed_shell_alias_reports_the_actual_private_child_mask(tmp_path):
    # Quote the fixed interpreter path: Git for Windows expands it to a path
    # containing spaces. "!umask" alone tries to execute the shell builtin.
    output = await GitProcess(shutil.which("git"), ProcessLimits()).run(
        "-c", 'alias.creation-mask=!"/bin/sh" -c umask', "creation-mask",
        cwd=tmp_path, creation_mask=0o077,
    )
    raw = output.strip()
    assert raw and all(byte in b"01234567" for byte in raw), output
    if os.name == "posix":
        assert int(raw, 8) == 0o077


async def test_cancel_during_real_spawn_joins_before_repeated_cancellation_returns(
    tmp_path,
    monkeypatch,
):
    started, release = asyncio.Event(), asyncio.Event()
    native_spawn = asyncio.create_subprocess_exec
    handles = []

    async def held_return(*args, **kwargs):
        process = await native_spawn(*args, **kwargs)
        handles.append(process)
        started.set()
        await release.wait()
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", held_return)
    task = asyncio.create_task(
        GitProcess(shutil.which("git"), ProcessLimits()).run(
            "hash-object",
            "--stdin",
            cwd=tmp_path,
        )
    )
    await started.wait()
    task.cancel()
    await asyncio.sleep(0)
    task.cancel()
    await asyncio.sleep(0)
    premature = task.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    quiescent = all(
        h.returncode is not None and h.stdout.at_eof() and h.stderr.at_eof() for h in handles
    )
    # Also clean up a deliberately broken pump in mutation runs; that cleanup
    # cannot turn the captured observation into a quiescence proof.
    for handle in handles:
        if handle.returncode is None:
            handle.kill()
        await handle.communicate()
    assert not premature, "cancelled caller left the actual spawned process unowned"
    assert len(handles) == 1 and quiescent


async def test_trusted_git_pump_rejects_input_and_output_bounds(tmp_path):
    git = GitProcess(shutil.which("git"), replace(ProcessLimits(), artifact_bytes=8))
    with pytest.raises(ContractViolation, match="input exceeds"):
        await git.run("hash-object", "--stdin", cwd=tmp_path, stdin=b"too much data")
    with pytest.raises(ContractViolation, match="output exceeds"):
        await git.run("--version", cwd=tmp_path)


class _PendingChild:
    """No shell, no real child: a spawned process that never exits until killed."""

    def __init__(self):
        self.stdin = SimpleNamespace(close=lambda: None)
        self.stdout = SimpleNamespace(read=self._empty)
        self.stderr = SimpleNamespace(read=self._empty)
        self.returncode = None
        self._exited = asyncio.Event()

    @staticmethod
    async def _empty(size):
        return b""

    def kill(self):
        self.returncode = -9
        self._exited.set()

    async def wait(self):
        await self._exited.wait()
        return self.returncode


def _pending_git(monkeypatch):
    spawned = asyncio.Event()

    async def spawn(*args, **kwargs):
        spawned.set()
        return _PendingChild()

    monkeypatch.setattr(process_module, "git_interpreter", lambda: None)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    return spawned


async def test_trusted_git_deadline_expiry_names_the_git_deadline(tmp_path, monkeypatch):
    _pending_git(monkeypatch)
    monkeypatch.setattr(process_module, "_DEADLINE_S", 0.05)
    with pytest.raises(TimeoutError) as raised:
        await GitProcess("git", ProcessLimits()).run("--version", cwd=tmp_path)
    assert str(raised.value) == "trusted Git deadline expired"


async def test_external_cancellation_of_trusted_git_is_not_a_deadline(tmp_path, monkeypatch):
    spawned = _pending_git(monkeypatch)
    task = asyncio.create_task(GitProcess("git", ProcessLimits()).run("--version", cwd=tmp_path))
    await spawned.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@LINUX
async def test_trusted_git_never_bootstraps_through_a_replaceable_app_interpreter(
    tmp_path, monkeypatch
):
    marker = tmp_path / "unchecked-interpreter"
    shim = tmp_path / "application-python"
    shim.write_text(
        "#!/usr/bin/python3\nimport os,sys\nfrom pathlib import Path\n"
        f"Path({str(marker)!r}).write_text('unbound bootstrap ran')\n"
        "os.execv('/usr/bin/python3', ['/usr/bin/python3', *sys.argv[1:]])\n"
    )
    shim.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(shim))
    output = await GitProcess(shutil.which("git"), ProcessLimits()).run("--version", cwd=tmp_path)
    assert output.startswith(b"git version ")
    assert not marker.exists(), "trusted Git executed the mutable application interpreter"


@LINUX
async def test_git_parser_limits_are_present_in_the_actual_child_before_parsing(tmp_path):
    # Trusted test-only alias: observe limits inherited through Git's own child
    # launcher, not a mocked return or just the trampoline's source text.
    script = (
        "import json,resource; "
        "print(json.dumps([resource.getrlimit(k) for k in "
        "(resource.RLIMIT_AS,resource.RLIMIT_FSIZE,resource.RLIMIT_CPU,resource.RLIMIT_CORE)]))"
    )
    alias = "!" + shlex.join((sys.executable, "-I", "-c", script))
    output = await GitProcess(shutil.which("git"), ProcessLimits()).run(
        "-c",
        "alias.probe=" + alias,
        "probe",
        cwd=tmp_path,
    )
    assert json.loads(output) == [
        [512 * 1024 * 1024] * 2,
        [128 * 1024 * 1024] * 2,
        [30, 30],
        [0, 0],
    ]


async def test_the_threads_of_trusted_git_do_not_grow_with_the_processors(tmp_path):
    # Each one reserves address space, and the limit does not grow. With 32 processors Git
    # could not start its threads (#680).
    threads = await GitProcess(shutil.which("git"), ProcessLimits()).run(
        "config", "--get", "pack.threads", cwd=tmp_path)
    assert 1 <= int(threads) <= 4


@LINUX
async def test_actual_git_process_inherits_the_same_guard_inode(tmp_path, monkeypatch):
    native_spawn = asyncio.create_subprocess_exec
    started, release = asyncio.Event(), asyncio.Event()
    handles = []

    async def held_return(*args, **kwargs):
        handle = await native_spawn(*args, **kwargs)
        handles.append(handle)
        started.set()
        await release.wait()
        return handle

    monkeypatch.setattr(asyncio, "create_subprocess_exec", held_return)
    paths = AcquisitionPaths(tmp_path, acquisition_id_for("lease-importer", 1))
    git = shutil.which("git")
    async with acquisition_guard(paths) as guard:
        task = asyncio.create_task(
            GitProcess(git, ProcessLimits()).run(
                "hash-object",
                "--stdin",
                cwd=tmp_path,
                guard=guard,
            )
        )
        try:
            await started.wait()
            process = handles[0]
            async with asyncio.timeout(5):
                while Path(f"/proc/{process.pid}/exe").resolve() != Path(git).resolve():
                    await asyncio.sleep(0.001)
            inherited = Path(f"/proc/{process.pid}/fd/{guard}")
            observed = inherited.stat().st_ino if inherited.exists() else None
        finally:
            release.set()
            await task
        assert observed == os.fstat(guard).st_ino, "actual Git lost the acquisition's open guard"
