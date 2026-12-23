"""Portable operator-contract unit tests.

Synthetic receipt helpers below exercise consumer rejection only. Actual
generated-command execution and receipt propagation belong to the Linux
rehearsal; compilation or Bash syntax is never labeled native execution.
"""

from __future__ import annotations

import copy
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from scripts.ops import claude_read_commands as commands
from scripts.ops import claude_read_session as session

from tests.git_bash import git_bash


def binding_record():
    values = dict.fromkeys((*commands.BASE, *commands.LATE), "UNREVIEWED")
    values.update(
        EXPECTED_BOOT="00000000-0000-4000-8000-000000000001",
        R="/home/fixture/m8-claude-first-read-fixture",
        RUN="/var/lib/m8-cr-run-fixture",
        AUTH="/var/lib/m8-cr-auth-fixture",
        ACQ="/var/lib/m8-cr-acq-fixture",
        QUAL="/var/lib/m8-cr-run-fixture/qualify.json",
        ACTOR="static:fixture",
        READ_KEY="fixture-read",
        AUTHORIZATION_ID="fixture-read",
    )
    return {
        "schema_version": 2,
        "controller_commit": "4adb8298bb933c4fac1894308ad9b4e39823c19d",
        "namespace": "fixture-read-session",
        "controller_workspace": "/home/fixture/controller",
        "launch_workspace": "/home/fixture/launch",
        "mode": "subscription",
        "values": values,
        "pins": {
            "launch_commit": "1" * 40,
            "configuration_sha256": "2" * 64,
            "controller_helper_sha256": "3" * 64,
            "launch_helper_sha256": "4" * 64,
            "checker_path": "/var/lib/fixture-checker/check_claude_phase.py",
            "checker_sha256": "5" * 64,
            "checker_size": 17476,
            "drift_sha256": "6" * 64,
            "drift_stdout": "NO DRIFT: fixture\n",
            "d2_commit": "8c1b14eed6f02474abcc1ac998e3bf87f8c6ade3",
            "d2_workspace": "/home/fixture/m8-host",
        },
    }


def write(path, value):
    path.write_bytes(session.json_bytes(value))


def build(tmp_path, record, phase, evidence):
    binding_file = tmp_path / (phase + "-bindings.json")
    write(binding_file, record)
    package = tmp_path / phase
    revision = commands.operator_revision()
    manifest = commands.build_package(phase, binding_file, evidence, package, revision)
    pins, bindings = commands.package_checked(package, manifest, revision)
    return package, manifest, pins, bindings


def synthetic_receipt(evidence, package, manifest, pins, bindings):
    """Consumer unit input, deliberately not a claim that the script executed."""
    phase = pins["phase"]
    write(
        evidence / (phase + ".status.json"),
        {"completed": True, "returncode": 0, "timed_out": False},
    )
    (evidence / (phase + ".stdout")).write_bytes(commands.PHASES[phase].stdout)
    (evidence / (phase + ".stderr")).write_bytes(b"")
    (evidence / (phase + "-context.json")).write_bytes(
        commands.context_bytes(manifest, pins, bindings),
    )


def synthetic_d2_predecessors(tmp_path, record, evidence):
    for phase in ("d2-preserve", "d2-verify"):
        package, manifest, pins, bindings = build(tmp_path, record, phase, evidence)
        synthetic_receipt(evidence, package, manifest, pins, bindings)
    verify = {
        "command": "verify",
        "commit": record["pins"]["d2_commit"],
        "first_parent": True,
        "script_matches_commit": True,
        "installed": True,
    }
    probe = {
        "qualified": True,
        "commit": record["pins"]["d2_commit"],
        "scope": "runner_prerequisites_only",
        "production_available": False,
    }
    (evidence / "d2-lr2.out").write_bytes(
        (
            record["values"]["EXPECTED_BOOT"]
            + "\nverify exit 0\n"
            + json.dumps(verify)
            + "\nprobe exit 0\n"
            + json.dumps(probe)
            + "\n"
        ).encode()
    )


@pytest.fixture
def consumer_world(tmp_path):
    record = binding_record()
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    synthetic_d2_predecessors(tmp_path, record, evidence)
    for phase in ("controller-verify", "launch-verify", "checker-verify", "parents"):
        package, manifest, pins, bindings = build(tmp_path, record, phase, evidence)
        synthetic_receipt(evidence, package, manifest, pins, bindings)
    package, manifest, pins, bindings = build(tmp_path, record, "pre-reload-inventory", evidence)
    synthetic_receipt(evidence, package, manifest, pins, bindings)
    _synthetic_readback(evidence, "pre-reload-inventory", "stderr",
                        "pre-reload-inventory.command.stderr", b"")
    _synthetic_readback(evidence, "pre-reload-inventory", "inventory",
                        "pre-reload-inventory.json",
                        b'{"highest_generation": 1, "withdrawn": true}\n')
    return record, evidence


DRIFT_FAULTS = {
    "launch-drift-refused": b"synthetic drifted state\n",
    "launch-drift-oversized": b"x" * 4097,
}


@pytest.mark.parametrize("fault", [None, "occupied-launch-drift", "launch-readback-warning",
                                   *DRIFT_FAULTS],
                         ids=["compose", "occupied-launch-drift", "launch-readback-warning",
                              *DRIFT_FAULTS])
