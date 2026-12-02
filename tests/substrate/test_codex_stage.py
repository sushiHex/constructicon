"""Physical stage lifetime with synthetic bytes on a private Linux tmpfs."""

import os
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
        assert (abandoned / "auth.json").read_bytes() == b"seed"
        (abandoned / "auth.json").write_bytes(b"unpublished")
        supervisor_fd = os.dup(stage.guard_fd)
        try:
            stage.close(remove=False)
            concurrent = codex_stage.CredentialStage(stream.fileno())
            try:
                assert (abandoned / "auth.json").read_bytes() == b"unpublished"
                assert (private_root / concurrent.name / "auth.json").read_bytes() == b"seed"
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
            assert (private_root / stage.name / "auth.json").read_bytes() == b"seed"
        finally:
            stage.close()
    assert list(private_root.iterdir()) == []
