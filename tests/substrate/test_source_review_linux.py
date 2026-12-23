"""Real store lock, installed child and process loss on a disposable Linux host."""

import asyncio
import hashlib
import json
import os
import secrets
import shutil
import signal
import subprocess
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts.ci import m8_host_artifacts as artifacts
from scripts.ops import source_review_transfer as transfer
from scripts.ops.claude_read_commands import Refused
from scripts.ops.source_review_remote import RemoteWindow

from constructicon.api.change_review_source import SourceReviewInput
from constructicon.api.source_review_guest import permit_for_directory
from constructicon.api.source_review_observation import require_source_review_host
from constructicon.api.source_review_operator import review_pins
from constructicon.core.grants import EffectiveGrants
from constructicon.core.identity import Digest, canonical_json, digest
from constructicon.substrate.executors import claude_lane
from constructicon.substrate.executors import claude_provider as provider
from constructicon.substrate.executors import operator_store as stores
from constructicon.substrate.executors.claude_host import ClaudeHostSession
from constructicon.substrate.executors.claude_maintenance_session import (
    ClaudeMaintenanceSessionPhase,
)
from constructicon.substrate.executors.linux import runtime_digest
from constructicon.substrate.git.review_document import DOCUMENT_NAME, expected_review_objects
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.api.test_source_review_record import selected_record
from tests.substrate._source_review_linux import linux_fixture
from tests.substrate.test_claude_host import case as case
from tests.substrate.test_claude_lane import configuration
from tests.test_m8_controller_env import stage_locked_controller

MODULE = "constructicon.api.source_review_preparation"
# Stop after durable registration but before the service consumes the input.
CRASH = """
import os, signal
from constructicon.api import source_review_guest as guest
guest.consume_staged = lambda directory: os.kill(os.getpid(), signal.SIGKILL)
"""
DOCUMENT = b"review document/2\nbefore-bytes 1\nafter-bytes 1\n1\n--- AFTER ---\n2"
REQUEST = SourceReviewInput(
    review_commit=expected_review_objects(DOCUMENT)[1],
    document_bytes=len(DOCUMENT), document_sha256=hashlib.sha256(DOCUMENT).hexdigest(),
)
OTHER = "sha256:" + "0" * 64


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


def local_ssh(argv, *, start=subprocess.run, **kwargs):
    # Substitute only SSH and the service account, including its primary GID.
    assert argv[0] == transfer.session.SSH and DOCUMENT.decode() not in argv[-1]
    script = argv[-1].replace("-u m8-service", "-u nobody")
    script = script.replace("import runpy;", (
        "import runpy, pwd; lookup=pwd.getpwnam; "
        "pwd.getpwnam=lambda name:lookup(\"nobody\") if name==\"m8-service\" else lookup(name);"
    ))
    return start(["/bin/sh", "-c", script], **kwargs)


@contextmanager
def service_root(installation, f, captures, *, host=None, identity=None, generation=1,
                 run=local_ssh):
    """One private service root. Each call starts a new supervisor with its own captures."""
    root = Path("/srv") / ("csr" + secrets.token_hex(2))
    boot, pin = installation

    def remote(name, run=run):
        directory = captures / name
        directory.mkdir(mode=0o700)
        return RemoteWindow(
            target="fixture@192.0.2.1", alias="fixture", root=str(root),
            host=host or ClaudeHostSession(root, "unused", f.store, f.key, root, root, root),
            identity=identity or f.sealed, generation=generation, boot=boot, installation=pin,
            captures=directory, run=run,
        )

    root.mkdir(mode=0o750)
    try:
        os.chown(root, 0, f.service[1])
        root.chmod(0o750)
        parent = root / "p"
        parent.mkdir(mode=0o700)
        os.chown(parent, *f.service)
        yield root, remote
    finally:
        shutil.rmtree(root)


@pytest.mark.parametrize("lost", [False, True, "prepare", "qualify", "start"])
def test_remote_source_cleanup_after_operator_loss(installation, tmp_path, lost):
    boot, pin = installation
    request = REQUEST

    def lossy_ssh(argv, **kwargs):
        result = local_ssh(argv, **kwargs)
        if lost == "prepare" and "--action prepare " in argv[-1] and result.returncode == 0:
            kwargs["stdout"].truncate(0)
        if lost is True and "--action place " in argv[-1] and result.returncode == 0:
            kwargs["stdout"].truncate(0)
        return result

    with linux_fixture() as f:
        opened = service_root(installation, f, tmp_path, run=lossy_ssh)
        with opened as (root, remote):
            parent = root / "p"
            first = remote("first")
            first.observe(boot, pin, "fixture")
            if lost == "start":
                cleanup = remote("cleanup")
                assert cleanup.cleanup().generation_floor == 1 and cleanup.uncertain
                return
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