def test_verification_pair_owns_outputs_from_a_different_caller_cwd(tmp_path, fault):
    """Run the generated Bash and guard behind a closed, synthetic host transport."""
    bash = git_bash()
    record = binding_record()
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    caller = tmp_path / "unrelated-caller"
    caller.mkdir()
    caller_drift = caller / "drift"
    caller_drift.mkdir()
    (caller_drift / "existing").write_bytes(b"unrelated cwd artifact")
    home = tmp_path / "guest-home"
    home.mkdir()
    boot = tmp_path / "boot"
    boot.write_bytes((record["values"]["EXPECTED_BOOT"] + "\n").encode())
    profiles = tmp_path / "apparmor-profiles"
    profiles.write_bytes(b"synthetic installed profile\n")
    drift_calls = tmp_path / "drift-calls"
    drift_tool = tmp_path / "fake-drift.py"
    drift_fault = tmp_path / "drift-fault"
    drift_tool.write_bytes((
        "import sys\nfrom pathlib import Path\n"
        f"with Path({drift_calls.as_posix()!r}).open('ab') as f: f.write(b'x')\n"
        f"drifted = Path({drift_fault.as_posix()!r})\n"
        "if drifted.exists():\n"
        "    sys.stdout.buffer.write(drifted.read_bytes())\n"
        "    sys.stderr.buffer.write(b'synthetic drift diagnostic\\n')\n"
        "    raise SystemExit(0)\n"
        f"sys.stdout.buffer.write({record['pins']['drift_stdout'].encode()!r})\n"
    ).encode())
    record["pins"]["drift_sha256"] = commands.sha(drift_tool.read_bytes())
    verifiers = {
        "controller-verify": ("controller", "m8_host_artifacts.py", "verify-controller"),
        "launch-verify": ("launch", "claude_host_artifacts.py", "verify"),
    }
    fake_records = {}
    for phase, (role, script, subcommand) in verifiers.items():
        workspace = home / role
        workspace.mkdir()
        helper = workspace / script
        raw = session.json_bytes({"synthetic_verifier": role})
        fake_records[phase] = raw
        expected_stdin = profiles.read_bytes() if role == "launch" else b""
        helper.write_bytes((
            "import sys\n"
            f"assert sys.argv[1] == {subcommand!r}\n"
            f"assert sys.stdin.buffer.read() == {expected_stdin!r}\n"
            f"sys.stdout.buffer.write({raw!r})\n"
        ).encode())
        record["pins"][role + "_helper_sha256"] = commands.sha(helper.read_bytes())
    synthetic_d2_predecessors(tmp_path, record, evidence)

    revision = commands.operator_revision()
    target, alias = "fixture@127.0.0.1", "offline-fixture"

    def execute(phase, role):
        diagnostic = (b"synthetic readback warning\n"
                      if fault == "launch-readback-warning" and phase == "launch-verify" else b"")
        package, manifest, pins, bindings = build(tmp_path, record, phase, evidence)
        captures = tmp_path / (phase + "-captures")
        captures.mkdir()
        grant_path = tmp_path / (phase + "-grant")
        write(grant_path, {
            "schema_version": 1,
            "phase": phase,
            "package_manifest": manifest,
            "operator_revision": revision,
            "controller_commit": bindings.controller_commit,
            "bindings_sha256": pins["bindings_sha256"],
            "boot": bindings.values["EXPECTED_BOOT"],
            "target_sha256": commands.sha((target + "\0" + alias).encode()),
            "checks": dict.fromkeys(commands.COMMON_CHECKS | commands.PHASES[phase].checks, True),
        })
        directory = home / commands.remote_name(bindings, phase, manifest)
        argv_seen = []

        def fake_host(argv, **kwargs):
            argv_seen.append(argv)
            if argv[0] == session.SCP:
                assert argv[-1] == f"{target}:{directory.name}/"
                files = sorted(package.iterdir())
                assert sorted(argv[2 + len(session.ssh_options(alias)):-1]) == sorted(
                    session._copy_path(path) for path in files
                )
                for path in files:
                    (directory / path.name).write_bytes(path.read_bytes())
                return subprocess.CompletedProcess(argv, 0)
            assert argv[0] == session.SSH and argv[-2] == target
            program = argv[-1]
            if program.startswith("/usr/bin/python3"):
                # Synthetic HOME custody only. The real mkdir and shell run below.
                assert directory.name in shlex.split(program)[-1]
                return subprocess.CompletedProcess(argv, int(directory.exists()))
            if program.startswith("test "):
                # Resolve the actual readback argv against fixture guest paths.
                read_command = program.split(" && ", 1)[1]
                _, guest_path, owner, limit = shlex.split(read_command)[-4:]
                assert owner == "operator"
                if read_command.startswith("cd "):
                    # A staged leaf is named from the directory staging created.
                    assert read_command.startswith(f'cd "$HOME/{directory.name}" && ')
                    assert guest_path.startswith("$PWD/")
                    guest_path = f"/home/fixture/{directory.name}/" + guest_path[5:]
                relative = Path(guest_path).relative_to("/home/fixture")
                if not (home / relative).exists():
                    return subprocess.CompletedProcess(argv, 1)
                raw = (home / relative).read_bytes()
                # The guest reader's own bound is not run here; the operator's is.
                assert len(raw) <= int(limit) or fault == "launch-drift-oversized"
                child = ("import sys; "
                         f"sys.stdout.buffer.write({raw!r}); "
                         f"sys.stderr.buffer.write({diagnostic!r})")
                return subprocess.run([sys.executable, "-I", "-S", "-B", "-c", child], **kwargs)
            if program.startswith('cd "$HOME/'):
                # Substitute only the synthetic host's fixed absolute resources.
                source = (directory / "phase.sh").read_bytes()
                assert source.startswith(b"#!/bin/bash\nset -Eeuo pipefail -C\numask 077\n")
                script = source.decode()
                for old, new in {
                    "/usr/bin/python3": shlex.quote(Path(sys.executable).as_posix()),
                    "/proc/sys/kernel/random/boot_id": shlex.quote(boot.as_posix()),
                    "/home/fixture/" + role: (home / role).as_posix(),
                    'subprocess.Popen([str(tool)]': 'subprocess.Popen([sys.executable, str(tool)]',
                    'Path("/usr/local/bin/m8-host-drift")': f"Path({drift_tool.as_posix()!r})",
                    "sudo -n /usr/bin/cat /sys/kernel/security/apparmor/profiles":
                        "/usr/bin/cat " + shlex.quote(profiles.as_posix()),
                }.items():
                    script = script.replace(old, new)
                assert "sudo " not in script and "/usr/local/bin/m8-host-drift" not in script
                (directory / "fixture-phase.sh").write_bytes(script.encode())
                if fault == "occupied-launch-drift" and phase == "launch-verify":
                    (directory / "drift").mkdir()
                    (directory / "drift/stdout").write_bytes(b"prior capture")
                # Keep the real cd and package checksum checks. The copied script
                # is checked before the test invokes its host-substituted twin.
                assert program.endswith("/bin/bash phase.sh < /dev/null")
                program = program.removesuffix("/bin/bash phase.sh < /dev/null")
                program += "/bin/bash fixture-phase.sh < /dev/null"
            else:
                assert program.startswith("umask 077;")
            return subprocess.run(
                [bash, "-c", program], **{**kwargs, "cwd": caller, "env": {
                    **os.environ, "HOME": home.as_posix(),
                }},
            )

        if fault in DRIFT_FAULTS and phase == "launch-verify":
            drift_fault.write_bytes(DRIFT_FAULTS[fault])
        status = session.one_phase(
            package, manifest, revision, evidence, grant_path, captures, target, alias,
            commands.sha(grant_path.read_bytes()), run=fake_host,
        )
        assert len(argv_seen) == 4

        def refusal_readback(part):
            return session.readback(package, manifest, revision, evidence, part, captures,
                                    target, alias, run=fake_host)

        if fault in DRIFT_FAULTS and phase == "launch-verify":
            # The guard refused with a capture it owns. Each retained leaf is
            # retrieved exactly by one fixed read, and the phase stays refused.
            assert status == {"completed": True, "returncode": 1, "timed_out": False}
            assert (evidence / "launch-verify.stderr").read_bytes() == b"drift-guard-refused\n"
            retained = {
                "drift-status": b'{"launch_requested": true, "returncode": 0}\n',
                "drift-stdout": DRIFT_FAULTS[fault],
                "drift-stderr": b"synthetic drift diagnostic\n",
            }
            before = {p.name for p in evidence.iterdir()}
            for part, raw in retained.items():
                slot = "launch-verify.refusal." + part
                if len(raw) > 4096:
                    with pytest.raises(commands.Refused):
                        refusal_readback(part)
                    assert not (evidence / slot).exists()
                    continue
                assert refusal_readback(part) == {
                    "completed": True, "returncode": 0, "timed_out": False,
                }
                assert (evidence / slot).is_file(), slot
                assert (evidence / slot).read_bytes() == raw
            assert len(argv_seen) == 7
            for argv in argv_seen[4:]:
                # Only the boot test and the protected read cross the boundary,
                # and the read starts from the directory staging created.
                boot_test, staged, read = argv[-1].split(" && ")
                assert boot_test.startswith(
                    'test "$(/usr/bin/cat /proc/sys/kernel/random/boot_id)"')
                assert staged == f'cd "$HOME/{directory.name}"'
                assert read.endswith((' "$PWD/drift/status.json" operator 256',
                                      ' "$PWD/drift/stdout" operator 4096',
                                      ' "$PWD/drift/stderr" operator 4096'))
                reader = shlex.split(read)
                assert reader[:5] == ["/usr/bin/python3", "-I", "-S", "-B", "-c"]
                assert reader[5] == commands._READ_CODE and len(reader) == 9
                assert reader[-2:] in (["operator", "256"], ["operator", "4096"])
            added = {p.name for p in evidence.iterdir()} - before
            assert all(name.startswith("launch-verify-readback-drift-")
                       or name.startswith("launch-verify.refusal.drift-") for name in added)
            assert not list((home / role).glob("*.json"))
            with pytest.raises(commands.Refused):
                commands.check_phase_receipt(bindings, phase, evidence)
            return directory
        if fault == "occupied-launch-drift" and phase == "launch-verify":
            # This guard never owned a capture, so it wrote no status. The prior
            # stream leaf exists and is readable, but is never requested.
            with pytest.raises(commands.Refused) as missing:
                refusal_readback("drift-status")
            assert type(missing.value) is commands.Refused
            assert not (evidence / "launch-verify.refusal.drift-status").exists()
            assert len(argv_seen) == 5
            with pytest.raises(commands.Refused) as unowned:
                refusal_readback("drift-stdout")
            assert str(unowned.value) == "refusal-evidence-refused capture-status-not-read"
            assert len(argv_seen) == 5
            assert not (evidence / "launch-verify.refusal.drift-stdout").exists()
            argv_seen.pop()
            assert status == {"completed": True, "returncode": 1, "timed_out": False}
            assert (evidence / "launch-verify.stderr").read_bytes() == b"drift-guard-refused\n"
            assert (evidence / "launch-verify.stdout").read_bytes() == b""
            assert {p.name: p.read_bytes() for p in (directory / "drift").iterdir()} == {
                "stdout": b"prior capture",
            }
            assert not list((home / role).glob("*.json"))
            assert not list((home / role).glob("*.txt"))
            with pytest.raises(commands.Refused):
                commands.check_phase_receipt(bindings, phase, evidence)
            return directory

        zero = {"completed": True, "returncode": 0, "timed_out": False}
        assert status == zero
        assert (evidence / (phase + ".stdout")).read_bytes() == commands.PHASES[phase].stdout
        assert (evidence / (phase + ".stderr")).read_bytes() == b""
        try:
            readback = session.readback(
                package, manifest, revision, evidence, "verification", captures, target, alias,
                run=fake_host,
            )
        except (commands.Refused, OSError):
            assert diagnostic
        else:
            assert not diagnostic, "a zero-exit readback warning must refuse"
            assert readback == zero
        assert len(argv_seen) == 5
        guest_path, _, _, slot = commands.readback_spec(bindings, phase, "verification", manifest)
        expected_name = record["namespace"] + "-" + phase + ".json"
        assert guest_path == f"/home/fixture/{role}/{expected_name}"
        assert (home / role / expected_name).read_bytes() == fake_records[phase]
        prefix = phase + "-readback-verification"
        assert json.loads((captures / (prefix + ".status.json")).read_bytes()) == zero
        assert (captures / (prefix + ".stdout")).read_bytes() == fake_records[phase]
        assert (captures / (prefix + ".stderr")).read_bytes() == diagnostic
        if diagnostic:
            for leaf in (
                slot, prefix + ".status.json", prefix + ".stderr", prefix + "-context.json",
            ):
                assert not (evidence / leaf).exists()
            return directory
        assert (evidence / slot).read_bytes() == fake_records[phase]
        commands.readback_receipt(evidence, bindings.expanded(), phase, "verification", slot)

        def retained_files():
            return {
                path: path.read_bytes()
                for root in (home, evidence, captures, package)
                for path in root.rglob("*")
                if path.is_file()
            }

        retained_before_checks = retained_files()
        for _ in range(2):
            validated_pins, validated_bindings = commands.validated_package(
                package, manifest, revision, evidence,
            )
            assert validated_pins["phase"] == phase
            commands.check_phase_receipt(validated_bindings, phase, evidence)
        # A checked phase has nothing to retrieve: refused before any transport.
        for part in commands.REFUSAL_OUTPUTS:
            with pytest.raises(commands.Refused) as clean:
                refusal_readback(part)
            assert str(clean.value) == "refusal-evidence-refused phase-not-refused"
        assert retained_files() == retained_before_checks
        assert len(argv_seen) == 5
        assert (directory / "drift/stdout").read_bytes() == record["pins"]["drift_stdout"].encode()
        assert (directory / "drift/stderr").read_bytes() == b""
        assert json.loads((directory / "drift/status.json").read_bytes()) == {
            "launch_requested": True, "returncode": 0,
        }
        return directory

    phase_dirs = [execute(phase, role) for phase, (role, _, _) in verifiers.items()]
    assert len(set(phase_dirs)) == 2
    assert (caller_drift / "existing").read_bytes() == b"unrelated cwd artifact"
    assert drift_calls.read_bytes() == (b"x" if fault == "occupied-launch-drift" else b"xx")


