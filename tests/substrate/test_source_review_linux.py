"""Real store lock, installed child and process loss on a disposable Linux host."""

import hashlib
import json
import os
import signal
import subprocess
from pathlib import Path

import pytest
from scripts.ci import m8_host_artifacts as artifacts
from scripts.ops import source_review_transfer as transfer
from scripts.ops.claude_read_commands import Refused

from constructicon.api.change_review_source import SourceReviewInput
from constructicon.api.source_review_observation import require_source_review_host
from constructicon.substrate.executors import operator_store as stores
from constructicon.substrate.executors.linux import runtime_digest
from constructicon.substrate.git.review_document import DOCUMENT_NAME, expected_review_objects
from tests.substrate._source_review_linux import linux_fixture
from tests.test_m8_controller_env import stage_locked_controller

MODULE = "constructicon.api.source_review_preparation"
# Stop after durable registration but before the service consumes the input.
CRASH = """
import os, signal
from constructicon.api import source_review_guest as guest
guest.consume_staged = lambda directory: os.kill(os.getpid(), signal.SIGKILL)
"""
DOCUMENT = b"review document/2\nbefore-bytes 1\nafter-bytes 1\n1\n--- AFTER ---\n2"


def check_withdrawal(fixture, original):
    # A second maintain_offline would rewrite the very fact under test.
    fresh = stores._open_offline(fixture.store, fixture.key, 0, "lock not released")
    try:
        stores._require_same_objects(fresh, original)
        assert stores._current_withdrawal(fresh, fixture.key).generation_floor == 1
        assert stores._descriptor_names(fresh) == ("1.json",)
        assert not os.listdir(fresh.store_fd)
    finally:
        stores._close_opened(fresh)


@pytest.fixture(scope="module")
def installation():
    if not os.environ.get("M8_SOURCE_PREPARATION_REQUIRED"):
        pytest.skip("requires the isolated Linux preparation step")
    # The invoking namespace supplies a new, empty /opt. Never install on a host.
    assert Path("/opt").is_mount() and not any(Path("/opt").iterdir())
    controller = Path("/") / artifacts.CONTROLLER
    stage_locked_controller(controller)
    installation = str(runtime_digest(controller))
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    require_source_review_host(expected_boot=boot, expected_installation=installation)
    return boot, installation


@pytest.mark.parametrize("case", ["normal", "wrong-store", "interrupted"])
def test_installed_preparation_and_interruption(installation, case, capfd):
    boot, installation = installation
    request = SourceReviewInput(
        review_commit=expected_review_objects(DOCUMENT)[1],
        document_bytes=len(DOCUMENT), document_sha256=hashlib.sha256(DOCUMENT).hexdigest(),
    )
    with linux_fixture() as f:
        leaf = f.stage / DOCUMENT_NAME
        leaf.write_bytes(DOCUMENT)
        leaf.chmod(0o600)
        os.chown(leaf, *f.service)
        original = stores._open_offline(f.store, f.key, 0, "fixture")
        stores._close_opened(original)
        assert not (original.bundle_path / "active.json").exists()

        def launch(*extra, interrupt=False):
            command = list(artifacts.controller_command())
            if interrupt:
                command[-1] = command[-1].replace(
                    "runpy.run_module", CRASH + "runpy.run_module",
                )
            identity = f.sealed
            if case == "wrong-store":
                with linux_fixture() as other:
                    identity = other.sealed
            return stores.run_under_maintenance(
                f.store, f.key, [
                    *command, MODULE, "--parent", str(f.parent), "--staged", str(f.stage),
                    "--request", request.model_dump_json(),
                    "--identity", identity.model_dump_json(),
                    "--boot", boot, "--installation", installation, *extra,
                ], service=f.service, wait_s=0,
            )

        crash = case == "interrupted"
        result = launch(interrupt=crash)
        check_withdrawal(f, original)
        if case == "wrong-store":
            assert result == 1 and "native store binding is unavailable" in capfd.readouterr().err
            assert leaf.read_bytes() == DOCUMENT and not list(f.parent.iterdir())
            return
        assert result == (-signal.SIGKILL if crash else 0)
        window, = f.parent.iterdir()
        assert window.stat().st_uid == f.service[0]
        registration = (window / "registration").read_bytes()
        if crash:
            assert leaf.read_bytes() == DOCUMENT and not (window / "withdrawn").exists()
            assert launch("--recover-window", window.name) == 0
            check_withdrawal(f, original)
        assert list(f.parent.iterdir()) == [window] and not list(f.stage.iterdir())
        assert (window / "registration").read_bytes() == registration
        assert (window / "withdrawn").read_bytes() == b""
        assert {p.name for p in window.iterdir()} == {
            "git", "registration", "w", "e", "withdrawn",
        }
        assert not list((window / "w").iterdir()) and not list((window / "e").iterdir())
        assert (window / "git/refs/heads/review").read_text().strip() == request.review_commit