def seal_synthetic_host(f, record):
    """Activate generation two for startup evidence that no vendor produced.

    Every value is invented. Assembly hashes the file named ``claude`` and nothing
    runs it. The launch root, the launch policy and the credential do not exist.
    """
    root = f.root / "host"
    root.mkdir(mode=0o750)
    path = configuration(root)
    config = claude_lane.read_configuration(
        path, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    launcher = config.launcher(ClaudeMaintenanceSessionPhase.OBSERVE)
    # These two facts name the private paths, which differ from the shared fixture's.
    record |= {"launch_config_sha256": config.configuration_sha256,
               "launch_revision": str(launcher.revision)}
    evidence = root / "evidence.json"
    evidence.write_text(canonical_json(record), encoding="utf-8")
    config.vendor_tree.mkdir()
    (config.vendor_tree / "claude").write_bytes(b"synthetic, never executed")

    revision = digest(claude_lane.EVIDENCE_DOMAIN, 1, record)
    with stores.maintain_offline(f.store, f.key, wait_s=0):
        pass
    identity = stores.publish_descriptor_offline(
        f.store, f.key, 2, runtime_uid=f.service[0],
        subscription_mode_adapter_revision=revision, store_conformance_revision=revision,
        bundle_presence="existing", require_next_generation=True,
    )
    stores.activate_offline(f.store, f.key, 2, qualified=identity, wait_s=0)
    sealed = root / "sealed.json"
    sealed.write_text(identity.model_dump_json(), encoding="utf-8")
    sealed.chmod(0o600)
    for entry in (root, *root.rglob("*")):
        os.chown(entry, *f.service)
    host = ClaudeHostSession(
        path, config.configuration_sha256, f.store, f.key, sealed, evidence, root,
    )
    return host, identity, str(config.runtime_digest)


def command(window, phase, *, staged=None, **fields):
    envelope = {"phase": phase, "request": REQUEST.model_dump(mode="json"), **fields}
    return json.loads(asyncio.run(window.command(json.dumps(envelope).encode(), staged=staged)))


def check_refusal(window, name, line):
    """The real process exits 1 with one closed line, which the capture retains."""
    status, out, err = ((window.captures / (name + suffix)).read_bytes()
                        for suffix in (".status.json", ".stdout", ".stderr"))
    assert json.loads(status) == {"completed": True, "returncode": 1, "timed_out": False}
    assert (out, err) == (b"", line + b"\n")


@pytest.mark.parametrize("stop", ["before-dispatch", "credential", "revoked"])
def test_remote_sealed_window_stops_without_a_vendor(installation, tmp_path, case, stop):
    """Synthetic seals reach verify and qualify in full, and run up to its credential."""
    children = []

    def lose_transport(argv, *, timeout, check, **kwargs):
        # The supervisor stops waiting. The run child keeps the window lock.
        child = local_ssh(argv, start=subprocess.Popen, **kwargs)
        children.append(child)
        deadline = time.monotonic() + timeout
        while not (directory / "attempt.json").exists():
            assert child.poll() is None and time.monotonic() < deadline
            time.sleep(0.05)
        raise subprocess.TimeoutExpired(argv[0], timeout)

    with linux_fixture() as f:
        host, identity, runtime = seal_synthetic_host(f, case[1])
        opened = service_root(
            installation, f, tmp_path, host=host, identity=identity, generation=2,
        )
        with opened as (_, remote):
            first = remote("first")
            window = command(first, "prepare", staged=DOCUMENT)["window_id"]
            directory = Path(first.register(window))
            observed = command(first, "qualify", window_id=window)
            revision, store = observed.pop("provider_revision"), observed.pop("store_pin")
            grants = EffectiveGrants.model_validate(observed["grants"])
            assert canonical_json(observed) == canonical_json(
                review_pins(REQUEST, grants, runtime),
            )

            first.verify(store)
            wrong = remote("wrong")
            with pytest.raises(Refused):
                wrong.verify(OTHER)
            assert not list(wrong.captures.iterdir())
            # The guest must refuse too. The supervisor's own check hides that.
            with pytest.raises(Refused):
                wrong._service("verify", "verify", "--metadata", OTHER)
            check_refusal(wrong, "verify", b"source-review-verify-provider-store")

            approval, expires = "a" * 64, datetime.now(UTC) + timedelta(hours=1)
            permit = permit_for_directory(
                directory, REQUEST, approval, expires, grants=grants, revision=revision,
                binding=identity.operator_binding_digest,
            )
            data = permit.model_dump_json().encode()
            expected = hashlib.sha256(data).hexdigest()
            run = {
                "window_id": window, "slot": "0" * 64, "permit_sha256": expected,
                "revision": revision, "approval_id": approval, "store_pin": store,
                "expires_at": expires.isoformat(),
            }
            if stop == "before-dispatch":
                refusal = "source-review-before-dispatch-provider-store"
                with (pytest.raises(ValueError, match=f"^{refusal}$"),
                      first.place(window, data)):
                    command(first, "run", **run | {"store_pin": OTHER})
                check_refusal(first, "run", refusal.encode())
                assert not first.dispatch_unresolved and (directory / "withdrawn").is_file()
                assert not any((directory / name).exists() for name in (
                    "intent.json", "attempt.json", "review.sqlite", "reply.json",
                ))
                first.close(window)
                assert first.withdraw().generation_floor == 2 and not first.uncertain
                return

            first._permit("place", window, expected, data)
            if stop == "credential":
                with pytest.raises(Refused):
                    command(first, "run", **run)
                assert first.dispatch_unresolved
                check_refusal(first, "run", b"source-review-command-failed")
                reason = stores.CREDENTIAL_UNAVAILABLE
            else:
                # The run child waits here for the store, holding the window lock.
                held = stores._open_offline(f.store, f.key, 0, "fixture")
                try:
                    abandoned = remote("abandoned", lose_transport)
                    with pytest.raises(Refused):
                        command(abandoned, "run", **run)
                    assert abandoned.dispatch_unresolved
                    busy = remote("busy")
                    with pytest.raises(Refused):
                        busy.close(window)
                    check_refusal(busy, "close", b"source-review-close-busy")
                    assert not (directory / "withdrawn").exists()
                    # Removing the permit ends the waiting child, which frees the window.
                    remote("revoke").remove(window, expected)
                    child, = children
                    assert child.wait(timeout=60) == 1
                finally:
                    stores._close_opened(held)
                    for child in children:
                        child.wait(timeout=60)  # No failure may leave it in the window.
                assert (abandoned.captures / "run.stderr").read_bytes() == (
                    b"source-review-command-failed\n"
                )
                reason = "source review dispatch requires a separate authorization"

            # The settled journal names the check that stopped the run.
            journal = SqliteJournal(directory / "review.sqlite", read_only=True)
            failure, = (event for event in journal.events(permit.run_id, after_seq=0, limit=100)
                        if event.kind == "NodeFailed")
            assert reason in json.dumps(failure.payload)
            attempt = json.loads((directory / "attempt.json").read_bytes())
            assert (attempt["phase"], attempt["dispatch"]) == ("outcome", "not dispatched")
            assert not (directory / "reply.json").exists()
            cleanup = remote("cleanup")
            assert cleanup.cleanup(window, expected).generation_floor == 2
            assert cleanup.uncertain and (directory / "withdrawn").is_file()


def test_remote_collects_synthetic_settled_reply(installation, tmp_path):
    """The reply and its evidence are written by the test. No run produced them."""
    from tests.test_source_review_delivery import retain_settled_run

    with linux_fixture() as f, service_root(installation, f, tmp_path) as (_, remote):
        first = remote("first")
        window = command(first, "prepare", staged=DOCUMENT)["window_id"]
        directory = Path(first.register(window))
        permit = permit_for_directory(
            directory, REQUEST, "a" * 64, datetime.now(UTC) + timedelta(hours=1),
            grants=EffectiveGrants.model_validate(selected_record()["grants"]),
            revision=str(Digest("sha256:" + "a" * 64)), binding=f.sealed.operator_binding_digest,
        )
        reply = retain_settled_run(directory, permit, REQUEST)
        payload = reply.model_dump_json().encode()
        (directory / "reply.json").write_bytes(payload)
        for entry in directory.iterdir():
            os.chown(entry, *f.service)
        first.close(window)

        wrong = remote("wrong")
        with pytest.raises(Refused):
            wrong.payload(window, {"sha256": "0" * 64}, permit)
        check_refusal(wrong, "collect", b"source-review-collect-reply-digest")
        usage = directory / "usage.json"
        assert not usage.exists()

        result = {"sha256": hashlib.sha256(payload).hexdigest()}
        assert first.payload(window, result, permit) == payload
        retained = usage.read_bytes()
        assert usage.stat().st_uid == f.service[0] and reply.reply.encode() not in retained
        # A lost response leaves the usage record. A second process replays it exactly.
        assert remote("replay").payload(window, result, permit) == payload
        assert usage.read_bytes() == retained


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