def test_refusal_readbacks_follow_the_guard_placement(consumer_world):
    """Each phase's declared capture is where its own generated script points G1."""
    record, evidence = consumer_world
    bindings = commands.Bindings.from_dict(record)
    placed = {
        "drift": b'\nDRIFT_CAPTURE="$PWD/drift"\n',
        "drift-d2/after-record": (
            b'DRIFT_RECORDS="$D2_PHASE_ROOT/drift-d2"\n',
            b'DRIFT_CAPTURE="$DRIFT_RECORDS/after-record"\n',
            b'readonly D2_PHASE_ROOT="$PWD"\n',
        ),
    }
    guard = commands._fence("guard", "G1: private drift boundary").encode()
    compiled = set()
    for phase in commands.PHASES:
        capture = commands.refusal_capture(phase)
        declared = commands.refusal_outputs(phase)
        assert declared == ({} if phase == "d2-preserve" else commands.REFUSAL_OUTPUTS)
        assert not set(declared) & set(commands.PHASES[phase].outputs)
        try:
            script = commands.compile_phase(bindings, phase, evidence)
        except (commands.Refused, OSError):
            continue
        compiled.add(phase)
        assert script.count(b"DRIFT_CAPTURE=") == script.count(guard) == (capture is not None)
        for line in [placed[capture]] if capture == "drift" else placed.get(capture, ()):
            assert script.count(line) == 1, (phase, line)
    assert compiled >= {"d2-preserve", "d2-verify", "controller-verify", "launch-verify"}
    argv = session.readback_argv(bindings, "d2-verify", "drift-stdout", "a" * 64,
                                 "fixture@127.0.0.1", "offline-fixture")
    name = commands.remote_name(bindings, "d2-verify", "a" * 64)
    assert argv[-1].split(" && ")[1] == f'cd "$HOME/{name}"'
    assert argv[-1].endswith(' "$PWD/drift-d2/after-record/stdout" operator 4096')
    with pytest.raises(commands.Refused):
        session.readback_argv(bindings, "d2-preserve", "drift-stdout", "a" * 64,
                              "fixture@127.0.0.1", "offline-fixture")
    for name, capture, part in (("Bad", "drift", "drift-stdout"), ("ok", "other", "drift-stdout"),
                                ("ok", "drift", "stdout"), ("ok/../x", "drift", "drift-stdout")):
        with pytest.raises(commands.Refused):
            commands.staged_read_command(name, capture, part)


@pytest.mark.parametrize("case", ["namespace", "diagnostic-namespace", "diagnostic-workspace"])
def test_verification_writes_the_name_its_readback_asks_for(tmp_path, case):
    """#308: the producer writes exactly the path `readback_spec` reads."""
    record = binding_record()
    if case == "diagnostic-namespace":
        record["namespace"] = "canonical-policy-diagnostic-x"
    elif case == "diagnostic-workspace":
        record["controller_workspace"] = "/home/fixture/canonical-policy-diagnostic-controller"
        record["launch_workspace"] = "/home/fixture/canonical-policy-diagnostic-launch"
    namespace = record["namespace"]
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    synthetic_d2_predecessors(tmp_path, record, evidence)
    bindings = commands.Bindings.from_dict(record)
    spec = {
        phase: commands.readback_spec(bindings, phase, "verification", "a" * 64)[0]
        for phase in ("controller-verify", "launch-verify")
    }
    script = commands.compile_phase(bindings, "controller-verify", evidence).decode()
    name = f"{namespace}-controller-verify.json"
    lines = script.splitlines()
    assert lines.count("W=" + shlex.quote(record["controller_workspace"])) == 1
    assert script.count(f'> "$W/{name}"') == 1
    (verify,) = [line for line in lines if " verify-controller " in line]
    assert verify.endswith(f' < /dev/null > "$W/{name}"')
    assert record["controller_workspace"] + "/" + name == spec["controller-verify"]
    script = commands.compile_phase(bindings, "launch-verify", evidence).decode()
    name = f"{namespace}-launch-verify.json"
    lines = script.splitlines()
    assert lines.count("AW=" + shlex.quote(record["launch_workspace"])) == 1
    assert lines.count(f'R="$AW/{name}"') == 1
    (verify,) = [line for line in lines if "claude_host_artifacts.py\" verify " in line]
    assert verify.endswith(' > "$R"')
    assert record["launch_workspace"] + "/" + name == spec["launch-verify"]


# The exact destination token each declared variable's producer writes to.
DESTINATION = {
    "R": '"$R/{leaf}"',
    "RUN": '"$RUN/{leaf}"',
    "AUTH": '"$AUTH/{leaf}"',
    "ACQ": '"$ACQ/{leaf}"',
    "QUAL": '"$QUAL"',
    "CONTROLLER_W": '> "$W/{leaf}"',
    "CLAUDE_W": 'R="$AW/{leaf}"',
    "PHASE_DIRECTORY": '"$RECORDS/lr2.out"',
}
COMPILED_IN_FIXTURE = {
    "d2-preserve", "d2-verify", "controller-verify", "launch-verify", "checker-verify",
    "parents", "pre-reload-inventory", "reload", "reload-check", "qualify-check", "inventory",
    "fixture",
}
REFUSED_IN_FIXTURE = {
    "qualify", "withdraw-before", "publish", "sealed-install", "activate", "mint",
    "candidate-pins", "authority-install", "read", "withdraw-after",
}
# Outputs not pinned here: their phase refuses to compile without later receipts.
UNPINNED = {
    (phase, part): "phase needs predecessor receipts the fixture world does not hold"
    for phase in REFUSED_IN_FIXTURE
    for part in commands.PHASES[phase].outputs
}


def test_every_compiled_phase_writes_its_declared_outputs(consumer_world):
    """#308: each declared output's exact destination token is in its compiled script."""
    record, evidence = consumer_world
    bindings = commands.Bindings.from_dict(record)
    compiled, refused = set(), set()
    for phase in commands.PHASES:
        try:
            script = commands.compile_phase(bindings, phase, evidence)
        except (commands.Refused, OSError):
            refused.add(phase)
            continue
        compiled.add(phase)
        for part, (variable, suffix, _) in commands.PHASES[phase].outputs.items():
            if (phase, part) in UNPINNED:
                continue
            leaf = suffix.format(namespace=bindings.namespace)
            token = DESTINATION[variable].format(leaf=leaf)
            assert token.encode() in script, (phase, part, token)
            if variable == "PHASE_DIRECTORY":
                assert suffix == "d2-records/lr2.out"
                assert b'RECORDS="$D2_PHASE_ROOT/d2-records"\n' in script
    assert compiled == COMPILED_IN_FIXTURE
    assert refused == REFUSED_IN_FIXTURE


def test_d2_record_is_read_where_staging_put_it(consumer_world):
    """#308: the D2 record is read below `$HOME/<staged name>`, not a path guessed from R."""
    record, _ = consumer_world
    bindings = commands.Bindings.from_dict(record)
    name = commands.remote_name(bindings, "d2-verify", "a" * 64)
    argv = session.readback_argv(bindings, "d2-verify", "record", "a" * 64,
                                 "fixture@127.0.0.1", "offline-fixture")
    reader = shlex.join(["/usr/bin/python3", "-I", "-S", "-B", "-c", commands._READ_CODE])
    assert argv[-1].endswith(
        f' && cd "$HOME/{name}" && {reader} "$PWD/d2-records/lr2.out" operator 65536'
    )
    assert "/home/fixture/" + name not in argv[-1]
    path, limit, service, slot = commands.readback_spec(bindings, "d2-verify", "record", "a" * 64)
    assert (path, limit, service, slot) == (None, 65536, False, "d2-lr2.out")
    with pytest.raises(commands.Refused):
        commands.protected_read_command(path, limit, service)
    with pytest.raises(commands.Refused):
        commands.output_read_command("d2-verify", "record", "Bad")
    with pytest.raises(commands.Refused):
        commands.output_read_command("reload", "stdout", name)
    expected = commands.protected_read_command(*commands.readback_spec(
        bindings, "reload", "stdout", "a" * 64)[:3])
    assert commands.output_read_command("reload", "stdout", name, bindings) == expected


def _checked_values(record):
    bindings = commands.Bindings.from_dict(record)
    return bindings.expanded()


def test_declared_outputs_are_disjoint_for_the_fixture_binding():
    commands.values_checked(_checked_values(binding_record()), "d2-preserve")


