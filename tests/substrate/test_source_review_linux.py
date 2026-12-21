"""Real store lock, installed child and process loss on a disposable Linux host."""

import hashlib
import os
import signal
from pathlib import Path

import pytest
from scripts.ci import m8_host_artifacts as artifacts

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
