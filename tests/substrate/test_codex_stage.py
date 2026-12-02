"""Physical stage lifetime with synthetic bytes on a private Linux tmpfs."""

import os
import stat
import sys
import tempfile
from pathlib import Path

import pytest

from constructicon.substrate.executors import codex_stage

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux descriptor custody")


@pytest.fixture
def private_root(monkeypatch):
    with tempfile.TemporaryDirectory(dir="/dev/shm") as parent:
        root = Path(parent) / "stages"
        monkeypatch.setattr(codex_stage, "Path", lambda name: (
            root if name.startswith("/dev/shm/constructicon-codex-") else Path(name)
        ))
        yield root


def test_abandoned_stage_survives_while_supervisor_holds_guard(private_root, tmp_path):
    source = tmp_path / "canonical"
    source.write_bytes(b"seed")
    with source.open("rb") as stream:
        stage = codex_stage.CredentialStage(stream.fileno())
        abandoned = private_root / stage.name
        assert (abandoned / "home" / "auth.json").read_bytes() == b"seed"
        (abandoned / "home" / "auth.json").write_bytes(b"unpublished")
        supervisor_fd = os.dup(stage.guard_fd)
        try:
            stage.close(remove=False)
            concurrent = codex_stage.CredentialStage(stream.fileno())
            try:
                assert (abandoned / "home" / "auth.json").read_bytes() == b"unpublished"
                fresh = private_root / concurrent.name / "home" / "auth.json"
                assert fresh.read_bytes() == b"seed"
            finally:
                concurrent.close()
        finally:
            os.close(supervisor_fd)
        next_stage = codex_stage.CredentialStage(stream.fileno())
        try:
            assert not abandoned.exists()
            assert source.read_bytes() == b"seed"
        finally:
            next_stage.close()
    assert list(private_root.iterdir()) == []


def test_name_collision_preserves_active_stage(private_root, tmp_path, monkeypatch):
    monkeypatch.setattr(codex_stage.secrets, "token_hex", lambda size: "a" * 32)
    source = tmp_path / "canonical"
    source.write_bytes(b"seed")
    with source.open("rb") as stream:
        stage = codex_stage.CredentialStage(stream.fileno())
        try:
            with pytest.raises(FileExistsError):
                codex_stage.CredentialStage(stream.fileno())
            assert (private_root / stage.name / "home" / "auth.json").read_bytes() == b"seed"
        finally:
            stage.close()
    assert list(private_root.iterdir()) == []


@pytest.mark.parametrize("abandon", [False, True], ids=["close", "stale-sweep"])
@pytest.mark.parametrize("depth", [2, 1100], ids=["nested", "beyond-recursion-limit"])
def test_disposal_repairs_native_modes_without_following_links(
    private_root, tmp_path, abandon, depth,
):
    source = tmp_path / "canonical"
    source.write_bytes(b"seed")
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o750)
    marker = outside / "keep"
    marker.write_bytes(b"outside untouched")
    outside_mode = stat.S_IMODE(outside.stat().st_mode)
    with source.open("rb") as stream:
        stage = codex_stage.CredentialStage(stream.fileno())
        abandoned = private_root / stage.name
        current = os.dup(stage.fd)
        try:
            for _ in range(depth):
                os.mkdir("locked", dir_fd=current)
                child = os.open("locked", os.O_RDONLY | os.O_DIRECTORY, dir_fd=current)
                os.fchmod(current, 0)
                os.close(current)
                current = child
            os.symlink(outside, "outside-link", dir_fd=current)
            os.fchmod(current, 0)
        finally:
            os.close(current)
        if abandon:
            home = os.dup(stage.fd)
            supervisor = os.dup(stage.guard_fd)
            try:
                stage.close(remove=False)
                concurrent = codex_stage.CredentialStage(stream.fileno())
                try:
                    # The lock is in a launcher-only container: even a native
                    # home root at mode 000 is untouched while custody is live.
                    assert stat.S_IMODE(os.fstat(home).st_mode) == 0
                    assert abandoned.exists()
                finally:
                    concurrent.close()
            finally:
                os.close(supervisor)
                os.close(home)
            replacement = codex_stage.CredentialStage(stream.fileno())
            replacement.close()
        else:
            stage.close()
        assert not abandoned.exists()
    assert marker.read_bytes() == b"outside untouched"
    assert stat.S_IMODE(outside.stat().st_mode) == outside_mode
    assert list(private_root.iterdir()) == []