def test_nested_declared_outputs_refuse():
    # An installed workspace below R now refuses first as its cause, so no
    # accepted binding nests outputs; a declaration below another one does.
    values = _checked_values(binding_record())
    phases = dict(commands.PHASES)
    phases["launch-verify"] = commands._phase(
        outputs={"verification": ("R", "inventory.json/nested.json", 8192)}
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(commands, "PHASES", phases)
        with pytest.raises(commands.PhaseOutputOverlapRefused) as caught:
            commands.values_checked(values, "d2-preserve")
    assert type(caught.value) is commands.PhaseOutputOverlapRefused
    assert caught.value.reason == "phase-output-overlap"


def test_equal_declared_outputs_refuse():
    # No accepted binding gives two outputs one path (installed workspaces stay
    # outside R); a second declaration of the inventory's own path does.
    values = _checked_values(binding_record())
    phases = dict(commands.PHASES)
    phases["launch-verify"] = commands._phase(
        outputs={"verification": ("R", "inventory.json", 8192)}
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(commands, "PHASES", phases)
        with pytest.raises(commands.PhaseOutputOverlapRefused) as caught:
            commands.values_checked(values, "d2-preserve")
    assert type(caught.value) is commands.PhaseOutputOverlapRefused
    assert caught.value.reason == "phase-output-overlap"


def test_duplicated_evidence_slot_refuses():
    values = _checked_values(binding_record())
    slots = dict(commands.OUTPUT_SLOTS)
    slots[("inventory", "inventory")] = "pre-reload-inventory.json"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(commands, "OUTPUT_SLOTS", slots)
        with pytest.raises(commands.PhaseOutputOverlapRefused) as caught:
            commands.values_checked(values, "d2-preserve")
    assert type(caught.value) is commands.PhaseOutputOverlapRefused
    assert caught.value.reason == "phase-output-overlap"


def _placed(field, value):
    """A fixture binding with one installed path moved; `{R}`-style roots expand."""
    record = binding_record()
    value = value.format(**record["values"])
    if field in ("controller_workspace", "launch_workspace"):
        record[field] = value
    else:
        record["pins"][field] = value
    return record


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("controller_workspace", "{RUN}/fixture"),
        ("controller_workspace", "{ACQ}"),
        ("launch_workspace", "{R}/launch"),
        ("launch_workspace", "{AUTH}/launch"),
        ("d2_workspace", "{RUN}/d2"),
        ("d2_workspace", "{R}"),
        ("checker_path", "{ACQ}/unlisted-child/check_claude_phase.py"),
        ("checker_path", "{AUTH}/check_claude_phase.py"),
        # `//` is its own anchor to PurePosixPath, yet one root to Linux.
        ("controller_workspace", "/{RUN}/fixture"),
        # The spelling refuses wherever it points: collapsing it would hide the guard.
        ("d2_workspace", "//home/fixture/m8-host"),
        # Also an output overlap; the cause is named first.
        ("controller_workspace", "{R}/inventory.json"),
    ],
)
def test_installed_path_inside_a_fresh_root_refuses(field, value):
    with pytest.raises(commands.InstalledPathRefused) as caught:
        commands.values_checked(_checked_values(_placed(field, value)), "d2-preserve")
    assert type(caught.value) is commands.InstalledPathRefused
    assert caught.value.reason == "installed-path-inside-fresh-root"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("controller_workspace", "/home/fixture/controller"),
        ("launch_workspace", "/home/fixture/controller"),
        ("controller_workspace", "/home/fixture"),
        ("d2_workspace", "/home"),
        ("controller_workspace", "{RUN}-tools"),
        ("checker_path", "{ACQ}-tools/check_claude_phase.py"),
    ],
)
def test_installed_path_outside_fresh_roots_is_accepted(field, value):
    try:
        commands.values_checked(_checked_values(_placed(field, value)), "d2-preserve")
    except commands.Refused as error:
        pytest.fail(f"accepted placement refused: {type(error).__name__}")


def test_a_malformed_fresh_root_is_not_named_as_a_placement():
    """Containment is named only for roots the binding could use."""
    record = binding_record()
    record["values"]["R"] = "/tmp/not-an-r-root"
    record["controller_workspace"] = "/tmp/not-an-r-root/tools"
    with pytest.raises(commands.Refused) as caught:
        commands.values_checked(_checked_values(record), "d2-preserve")
    assert type(caught.value) is commands.Refused


def test_isolated_real_entry_compiles_exclusive_package(tmp_path):
    record = binding_record()
    binding_file = tmp_path / "bindings.json"
    write(binding_file, record)
    output = tmp_path / "package"
    argv = [
        sys.executable,
        "-I",
        "-B",
        str(Path(session.__file__)),
        "compile",
        "--phase",
        "d2-preserve",
        "--bindings",
        str(binding_file),
        "--evidence",
        str(tmp_path),
        "--out",
        str(output),
        "--operator-revision",
        commands.operator_revision(),
    ]
    child = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, check=False)
    assert child.returncode == 0 and child.stderr == b""
    result = json.loads(child.stdout)
    pins, bound = commands.package_checked(
        output, result["package_manifest"], commands.operator_revision()
    )
    assert pins["controller_commit"] == record["controller_commit"]
    assert pins["operator_revision"] == commands.operator_revision()
    assert bound.mode == "subscription" and pins["controller_commit"] != pins["operator_revision"]
    repeated = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, check=False)
    assert repeated.returncode == 1


@pytest.mark.parametrize(
    "fault", ["extra", "size-bool", "unsafe-path", "plan", "legacy-field", "schema", "drift"],
)
def test_binding_shape_refuses_unknown_or_unsafe_data(fault):
    record = binding_record()
    if fault == "extra":
        record["command"] = "arbitrary"
    elif fault == "size-bool":
        record["pins"]["checker_size"] = True
    elif fault == "unsafe-path":
        record["controller_workspace"] = "/home/fixture/../other"
    elif fault == "plan":
        record["mode"] = "pro"
    elif fault == "legacy-field":
        record["selected_plan"] = record.pop("mode")
    elif fault == "schema":
        record["schema_version"] = 1
    else:
        record["pins"]["drift_stdout"] = "unbounded\nextra\n"
    with pytest.raises(commands.Refused):
        commands.Bindings.from_dict(record)


def test_phase_owns_producer_and_consumer_marker(consumer_world):
    record, evidence = consumer_world
    bindings = commands.Bindings.from_dict(record)
    commands.check_phase_receipt(bindings, "controller-verify", evidence)
    checker = commands.compile_phase(bindings, "checker-verify", evidence)
    assert record["pins"]["checker_sha256"].encode() in checker
    assert b"0o444" in checker and b"0o555" in checker
    assert "installed_checker_custody" not in commands.PHASES["checker-verify"].checks
    reload_script = commands.compile_phase(bindings, "reload", evidence)
    assert b" reload " in reload_script
    assert b"--mode subscription" in reload_script
    assert b"--selected-plan" not in reload_script
    with pytest.raises(TypeError):
        commands.phase_receipt(
            evidence, bindings.expanded(), "controller-verify", expected_stdout=b""
        )


@pytest.mark.parametrize(
    "fault", ["missing", "source", "controller", "boot", "script", "marker", "native", "timeout"]
)
def test_checker_receipt_is_load_bearing_consumer_guard(consumer_world, fault):
    record, evidence = consumer_world
    bindings = commands.Bindings.from_dict(record)
    if fault == "missing":
        (evidence / "checker-verify.status.json").unlink()
    elif fault in ("source", "controller", "boot", "script"):
        path = evidence / "checker-verify-context.json"
        value = json.loads(path.read_bytes())
        key = {
            "source": "operator_revision",
            "controller": "controller_commit",
            "boot": "boot",
            "script": "script_sha256",
        }[fault]
        value[key] = "0" * 64
        write(path, value)
    elif fault == "marker":
        (evidence / "checker-verify.stdout").write_bytes(b"drift-checked\nextra\n")
    else:
        write(
            evidence / "checker-verify.status.json",
            {
                "completed": fault == "native",
                "returncode": 1 if fault == "native" else None,
                "timed_out": fault == "timeout",
            },
        )
    with pytest.raises((commands.Refused, FileNotFoundError)):
        commands.compile_phase(bindings, "pre-reload-inventory", evidence)


@pytest.mark.parametrize(
    "fault", ["missing", "native", "stderr", "readback", "zero", "bool", "withdrawn"]
)
def test_reload_requires_positive_pre_reload_inventory(consumer_world, fault):
    record, evidence = consumer_world
    bindings = commands.Bindings.from_dict(record)
    phase = "pre-reload-inventory"
    if fault == "missing":
        (evidence / (phase + ".status.json")).unlink()
    elif fault == "native":
        write(evidence / (phase + ".status.json"),
              {"completed": True, "returncode": 1, "timed_out": False})
    elif fault == "stderr":
        _synthetic_readback(evidence, phase, "stderr", phase + ".command.stderr", b"error")
    elif fault == "readback":
        (evidence / (phase + "-readback-inventory.status.json")).unlink()
    else:
        value = {"highest_generation": 7, "withdrawn": True}
        if fault == "zero":
            value["highest_generation"] = 0
        elif fault == "bool":
            value["highest_generation"] = True
        else:
            value["withdrawn"] = False
        _synthetic_readback(evidence, phase, "inventory", phase + ".json",
                            json.dumps(value).encode())
    with pytest.raises((commands.Refused, FileNotFoundError)):
        commands.compile_phase(bindings, "reload", evidence)
    with pytest.raises((commands.Refused, FileNotFoundError)):
        commands.check_phase_receipt(bindings, phase, evidence)