@pytest.mark.parametrize("case", [
    "normal", "wrong-store", "wrong-installation", "altered", "trailing", "short",
    "lost-receipt", "wrong-window", "missing-withdrawal", "wrong-boot", "unexpected-run",
    "interrupted",
])
def test_stream_to_installed_maintenance(installation, tmp_path, case, monkeypatch):
    monkeypatch.setattr(artifacts, "SERVICE", "nobody")
    boot, pin = installation
    captures = tmp_path / "captures"
    captures.mkdir(mode=0o700)
    before = b"input that must not appear on argv\n"
    header = b"review document/2\nbefore-bytes %d\nafter-bytes %d\n" % (len(before), 10000)
    prefix = header + before + b"\n--- AFTER ---\n"
    after = b"x" * (65536 - len(prefix))
    document = prefix.replace(b"10000", str(len(after)).encode()) + after
    assert len(document) == 65536
    request = SourceReviewInput(
        review_commit=expected_review_objects(document)[1],
        document_bytes=len(document), document_sha256=hashlib.sha256(document).hexdigest(),
    )
    sent = []

    def local_ssh(argv, **kwargs):
        assert argv[0:2] == [transfer.session.SSH, "-T"]
        assert before.decode() not in " ".join(argv)
        if "input" in kwargs:
            assert kwargs["input"] == document
            sent.append(True)
            kwargs["input"] = {
                "altered": document[:-1] + b"y", "short": document[:-1],
                "trailing": document + b"y",
            }.get(case, document)
        if case == "interrupted" and "input" in kwargs:
            # Interrupt only the service process after the registration is durable.
            cmd = artifacts.controller_command()[-1]
            kill = (
                "import os, signal; "
                "from constructicon.api import source_review_guest as guest; "
                "guest.withdraw_source = lambda c: os.kill(os.getpid(), signal.SIGKILL); "
            )
            child = cmd.replace("runpy.run_module", kill + "runpy.run_module")
            prefix, sep, suffix = argv[-1].rpartition(cmd)
            assert sep
            argv[-1] = prefix + child + suffix
        if case == "unexpected-run" and "--inspect withdrawn" in argv[-1]:
            directory, = f.parent.iterdir()
            (directory / "attempt.json").touch()
        if case == "missing-withdrawal" and "--inspect withdrawn" in argv[-1]:
            (original.bundle_path / "active.json").unlink()
        result = subprocess.run(["/bin/sh", "-c", argv[-1]], **kwargs)
        if case == "wrong-window" and "input" in kwargs:
            assert result.returncode == 0
            path = Path(kwargs["stdout"].name)
            data = json.loads(path.read_bytes())
            data["window"] = "0" * 32
            path.write_bytes((transfer.canonical_json(data) + "\n").encode())
        if case == "lost-receipt" and "input" in kwargs:
            assert result.returncode == 0
            kwargs["stdout"].truncate(0)
        return result

    with linux_fixture() as f:
        original = stores._open_offline(f.store, f.key, 0, "fixture")
        stores._close_opened(original)
        identity = f.sealed
        if case == "wrong-store":
            with linux_fixture() as other:
                identity = other.sealed
        if case == "wrong-boot":
            boot = "00000000-0000-0000-0000-000000000000"
        if case == "wrong-installation":
            pin = "sha256:" + "0" * 64

        def invoke():
            return transfer.transfer_and_withdraw(
                document, request, boot=boot, installation=pin, identity=identity,
                root=str(f.root), target="fixture@192.0.2.1", alias="fixture", captures=captures,
                run=local_ssh,
            )

        if case == "normal":
            window = invoke()
            assert list(f.parent.iterdir()) == [f.parent / window]
        else:
            with pytest.raises(Refused):
                invoke()
        for capture in captures.iterdir():
            assert before not in capture.read_bytes()
        assert not list(f.stage.iterdir())
        if case in ("wrong-store", "wrong-installation", "wrong-boot"):
            assert not sent and not (original.bundle_path / "active.json").exists()
            assert not list(f.parent.iterdir())
            return
        assert sent == [True]
        if case == "missing-withdrawal":
            assert not (original.bundle_path / "active.json").exists()
            assert b"withdrawal is unavailable" in (captures / "withdrawn.stderr").read_bytes()
            return
        check_withdrawal(f, original)
        if case == "interrupted":
            window, = f.parent.iterdir()
            registered = (window / "registration").read_bytes()
            assert not (window / "withdrawn").exists()
            assert stores.run_under_maintenance(
                f.store, f.key, [
                    *artifacts.controller_command(), MODULE, "--parent", str(f.parent),
                    "--request", request.model_dump_json(), "--boot", boot, "--installation", pin,
                    "--identity", f.sealed.model_dump_json(), "--stream",
                    "--recover-window", window.name,
                ], service=f.service, wait_s=0,
            ) == 0
            check_withdrawal(f, original)
            assert list(f.parent.iterdir()) == [window]
            assert (window / "registration").read_bytes() == registered
            assert (window / "withdrawn").read_bytes() == b""
            return
        if case == "unexpected-run":
            err = (captures / "withdrawn.stderr").read_bytes()
            assert b"unexpected source preparation state" in err
            return
        assert (captures / "withdrawn.stdout").read_bytes().endswith(
            f"withdrawn {identity.operator_binding_digest}\n".encode()
        )
        if case in ("normal", "lost-receipt", "wrong-window"):
            directory, = f.parent.iterdir()
            assert directory.stat().st_uid == f.service[0]
            assert (directory / "withdrawn").read_bytes() == b""
            head = directory / "git/refs/heads/review"
            assert head.read_text().strip() == request.review_commit
        else:
            assert not list(f.parent.iterdir())


