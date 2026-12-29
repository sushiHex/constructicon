"""Start a program, and stop it with everything that it started.

To stop its process group is not enough: a helper can have a session of its own, or no parent any
more. Windows has jobs for this. Elsewhere this file runs as a keeper, one for each program. Linux
gives a keeper each process of the program whose parent ends. macOS has nothing like that, so a
helper with a session of its own goes on there. Both ways also work when somebody kills this
process: the system closes the job, or the pipe that the keeper looks at.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import select
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

Begun = tuple["subprocess.Popen[bytes]", Callable[[], None]]


def begin(command: str, **how: Any) -> Begun:
    """Start a command line of the shell. The second value stops what is at work of it, also when
    the program itself has ended, and returns when all of it is gone. Call it once."""
    if sys.platform == "win32":
        return _in_a_job(command, **how)
    ends, held = os.pipe()  # Only this process has the second one, for as long as it lives.
    try:
        process = subprocess.Popen(
            [sys.executable, "-I", "-S", __file__, str(ends), command], start_new_session=True,
            pass_fds=(ends, *how.pop("pass_fds", ())), **how)
    except BaseException:
        os.close(held)
        raise
    finally:
        os.close(ends)

    def stop() -> None:
        os.close(held)
        process.wait()

    return process, stop


if sys.platform == "win32":
    def _in_a_job(command: str, **how: Any) -> Begun:
        kernel, native = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("ntdll")
        kernel.CreateJobObjectW.restype = ctypes.c_void_p

        def sure(done: Any) -> Any:
            if not done:
                raise ctypes.WinError(ctypes.get_last_error())
            return done

        job = ctypes.c_void_p(sure(kernel.CreateJobObjectW(None, None)))
        try:
            # JOBOBJECT_EXTENDED_LIMIT_INFORMATION with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE.
            limits = (ctypes.c_uint64 * 18)(0, 0, 0x2000)
            sure(kernel.SetInformationJobObject(
                job, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
            # CREATE_SUSPENDED: it must not start anything before it is in the job.
            process = subprocess.Popen(
                command, shell=True, creationflags=4 | subprocess.CREATE_NO_WINDOW, **how)
            try:
                handle = ctypes.c_void_p(int(process._handle))  # type: ignore[attr-defined]
                sure(kernel.AssignProcessToJobObject(job, handle))
                if status := native.NtResumeProcess(handle):
                    raise OSError(f"Windows does not start it: status {status & 0xffffffff:#x}")
            except BaseException:
                process.kill()
                process.wait()
                raise
        except BaseException:
            kernel.CloseHandle(job)
            raise

        def stop() -> None:
            # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION, with ActiveProcesses at the end but one.
            counts = (ctypes.c_uint32 * 12)(*[1] * 12)
            try:
                sure(kernel.TerminateJobObject(job, 1))
                process.wait()
                while counts[10]:
                    time.sleep(0.01)
                    sure(kernel.QueryInformationJobObject(
                        job, 1, ctypes.byref(counts), ctypes.sizeof(counts), None))
            finally:
                kernel.CloseHandle(job)  # This stops it too.

        return process, stop

else:
    def _keep(ends: int, command: str) -> int:
        """Run the program until it ends or the other end of the pipe closes, and stop what is left.
        All children of a keeper are of its program, so it asks for nobody else's."""
        if sys.platform == "linux" and ctypes.CDLL(None).prctl(36, 1, 0, 0, 0):  # A subreaper.
            raise OSError("Linux does not let this process keep a program")
        os.set_inheritable(ends, False)
        program = subprocess.Popen(command, shell=True, close_fds=False, start_new_session=True)
        pipe = select.poll()
        pipe.register(ends, select.POLLIN)
        while (code := program.poll()) is None and not pipe.poll(50):
            pass
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(program.pid, signal.SIGKILL)
        program.wait()
        left_alone = set[int]()
        while left := _children() - left_alone:  # Each one that ends can leave us its own.
            for pid in left:
                try:  # Nobody else gets this number before we have waited for it.
                    os.kill(pid, signal.SIGKILL)
                    os.waitpid(pid, 0)
                except PermissionError:  # It became another user, as with sudo.
                    left_alone.add(pid)
        return 1 if code is None else code if code >= 0 else 128 - code  # As a shell says it.

    def _children() -> set[int]:
        """The processes whose parent is this one. Without /proc, none."""
        found = set()
        for path in Path("/proc").glob("[0-9]*/stat"):
            with contextlib.suppress(OSError):  # It can end at any moment.
                # The name of a program comes before this, and can have spaces and brackets.
                if int(path.read_bytes().rpartition(b")")[2].split()[1]) == os.getpid():
                    found.add(int(path.parent.name))
        return found

    if __name__ == "__main__":
        sys.exit(_keep(int(sys.argv[1]), sys.argv[2]))