@pytest.mark.parametrize("predecessor", ["checker-verify", "parents"])
def test_pre_reload_requires_predecessor_receipt(consumer_world, predecessor):
    record, evidence = consumer_world
    (evidence / (predecessor + ".status.json")).unlink()
    with pytest.raises((commands.Refused, FileNotFoundError)):
        commands.compile_phase(
            commands.Bindings.from_dict(record), "pre-reload-inventory", evidence
        )


def test_pre_reload_inventory_contract_and_maintain_command(consumer_world):
    record, evidence = consumer_world
    bindings = commands.Bindings.from_dict(record)
    phase = "pre-reload-inventory"
    assert commands.PHASES[phase].checks == frozenset({
        "controller_verified", "launch_verified", "parents_checked", "installed_checker_verified"
    })
    script = commands.compile_phase(bindings, phase, evidence)
    assert b'"${STORE[@]}" maintain' in script
    assert b'inherit_maintenance' in script and b'generation_floor >= 1' in script
    assert b'< /dev/null > "$R/pre-reload-inventory.json"' in script
    assert b' reload ' in commands.compile_phase(bindings, "reload", evidence)


def test_all_names_and_readbacks_share_the_bound_namespace(consumer_world):
    record, _ = consumer_world
    bindings = commands.Bindings.from_dict(record)
    names = {commands.remote_name(bindings, phase, "a" * 64) for phase in commands.PHASES}
    assert len(names) == 22 and all(name.startswith(record["namespace"] + "-") for name in names)
    for phase in ("controller-verify", "launch-verify"):
        path, _, _, _ = commands.readback_spec(bindings, phase, "verification", "a" * 64)
        assert record["namespace"] in path


def test_generated_readiness_bash_syntax_only(consumer_world):
    record, evidence = consumer_world
    bindings = commands.Bindings.from_dict(record)
    for phase in (
        "d2-preserve",
        "d2-verify",
        "controller-verify",
        "launch-verify",
        "checker-verify",
        "parents",
        "pre-reload-inventory",
        "reload",
        "reload-check",
    ):
        raw = commands.compile_phase(bindings, phase, evidence)
        checked = subprocess.run([git_bash(), "-n"], input=raw, capture_output=True, check=False)
        assert checked.returncode == 0 and checked.stdout == checked.stderr == b""


def test_actual_capture_preserves_nonzero_and_closed_stdin(tmp_path):
    child = tmp_path / "finite_child.py"
    child.write_text(
        'import sys\nassert sys.stdin.buffer.read()==b""\n'
        'sys.stdout.buffer.write(b"finite\\n")\nraise SystemExit(23)\n',
        encoding="utf-8",
    )
    result, out, err = session.capture(
        "finite", tmp_path, [sys.executable, "-I", "-B", str(child)], 30
    )
    assert result == {"completed": True, "returncode": 23, "timed_out": False}
    assert out == b"finite\n" and err == b"" and not commands.completed_zero(result)


RELATIVE = "scripts/ops/source_review_entry.py"


@pytest.mark.parametrize("argv", [
    [sys.executable, "-I", "-B", RELATIVE, "--help"],
    ["python", RELATIVE],
    ["python", "C:" + RELATIVE],  # A drive without a root still means the child's folder.
    ["/usr/bin/python3.11", "-IB", RELATIVE],
    [r"C:\Tools\PYTHONW.EXE", "-X", "utf8", RELATIVE],
    ["python3", "-ISBEu", "-Wignore", RELATIVE],
    ["python3", "-IBW", "ignore", RELATIVE],
    ["py", "-3.11", RELATIVE],
    ["python", "--check-hash-based-pycs", "never", "--", RELATIVE],
    [Path("python"), Path(RELATIVE)],
])
def test_capture_refuses_a_relative_python_script_before_any_file(tmp_path, argv):
    def unexpected(*_args, **_kwargs):
        pytest.fail("the child was started")

    with pytest.raises(commands.Refused, match=r"^relative-entry-script: "):
        session.capture("entry", tmp_path, argv, 30, run=unexpected)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("argv", [
    "python " + RELATIVE, b"python " + RELATIVE.encode(), Path("python"),
    iter(["python", RELATIVE]),
], ids=["text", "bytes", "path", "iterator"])
def test_capture_refuses_an_argv_that_is_not_a_list_or_tuple_before_any_file(tmp_path, argv):
    def unexpected(*_args, **_kwargs):
        pytest.fail("the child was started")

    with pytest.raises(commands.Refused, match=r"^argv-not-a-sequence: "):
        session.capture("entry", tmp_path, argv, 30, run=unexpected)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("argv", [
    # Later words belong to the script, which judges them itself.
    [sys.executable, "-I", "-B", str(Path(__file__).resolve()), RELATIVE, "--work", "relative"],
    # A value of an option is not the script.
    ["python", "-W", "ignore", "--check-hash-based-pycs", "never", str(Path(__file__).resolve())],
    # No script: a program text, a module or standard input.
    ["python", "-c", "pass", RELATIVE],
    ["python", "-Icpass", RELATIVE],
    ["python", "-X", "utf8", "-m", "module", RELATIVE],
    ["python", "-B", "-", RELATIVE],
    ["python", "--", "-", RELATIVE],
    ["python", "--version"],
    # Another program, found on PATH or not, whatever its arguments say.
    ["pytest", RELATIVE],
    ["git", "-C", "relative", "status"],
    [session.SSH, "-T", "fixture@192.0.2.1", "/usr/bin/python3 -I -S -B " + RELATIVE],
])
def test_capture_judges_only_a_python_entry_script(tmp_path, argv):
    seen = []

    def child(actual, **options):
        seen.append((actual, options["cwd"]))
        return subprocess.CompletedProcess(actual, 0)

    session.capture("child", tmp_path, argv, 30, run=child)
    assert seen == [(argv, tmp_path.parent)]


def test_capture_accepts_one_phase_a_readback_and_the_host_query(tmp_path):
    """Samples of the SSH, SCP and PowerShell shapes that its callers send, not every command."""
    from scripts import m8_vm_usage

    evidence = tmp_path / "evidence"
    evidence.mkdir()
    package, manifest, _, bindings = build(tmp_path, binding_record(), "d2-preserve", evidence)
    target, alias = "fixture@192.0.2.1", "fixture"
    fixed = [
        *session.transport_commands(package, manifest, bindings, target, alias, "d2-preserve"),
        session.readback_argv(bindings, "d2-verify", "record", manifest, target, alias),
        m8_vm_usage.powershell_argv(),
    ]
    assert sum("python3 -I -S -B" in argv[-1] for argv in fixed) == 2
    seen = []

    def child(actual, **_options):
        seen.append(actual)
        return subprocess.CompletedProcess(actual, 0)

    for index, argv in enumerate(fixed):
        session.capture(f"fixed-{index}", evidence, argv, 30, run=child)
    assert seen == fixed


@pytest.mark.parametrize(("code", "diagnostic"), [(1, b""), (0, b"synthetic warning\n")])
def test_failed_transport_preflight_never_requests_mkdir_or_copy(tmp_path, code, diagnostic):
    record = binding_record()
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    package, manifest, pins, bindings = build(tmp_path, record, "d2-preserve", evidence)
    captures = tmp_path / "captures"
    captures.mkdir()
    target, alias = "fixture@192.0.2.1", "fixture"
    grant = tmp_path / "grant.json"
    write(
        grant,
        {
            "schema_version": 1,
            "phase": "d2-preserve",
            "package_manifest": manifest,
            "operator_revision": commands.operator_revision(),
            "controller_commit": bindings.controller_commit,
            "bindings_sha256": pins["bindings_sha256"],
            "boot": bindings.values["EXPECTED_BOOT"],
            "target_sha256": commands.sha((target + "\0" + alias).encode()),
            "checks": dict.fromkeys(commands.COMMON_CHECKS, True),
        },
    )
    seen = []

    def preflight_child(argv, **kwargs):
        assert kwargs["stdin"] is subprocess.DEVNULL and kwargs["shell"] is False
        seen.append(argv)
        child = f"import sys; sys.stderr.buffer.write({diagnostic!r}); sys.exit({code})"
        return subprocess.run([sys.executable, "-I", "-S", "-B", "-c", child], **kwargs)

    with pytest.raises(session.StagingPreflightRefused) as refused:
        session.one_phase(
            package,
            manifest,
            commands.operator_revision(),
            evidence,
            grant,
            captures,
            target,
            alias,
            commands.sha(grant.read_bytes()),
            run=preflight_child,
        )
    # No report line: an exit 1 alone or a zero exit with stderr is not a positive reason.
    assert refused.value.reason == "staging-preflight-refused unknown"
    assert (captures / "d2-preserve-preflight.stdout").read_bytes() == b""
    assert (captures / "d2-preserve-preflight.stderr").read_bytes() == diagnostic
    assert json.loads((captures / "d2-preserve-preflight.status.json").read_bytes()) == {
        "completed": True, "returncode": code, "timed_out": False,
    }
    assert len(seen) == 1 and "lexists" in seen[0][-1]
    assert commands.remote_name(bindings, "d2-preserve", manifest) in seen[0][-1]
    assert not (evidence / "d2-preserve.status.json").exists()


REFUSED = {"completed": True, "returncode": 1, "timed_out": False}