@pytest.mark.skipif(os.name != "posix", reason="select on a pipe requires POSIX")
def test_stream_deadline_includes_eof():
    from constructicon.api import source_review_preparation as preparation
    from constructicon.core.errors import ContractViolation

    read, write = os.pipe()
    try:
        os.write(write, DOCUMENT)
        with pytest.raises(ContractViolation, match="source transfer timed out"):
            preparation._receive(read, len(DOCUMENT), timeout=0.05)
    finally:
        os.close(write)
        os.close(read)


@pytest.mark.parametrize("lost", [False, True, "prepare", "qualify", "start"])
def test_remote_source_cleanup_after_operator_loss(installation, tmp_path, lost):
    import secrets
    import shutil
    from datetime import UTC, datetime, timedelta

    from scripts.ops.source_review_remote import RemoteWindow

    from constructicon.api.source_review_guest import permit_for_directory
    from constructicon.core.grants import EffectiveGrants
    from constructicon.core.identity import Digest
    from constructicon.substrate.executors import claude_provider as provider
    from constructicon.substrate.executors.claude_host import ClaudeHostSession
    from tests.api.test_source_review_record import selected_record

    boot, pin = installation
    root = Path("/srv") / ("csr" + secrets.token_hex(2))
    request = SourceReviewInput(
        review_commit=expected_review_objects(DOCUMENT)[1],
        document_bytes=len(DOCUMENT), document_sha256=hashlib.sha256(DOCUMENT).hexdigest(),
    )

    def local_ssh(argv, **kwargs):
        # Substitute only SSH and the service account, including its primary GID.
        assert argv[0] == transfer.session.SSH and DOCUMENT.decode() not in argv[-1]
        script = argv[-1].replace("-u m8-service", "-u nobody")
        script = script.replace("import runpy;", (
            "import runpy, pwd; lookup=pwd.getpwnam; "
            "pwd.getpwnam=lambda name:lookup(\"nobody\") if name==\"m8-service\" else lookup(name);"
        ))
        result = subprocess.run(["/bin/sh", "-c", script], **kwargs)
        if lost == "prepare" and "--action prepare " in script and result.returncode == 0:
            kwargs["stdout"].truncate(0)
        if lost is True and "--action place " in script and result.returncode == 0:
            kwargs["stdout"].truncate(0)
        return result

    with linux_fixture() as f:
        host = ClaudeHostSession(root, "unused", f.store, f.key, root, root, root)

        def remote(name):
            directory = tmp_path / name
            directory.mkdir(mode=0o700)
            return RemoteWindow(
                target="fixture@192.0.2.1", alias="fixture", root=str(root), host=host,
                identity=f.sealed, generation=1, boot=boot, installation=pin,
                captures=directory, run=local_ssh,
            )

        root.mkdir(mode=0o750)
        try:
            os.chown(root, 0, f.service[1])
            root.chmod(0o750)
            parent = root / "p"
            parent.mkdir(mode=0o700)
            os.chown(parent, *f.service)
            first = remote("first")
            first.observe(boot, pin, "fixture")
            if lost == "start":
                cleanup = remote("cleanup")
                assert cleanup.cleanup().generation_floor == 1 and cleanup.uncertain
                return
            import asyncio

            envelope = json.dumps({"phase": "prepare", "request": request.model_dump(
                mode="json",
            )}).encode()
            result = asyncio.run(first.command(envelope, staged=DOCUMENT))
            window = (first.captures / "window").read_text()
            directory = parent / window
            if lost == "prepare":
                assert result == b""
            else:
                assert Path(first.register(json.loads(result)["window_id"])) == directory
            if lost in ("prepare", "qualify"):
                assert remote("cleanup").cleanup(window).generation_floor == 1
                assert (directory / "withdrawn").is_file()
                assert not (directory / "intent.json").exists()
                return
            head = directory / "git/refs/heads/review"
            assert head.read_text().strip() == request.review_commit
            socket = provider.AcquisitionPaths(directory / "e", "acq-" + "a" * 32).payload
            assert len(os.fsencode(socket / provider.SOCKET_NAME)) == provider.MAX_SOCKET_PATH_BYTES
            permit = permit_for_directory(
                directory, request, "a" * 64, datetime.now(UTC) + timedelta(hours=1),
                grants=EffectiveGrants.model_validate(selected_record()["grants"]),
                revision=str(Digest("sha256:" + "a" * 64)),
                binding=f.sealed.operator_binding_digest,
            )
            data = permit.model_dump_json().encode()
            expected = hashlib.sha256(data).hexdigest()
            if lost:
                with pytest.raises(Refused):
                    first._permit("place", window, expected, data)
            else:
                first._permit("place", window, expected, data)
            path = root / ("source-permit-" + window)
            assert path.read_bytes() == data
            assert path.stat().st_uid == 0
            assert not (directory / "withdrawn").exists()
            # New supervisor and captures. No state from the old process is needed.
            cleanup = remote("cleanup")
            receipt = cleanup.cleanup(window, expected)
            assert cleanup.uncertain and cleanup.dispatch_unresolved
            assert receipt.generation_floor == 1
            assert not path.exists() and (directory / "withdrawn").is_file()
            assert not (directory / "intent.json").exists()
            with pytest.raises(Refused):
                remote("late")._permit("place", window, expected, data)
            assert not path.exists()
        finally:
            shutil.rmtree(root)


@pytest.mark.parametrize(("fault", "reason"), [
    ("invalid source host", "host"),
    ("source-review-observation-boot", "boot"),
    ("source-review-observation-controller", "controller"),
    ("source store generation mismatch", "generation"),
    ("unexpected retained source reply", "reply-digest"),
    ("private vendor data", "failed"),
])
def test_service_refusal_is_closed_and_names_stage(monkeypatch, fault, reason):
    import sys

    from constructicon.api import source_review_service as service

    args = ["service", "--action", "collect", "--generation", "1"]
    for name in ("root", "boot", "installation", "store-root", "key", "identity"):
        args.extend(["--" + name, "fixture"])
    monkeypatch.setattr(sys, "argv", args)

    def fail(options):
        raise ValueError(fault)

    monkeypatch.setattr(service, "_execute", fail)
    with pytest.raises(SystemExit) as exc:
        service.main()
    assert exc.value.code == "source-review-collect-" + reason
