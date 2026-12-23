"""One operator command in its own process, with only SSH and SCP replaced.

As the launcher this runs an operator script as ``__main__`` and denies every new
process except Git and the stand-in. As the stand-in it hands the argv, folder and
input it really received to the guest double over local IPC and returns the answer.
Neither role opens a network connection. The denial is a Python audit hook, which is
tried on the real programs first. It is not an operating system sandbox.
"""

import base64
import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

DENIED = ("os.exec", "os.spawn", "os.posix_spawn", "os.system", "os.startfile")


def stand_in(address, argv):
    from multiprocessing.connection import Client

    data = base64.b64encode(sys.stdin.buffer.read()).decode()
    with Client(address) as guest:
        guest.send_bytes(json.dumps({"argv": argv, "cwd": os.getcwd(), "data": data}).encode())
        code, out, err = json.loads(guest.recv_bytes())
    sys.stdout.buffer.write(base64.b64decode(out))
    sys.stderr.buffer.write(base64.b64decode(err))
    return code


def stand_in_argv(address, argv):
    return [sys.executable, "-I", "-S", "-B", __file__, "--stand-in", address, *argv]


def own_folders(check, base):
    """The real permission check on every test folder. The shared Temp above is not ours."""
    return lambda path, *, leaf: check(path, leaf=leaf) if path.is_relative_to(base) else None


def launch(config, script, argv):
    ledger = Path(config["ledger"])
    replacement = subprocess.list2cmdline(stand_in_argv(config["address"], []))

    def record(kind, value):
        with ledger.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps([kind, value]) + "\n")

    def imported():
        names = ("constructicon", "scripts.ops.claude_read_session")
        record("imported", [sys.modules[name].__file__ for name in names if name in sys.modules])

    def audit(event, args):
        if event == "subprocess.Popen":
            command = args[1] if isinstance(args[1], str) else subprocess.list2cmdline(args[1])
            for kind, prefix in (("stand-in", replacement), ("git", "git --no-pager ")):
                if command.startswith(prefix):
                    record(kind, None)
                    return
            record("denied", command)
        elif not event.startswith(DENIED):
            return
        raise RuntimeError("process creation denied")

    sys.addaudithook(audit)
    # Prove the denial on the real programs before any operator code runs.
    for program in config["replaced"]:
        try:
            subprocess.Popen([program, "-V"])
        except RuntimeError:
            continue
        raise AssertionError("the real transport program was started")

    run = subprocess.run

    def replaced(command, **kwargs):
        if command[0] not in config["replaced"]:
            return run(command, **kwargs)
        record("limit", kwargs["timeout"])
        result = run(stand_in_argv(config["address"], command), **kwargs)
        if config["lost_after"] and config["lost_after"] in command[-1]:
            imported()
            os._exit(70)  # The operator process dies after the guest acted.
        return result

    subprocess.run = replaced
    root = Path(script).resolve().parents[2]
    sys.path[:0] = [str(root), str(root / "src")]
    if os.name == "nt":
        from scripts.ops import m9_owner_approval as custody

        custody._check_windows_acl = own_folders(custody._check_windows_acl, config["base"])
    sys.argv = [script, *argv]
    try:
        runpy.run_path(script, run_name="__main__")
    finally:
        imported()


if __name__ == "__main__":
    if sys.argv[1] == "--stand-in":
        raise SystemExit(stand_in(sys.argv[2], sys.argv[3:]))
    launch(json.loads(Path(sys.argv[1]).read_bytes()), sys.argv[2], sys.argv[3:])