@pytest.mark.parametrize("reason", session.PREFLIGHT_REASONS)
def test_preflight_reason_names_only_an_exact_report(reason):
    name = "fixture-stage"
    line = f"staging-preflight-refused {name} {reason}\n".encode()
    assert session.preflight_reason(REFUSED, line, b"", name) == reason
    # Any other completion, extra byte, diagnostic or destination is incomplete evidence.
    for status, out, err in (
        (REFUSED, line, b"warning\n"),
        (REFUSED, line + line, b""),
        (REFUSED, line.rstrip(b"\n"), b""),
        (REFUSED, b"motd\n" + line, b""),
        (REFUSED, f"staging-preflight-refused {reason}\n".encode(), b""),
        (REFUSED, f"staging-preflight-refused other-stage {reason}\n".encode(), b""),
        (REFUSED, f"staging-preflight-refused {name} other\n".encode(), b""),
        ({**REFUSED, "returncode": 255}, line, b""),
        ({**REFUSED, "returncode": 0}, line, b""),
        ({**REFUSED, "returncode": 1.0}, line, b""),
        ({**REFUSED, "returncode": True}, line, b""),
        ({"completed": 1, "returncode": 1, "timed_out": 0}, line, b""),
        ({**REFUSED, "extra": None}, line, b""),
        ({"completed": False, "returncode": None, "timed_out": True}, line, b""),
        (None, line, b""),
        (REFUSED, b"", b""),
    ):
        assert session.preflight_reason(status, out, err, name) == "unknown", (status, out)
    with pytest.raises(commands.Refused):
        session.StagingPreflightRefused("other")


@pytest.mark.parametrize("reason", [*session.PREFLIGHT_REASONS, None])
def test_stage_stops_at_a_refused_preflight_with_its_reason(tmp_path, reason):
    """The shared staging step used by one_phase and the metadata session."""
    calls = []
    line = (b"" if reason is None
            else f"staging-preflight-refused fixture-stage {reason}\n".encode())

    def guest(argv, **kwargs):
        calls.append(argv)
        kwargs["stdout"].write(line)
        return subprocess.CompletedProcess(argv, 1)

    package, captures = tmp_path / "package", tmp_path / "captures"
    package.mkdir()
    captures.mkdir()
    for leaf in ("MANIFEST.sha256", "phase.sh", "bindings.json", "SOURCE-PINS.json"):
        (package / leaf).write_bytes(b"fixture")
    sequence = session.staging_commands(package, "a" * 64, "fixture-stage", "fixture@192.0.2.1",
                                        "fixture")
    with pytest.raises(session.StagingPreflightRefused) as refused:
        session.stage("fixture", captures, sequence, "fixture-stage", run=guest)
    assert refused.value.reason == "staging-preflight-refused " + (reason or "unknown")
    assert str(refused.value) == refused.value.reason
    assert calls == [sequence[0]]
    assert sorted(path.name for path in captures.iterdir()) == [
        "fixture-preflight.status.json", "fixture-preflight.stderr", "fixture-preflight.stdout",
    ]


PREFLIGHT_CASES = ["clean", "destination-exists", "home-not-canonical", "home-or-ancestor-unsafe",
                   "first-of-two", "unknown"]


def _expected_reason(case):
    # An unsafe home that also holds the destination reports the earlier check.
    return "home-or-ancestor-unsafe" if case == "first-of-two" else case


def _preflight_home(parent, case, name):
    """A disposable home for one case, beside the runner's own ancestry."""
    home = parent / "home"
    home.mkdir(mode=0o700)
    given = home
    if case in ("destination-exists", "first-of-two"):
        (home / name).symlink_to(parent / "absent")
    if case == "home-not-canonical":
        given = parent / "alias"
        given.symlink_to(home)
    elif case in ("home-or-ancestor-unsafe", "first-of-two"):
        home.chmod(0o770)
    elif case == "unknown":
        given = parent / "absent"  # resolve(strict=True) raises: stderr only
    return home, given


@pytest.mark.skipif(sys.platform != "linux", reason="executes the guest preflight under Linux")
@pytest.mark.parametrize("case", PREFLIGHT_CASES)
def test_emitted_preflight_reports_its_first_failed_check(tmp_path, case):
    """The exact emitted remote command, under a POSIX shell, as sshd runs it."""
    assert os.geteuid() != 0, "a root runner cannot observe the operator's own home checks"
    name = "fixture-stage"
    for leaf in ("MANIFEST.sha256", "phase.sh", "bindings.json", "SOURCE-PINS.json"):
        (tmp_path / leaf).write_bytes(b"fixture")
    preflight = session.staging_commands(tmp_path, "a" * 64, name, "fixture@192.0.2.1",
                                         "fixture")[0][-1]
    # pytest's base temporary directory is under the world-writable /tmp; a
    # clean home needs an ancestry the preflight accepts, so use the runner's.
    parent = Path(tempfile.mkdtemp(dir=Path.home()))
    try:
        _, given = _preflight_home(parent, case, name)
        child = subprocess.run(["/bin/sh", "-c", preflight], env={"HOME": str(given),
                               "PATH": "/usr/bin:/bin"}, stdin=subprocess.DEVNULL,
                               capture_output=True, check=False)
    finally:
        shutil.rmtree(parent)
    status = {"completed": True, "returncode": child.returncode, "timed_out": False}
    if case == "clean":
        assert (child.returncode, child.stdout, child.stderr) == (0, b"", b"")
    elif case == "unknown":
        assert child.returncode == 1 and child.stdout == b"" and child.stderr
        assert session.preflight_reason(status, child.stdout, child.stderr, name) == "unknown"
    else:
        reason = _expected_reason(case)
        assert (child.returncode, child.stdout, child.stderr) == (
            1, f"staging-preflight-refused {name} {reason}\n".encode(), b"")
        assert session.preflight_reason(status, child.stdout, child.stderr, name) == reason


@pytest.mark.skipif(sys.platform != "linux", reason="executes the guest preflight under Linux")
@pytest.mark.parametrize("case", PREFLIGHT_CASES)
def test_actual_preflight_reason_reaches_the_operator(tmp_path, case):
    """Run the emitted preflight string, unmodified, through the isolated real entry."""
    assert os.geteuid() != 0, "a root runner cannot observe the operator's own home checks"
    record = binding_record()
    phase = "d2-preserve"
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    package, manifest, pins, bindings = build(tmp_path, record, phase, evidence)
    target, alias = "fixture@127.0.0.1", "offline-fixture"
    revision = commands.operator_revision()
    grant = tmp_path / "grant.json"
    write(grant, {
        "schema_version": 1, "phase": phase, "package_manifest": manifest,
        "operator_revision": revision, "controller_commit": bindings.controller_commit,
        "bindings_sha256": pins["bindings_sha256"], "boot": bindings.values["EXPECTED_BOOT"],
        "target_sha256": commands.sha((target + "\0" + alias).encode()),
        "checks": dict.fromkeys(commands.COMMON_CHECKS | commands.PHASES[phase].checks, True),
    })
    # pytest's base temporary directory is under the world-writable /tmp; a
    # clean home needs an ancestry the preflight accepts, so use the runner's.
    parent = Path(tempfile.mkdtemp(dir=Path.home()))
    try:
        name = commands.remote_name(bindings, phase, manifest)
        home, given = _preflight_home(parent, case, name)
        launcher = """
import runpy, subprocess, sys
from pathlib import Path

calls, home, entry, *args = sys.argv[1:]
real_run = subprocess.run
def fake_transport(argv, **kwargs):
    program = Path(argv[0]).stem
    if program not in ('ssh', 'scp'):
        return real_run(argv, **kwargs)
    kind = 'preflight' if 'staging-preflight-refused' in argv[-1] else program
    with Path(calls).open('a', encoding='utf-8') as stream:
        stream.write(kind + '\\n')
    if kind == 'preflight':
        # The exact emitted remote command, under a POSIX shell, as sshd runs it.
        env = {'HOME': home, 'PATH': '/usr/bin:/bin'}
        return real_run(['/bin/sh', '-c', argv[-1]], env=env, **kwargs)
    return subprocess.CompletedProcess(argv, 0)

subprocess.run = fake_transport
sys.argv = [entry, *args]
runpy.run_path(entry, run_name='__main__')
"""
        captures = tmp_path / "captures"
        captures.mkdir()
        calls = tmp_path / "transport.txt"
        child = subprocess.run(
            [sys.executable, "-I", "-B", "-c", launcher, str(calls), str(given),
             str(Path(session.__file__)), "transport", "--package", str(package),
             "--manifest", manifest, "--evidence", str(evidence), "--operator-revision",
             revision, "--captures", str(captures), "--target", target, "--alias", alias,
             "--grant", str(grant), "--grant-sha256", commands.sha(grant.read_bytes())],
            stdin=subprocess.DEVNULL, capture_output=True, check=False,
        )
        observed = calls.read_text(encoding="utf-8").splitlines()
        preflight = [(captures / (phase + "-preflight" + leaf)).read_bytes()
                     for leaf in (".status.json", ".stdout", ".stderr")]
        if case == "clean":
            assert child.returncode == 0 and child.stderr == b"", child.stderr
            assert json.loads(child.stdout) == {
                "completed": True, "returncode": 0, "timed_out": False}
            assert observed == ["preflight", "ssh", "scp", "ssh"]
            assert json.loads(preflight[0]) == {
                "completed": True, "returncode": 0, "timed_out": False}
            assert preflight[1:] == [b"", b""]
            return
        reason = _expected_reason(case)
        assert child.returncode == 1 and child.stdout == b""
        # The operator sees only the fixed reason, never the destination or a path.
        assert child.stderr.splitlines() == [b"staging-preflight-refused " + reason.encode()]
        assert observed == ["preflight"]  # no mkdir, copy or execution follows
        assert json.loads(preflight[0]) == REFUSED
        if case == "unknown":
            assert preflight[1] == b"" and b"FileNotFoundError" in preflight[2]
        else:
            assert preflight[1:] == [
                f"staging-preflight-refused {name} {reason}\n".encode(), b""]
        assert not (evidence / (phase + ".status.json")).exists()
        assert not (home / name).is_dir()
    finally:
        shutil.rmtree(parent)


def test_cleanup_stays_compilable_without_post_activation_pins(tmp_path):
    record = binding_record()
    record["values"].update(FLOOR="5", GENERATION="6")
    first = commands.compile_phase(commands.Bindings.from_dict(record), "withdraw-after", tmp_path)
    changed = copy.deepcopy(record)
    changed["values"].update(
        Q="sha256:" + "a" * 64,
        QUAL_RAW_SHA256="b" * 64,
        SEALED_SHA256="c" * 64,
        CANDIDATE_SHA256="d" * 64,
    )
    assert (
        commands.compile_phase(commands.Bindings.from_dict(changed), "withdraw-after", tmp_path)
        == first
    )
    assert b'--expected-floor "$GENERATION"' in first


@pytest.mark.parametrize("native_code", [0, 1])
def test_real_cli_exit_matches_retained_native_status(tmp_path, native_code):
    """Actual CLI/process boundary; fake SSH does not claim to execute Bash."""
    evidence, captures = tmp_path / "evidence", tmp_path / "captures"
    evidence.mkdir()
    captures.mkdir()
    package, manifest, pins, bindings = build(
        tmp_path,
        binding_record(),
        "d2-preserve",
        evidence,
    )
    target, alias = "fixture@192.0.2.1", "fixture"
    grant = tmp_path / "grant.json"
    write(
        grant,
        {
            "schema_version": 1,
            "phase": "d2-preserve",
            "package_manifest": manifest,
            "operator_revision": commands.operator_revision(),
            "controller_commit": bindings.controller_commit,
            "bindings_sha256": pins["bindings_sha256"],
            "boot": bindings.values["EXPECTED_BOOT"],
            "target_sha256": commands.sha((target + "\0" + alias).encode()),
            "checks": dict.fromkeys(commands.COMMON_CHECKS, True),
        },
    )
    fake = tmp_path / "fake_ssh.py"
    fake.write_text(
        """import json,sys
from pathlib import Path
argv=json.loads(sys.argv[1])
assert sys.stdin.buffer.read()==b""
with Path(sys.argv[2]).open("a",encoding="utf-8") as stream:
    stream.write(json.dumps(argv)+"\\n")
if "/bin/bash phase.sh" in argv[-1]:
    sys.stdout.buffer.write(b"g11-boot-d2-records-preserved\\n")
    raise SystemExit(int(sys.argv[3]))
""",
        encoding="utf-8",
    )
    harness = tmp_path / "isolated_entry.py"
    harness.write_text(
        """import json,runpy,subprocess,sys
from pathlib import Path
root,fake,log,code=sys.argv[1:5]
entry=Path(root)/"scripts/ops/claude_read_session.py"
original=subprocess.run
def process_boundary(argv,**kwargs):
    assert argv[0].endswith(("ssh","ssh.exe","scp","scp.exe"))
    return original([sys.executable,"-I","-B",fake,json.dumps(argv),log,code],**kwargs)
subprocess.run=process_boundary
sys.argv=[str(entry),*sys.argv[5:]]
runpy.run_path(str(entry),run_name="__main__")
""",
        encoding="utf-8",
    )
    log = tmp_path / "argv.jsonl"
    child = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            str(harness),
            str(commands.ROOT),
            str(fake),
            str(log),
            str(native_code),
            "transport",
            "--package",
            str(package),
            "--manifest",
            manifest,
            "--operator-revision",
            commands.operator_revision(),
            "--evidence",
            str(evidence),
            "--captures",
            str(captures),
            "--grant",
            str(grant),
            "--grant-sha256",
            commands.sha(grant.read_bytes()),
            "--target",
            target,
            "--alias",
            alias,
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    expected = {"completed": True, "returncode": native_code, "timed_out": False}
    assert child.returncode == native_code and child.stderr == b""
    assert json.loads(child.stdout) == expected
    assert json.loads((evidence / "d2-preserve.status.json").read_bytes()) == expected
    assert len(log.read_text(encoding="utf-8").splitlines()) == 4


@pytest.mark.parametrize("phase", ["controller-verify", "launch-verify"])
def test_actual_verifier_marker_statement_matches_phase_contract(tmp_path, phase):
    """Execute the emitted marker statement only, not the verifier/helper."""
    bindings = commands.Bindings.from_dict(binding_record())
    marker = commands._verification_body(bindings.expanded(), phase).splitlines()[-1]
    path = tmp_path / "marker.sh"
    path.write_bytes((marker + "\n").encode())
    child = subprocess.run(
        [git_bash(), str(path)], stdin=subprocess.DEVNULL, capture_output=True, check=False
    )
    assert child.returncode == 0 and child.stderr == b""
    assert child.stdout == commands.PHASES[phase].stdout.removeprefix(b"drift-checked\n")


def _prepare_cli(*args):
    return subprocess.run(
        [sys.executable, "-I", "-B", str(Path(session.__file__)), *map(str, args)],
        stdin=subprocess.DEVNULL, capture_output=True, check=False,
    )


@pytest.mark.parametrize(
    "case", ["reviewed", "line-endings", "helper-line-endings", "foreign-origin"],
)
def test_isolated_transport_binds_qualification_source(tmp_path, case):
    root = tmp_path / "reviewed-checkout"
    for directory in ("scripts", "src/constructicon", "docs/plans/handoffs"):
        shutil.copytree(commands.ROOT / directory, root / directory,
                        ignore=shutil.ignore_patterns("__pycache__"))
    revision = commands.operator_revision()
    record = binding_record()
    phase = "d2-preserve"
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    package, manifest, pins, bindings = build(tmp_path, record, phase, evidence)
    target, alias = "fixture@127.0.0.1", "offline-fixture"
    grant = tmp_path / "grant.json"
    write(grant, {
        "schema_version": 1, "phase": phase, "package_manifest": manifest,
        "operator_revision": revision, "controller_commit": bindings.controller_commit,
        "bindings_sha256": pins["bindings_sha256"], "boot": bindings.values["EXPECTED_BOOT"],
        "target_sha256": commands.sha((target + "\0" + alias).encode()),
        "checks": dict.fromkeys(commands.COMMON_CHECKS | commands.PHASES[phase].checks, True),
    })
    entry = root / "scripts/ops/claude_read_session.py"
    launcher = """
import importlib.util, runpy, subprocess, sys
from pathlib import Path

calls, entry, foreign, *args = sys.argv[1:]
if foreign:
    sys.path.insert(0, str(Path(entry).parents[2] / 'src'))
    name = 'constructicon.substrate.executors.claude_lane'
    spec = importlib.util.spec_from_file_location(name, foreign)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)

real_run = subprocess.run
def fake_transport(argv, **kwargs):
    program = Path(argv[0]).stem
    if program not in ('ssh', 'scp'):
        return real_run(argv, **kwargs)
    with Path(calls).open('a', encoding='utf-8') as stream:
        stream.write(program + '\\n')
    return subprocess.CompletedProcess(argv, 0)

subprocess.run = fake_transport
sys.argv = [entry, *args]
runpy.run_path(entry, run_name='__main__')
"""

    source = root / "src/constructicon/substrate/executors/claude_lane.py"
    if case == "helper-line-endings":
        source = source.with_name("codex_lane.py")
    reviewed = source.read_bytes()
    foreign_source = ""
    if case in ("line-endings", "helper-line-endings"):
        lf = reviewed.replace(b"\r\n", b"\n")
        drifted = lf.replace(b"\n", b"\r\n") if lf == reviewed else lf
        assert reviewed != drifted and reviewed.splitlines() == drifted.splitlines()
        source.write_bytes(drifted)
    elif case == "foreign-origin":
        foreign = tmp_path / "foreign" / source.name
        foreign.parent.mkdir()
        foreign.write_bytes(reviewed)
        foreign_source = str(foreign)

    captures = tmp_path / "captures"
    captures.mkdir()
    calls = captures / "transport.txt"
    child = subprocess.run(
        [sys.executable, "-I", "-B", "-c", launcher, str(calls), str(entry),
         foreign_source, "transport", "--package", str(package), "--manifest", manifest,
         "--evidence", str(evidence), "--operator-revision", revision, "--captures", str(captures),
         "--target", target, "--alias", alias, "--grant", str(grant), "--grant-sha256",
         commands.sha(grant.read_bytes())],
        stdin=subprocess.DEVNULL, capture_output=True, check=False,
    )
    if case == "reviewed":
        assert child.returncode == 0 and child.stderr == b""
        assert json.loads(child.stdout) == {"completed": True, "returncode": 0, "timed_out": False}
        assert calls.read_text(encoding="utf-8").splitlines() == ["ssh", "ssh", "scp", "ssh"]
    else:
        assert not calls.exists()
        assert child.returncode == 1 and child.stdout == b""
        reason = (b"qualification-source-origin-mismatch" if case == "foreign-origin"
                  else b"Claude READ operator step refused")
        assert child.stderr.splitlines() == [reason]
        assert not list(captures.iterdir())


def _installation(record):
    return {
        "schema_version": 2,
        "controller_commit": record["controller_commit"],
        "controller_workspace": record["controller_workspace"],
        "launch_workspace": record["launch_workspace"],
        "mode": record["mode"],
        "pins": record["pins"],
        "operator_home": "/home/fixture",
        "actor": record["values"]["ACTOR"],
    }


def test_prepare_owner_approval_real_cli_emits_canonical_bytes_and_refuses_overwrite(tmp_path):
    controller = binding_record()["controller_commit"]
    decision = "https://github.com/sushiHex/constructicon/issues/77#issuecomment-1"
    output = tmp_path / "owner-approval.json"
    args = ("prepare-owner-approval", "--controller", controller,
            "--owner-decision", decision, "--out", output,
            "--operator-revision", commands.operator_revision())
    child = _prepare_cli(*args)
    assert child.returncode == 0 and child.stderr == b""
    raw = output.read_bytes()
    assert raw == session.json_bytes({
        "schema": 1, "owner_decision": decision, "procedure_sha256": commands.DOC_SHA,
        "source_c": controller, "acceptance": commands.ACCEPTANCE,
    })
    assert json.loads(child.stdout) == {"owner_approval_sha256": commands.sha(raw)}
    assert {p.name for p in tmp_path.iterdir()} == {"owner-approval.json"}
    repeated = _prepare_cli(*args)
    assert repeated.returncode != 0 and repeated.stdout == b""
    assert output.read_bytes() == raw


@pytest.mark.parametrize(("option", "value"), [
    ("--controller", "a" * 39),
    ("--controller", "UNREVIEWED"),
    ("--owner-decision", "https://github.com/sushiHex/constructicon/issues/40#issuecomment-1"),
    ("--owner-decision", "https://github.com/sushiHex/constructicon/issues/77#issuecomment-1\n"),
    ("--operator-revision", "0" * 64),
])
def test_prepare_owner_approval_real_cli_refuses_invalid_input_before_writing(
    tmp_path, option, value,
):
    output = tmp_path / "owner-approval.json"
    args = ["prepare-owner-approval", "--controller", binding_record()["controller_commit"],
            "--owner-decision", "https://github.com/sushiHex/constructicon/issues/77#issuecomment-1",
            "--out", str(output), "--operator-revision", commands.operator_revision()]
    args[args.index(option) + 1] = value
    child = _prepare_cli(*args)
    assert child.returncode != 0 and child.stdout == b"" and not output.exists()


def test_prepare_bindings_real_cli_derives_fresh_paths_and_never_overwrites(tmp_path):
    old = binding_record()
    old["values"].update(R="/home/fixture/m8-claude-first-read-wrong",
                         RUN="/var/lib/m8-cr-run-wrong", Q="sha256:" + "a" * 64)
    facts = tmp_path / "installation.json"
    write(facts, _installation(old))
    output = tmp_path / "prepared.json"
    args = ("prepare-bindings", "--installation", facts, "--namespace", "new-session",
            "--boot", old["values"]["EXPECTED_BOOT"], "--out", output,
            "--operator-revision", commands.operator_revision())
    child = _prepare_cli(*args)
    assert child.returncode == 0 and child.stderr == b""
    assert json.loads(child.stdout) == {"bindings_sha256": commands.sha(output.read_bytes())}
    result = json.loads(output.read_bytes())
    assert result["values"]["R"] == "/home/fixture/m8-claude-first-read-new-session"
    for key, prefix in (("RUN", "run"), ("AUTH", "auth"), ("ACQ", "acq")):
        assert result["values"][key] == "/var/lib/m8-cr-" + prefix + "-new-session"
    assert result["values"]["QUAL"] == result["values"]["RUN"] + "/qualify.json"
    assert all(result["values"][key] == "UNREVIEWED" for key in commands.LATE)
    before = output.read_bytes()
    repeated = _prepare_cli(*args)
    assert repeated.returncode != 0 and repeated.stdout == b""
    assert output.read_bytes() == before


@pytest.mark.parametrize("extra", ["values", "namespace", "R", "Q"])
def test_prepare_bindings_refuses_prior_session_state(tmp_path, extra):
    facts = _installation(binding_record())
    facts[extra] = binding_record().get(extra, "old-session")
    source, output = tmp_path / "facts.json", tmp_path / "out.json"
    write(source, facts)
    result = _prepare_cli("prepare-bindings", "--installation", source,
                          "--namespace", "new-session", "--out", output,
                          "--operator-revision", commands.operator_revision())
    assert result.returncode != 0 and result.stdout == b"" and not output.exists()


@pytest.mark.parametrize(
    "phase", ["qualify-check", "inventory", "publish", "mint", "candidate-pins"]
)
def test_prepare_late_refuses_missing_checked_phase_and_never_fabricates_approval(tmp_path, phase):
    source = tmp_path / "bindings.json"
    write(source, binding_record())
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    output = tmp_path / "out.json"
    child = _prepare_cli("prepare-late", "--phase", phase, "--bindings", source,
                         "--evidence", evidence, "--out", output,
                         "--operator-revision", commands.operator_revision())
    assert child.returncode != 0 and child.stdout == b"" and not output.exists()
    assert not (evidence / "owner-approval.json").exists()


def _synthetic_readback(evidence, phase, part, filename, raw):
    (evidence / filename).write_bytes(raw)
    name = phase + "-readback-" + part
    write(evidence / (name + ".status.json"),
          {"completed": True, "returncode": 0, "timed_out": False})
    (evidence / (name + ".stderr")).write_bytes(b"")
    write(evidence / (name + "-context.json"),
          {"request": json.loads((evidence / (phase + "-context.json")).read_bytes()),
           "part": part, "sha256": commands.sha(raw)})


def test_prepare_inventory_real_cli_accepts_checked_receipt_and_rejects_mismatch(
    tmp_path, consumer_world,
):
    record, evidence = consumer_world
    package, manifest, pins, bindings = build(tmp_path, record, "inventory", evidence)
    synthetic_receipt(evidence, package, manifest, pins, bindings)
    _synthetic_readback(evidence, "inventory", "stderr", "inventory.command.stderr", b"")
    _synthetic_readback(evidence, "inventory", "inventory", "inventory.json",
                        b'{"highest_generation": 7, "withdrawn": true}\n')
    source = tmp_path / "inventory-input.json"
    write(source, record)
    out = tmp_path / "inventory-prepared.json"
    args = ("prepare-late", "--phase", "inventory", "--bindings", source,
            "--evidence", evidence, "--out", out, "--operator-revision",
            commands.operator_revision())
    child = _prepare_cli(*args)
    assert child.returncode == 0 and child.stderr == b""
    assert json.loads(child.stdout) == {"bindings_sha256": commands.sha(out.read_bytes())}
    values = json.loads(out.read_bytes())["values"]
    assert (values["FLOOR"], values["GENERATION"]) == ("7", "8")
    context = evidence / "inventory-readback-inventory-context.json"
    damaged = json.loads(context.read_bytes())
    damaged["part"] = "stderr"
    write(context, damaged)
    refused_out = tmp_path / "refused.json"
    refused = _prepare_cli(*args[:args.index(out)], refused_out, *args[args.index(out) + 1:])
    assert refused.returncode != 0 and refused.stdout == b"" and not refused_out.exists()


def test_prepare_offline_unknown_boot_and_socket_bound(tmp_path):
    facts = tmp_path / "facts.json"
    write(facts, _installation(binding_record()))
    out = tmp_path / "unmeasured.json"
    common = ("--installation", facts, "--operator-revision", commands.operator_revision())
    made = _prepare_cli("prepare-bindings", *common, "--namespace", "short", "--out", out)
    assert made.returncode == 0
    assert json.loads(out.read_bytes())["values"]["EXPECTED_BOOT"] == "UNREVIEWED"
    compile_result = _prepare_cli("compile", "--phase", "d2-preserve", "--bindings", out,
                                  "--evidence", tmp_path, "--out", tmp_path / "package",
                                  "--operator-revision", commands.operator_revision())
    assert compile_result.returncode != 0 and not (tmp_path / "package").exists()
    edge = tmp_path / "edge.json"
    result = _prepare_cli("prepare-bindings", *common, "--namespace", "a" * 30,
                          "--out", edge)
    assert result.returncode == 0 and edge.is_file()
    too_long = tmp_path / "too-long.json"
    result = _prepare_cli("prepare-bindings", *common, "--namespace", "a" * 31,
                          "--out", too_long)
    assert result.returncode != 0 and not too_long.exists()
    malformed = tmp_path / "malformed.json"
    result = _prepare_cli("prepare-bindings", *common, "--namespace", "short",
                          "--boot", "not-a-uuid", "--out", malformed)
    assert result.returncode != 0 and not malformed.exists()


def test_prepare_cleanup_uses_canonical_path_and_refuses_overwrite(tmp_path):
    record = binding_record()
    record["values"].update(FLOOR="7", GENERATION="8")
    source = tmp_path / "bindings.json"
    write(source, record)
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    args = ("prepare-cleanup", "--bindings", source, "--evidence", evidence,
            "--operator-revision", commands.operator_revision())
    child = _prepare_cli(*args)
    assert child.returncode == 0 and child.stderr == b""
    result = json.loads(child.stdout)
    assert result["phase"] == "withdraw-after"
    package = evidence / "cleanup-package"
    commands.package_checked(package, result["package_manifest"], commands.operator_revision())
    before = {p.name: p.read_bytes() for p in package.iterdir()}
    repeated = _prepare_cli(*args)
    assert repeated.returncode != 0 and repeated.stdout == b""
    assert {p.name: p.read_bytes() for p in package.iterdir()} == before
