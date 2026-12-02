"""Credential-free Linux proofs of the post-reap publication boundary."""

from __future__ import annotations

import os
import stat
import sys
import traceback
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from constructicon.core.errors import ContractViolation
from constructicon.substrate.executors import credential_stage as stage

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux directory-fd semantics")

OLD = b"opaque existing fixture\n"
NEW = b"opaque staged fixture\n"


@pytest.mark.parametrize("bad", ["kind", "mode", "owner", "links", "empty", "oversize"])
def test_source_metadata_contract_rejects_each_invalid_field(bad):
    fields = {"st_mode": stat.S_IFREG | 0o600, "st_uid": os.getuid(),
              "st_nlink": 1, "st_size": 1}
    field, value = {
        "kind": ("st_mode", stat.S_IFDIR | 0o600), "mode": ("st_mode", stat.S_IFREG | 0o640),
        "owner": ("st_uid", os.getuid() + 1), "links": ("st_nlink", 2),
        "empty": ("st_size", 0), "oversize": ("st_size", stage.MAX_CREDENTIAL_BYTES + 1),
    }[bad]
    fields[field] = value
    refused = False
    try:
        stage._checked(SimpleNamespace(**fields), os.getuid())
    except ContractViolation:
        refused = True
    assert refused


@contextmanager
def directories(tmp_path, content=NEW):
    staged, canonical = tmp_path / "stage", tmp_path / "store"
    staged.mkdir()
    canonical.mkdir()
    credential = staged / "auth.json"
    credential.write_bytes(content)
    credential.chmod(0o600)
    stored = canonical / "auth.json"
    stored.write_bytes(OLD)
    stored.chmod(0o600)
    stage_fd = os.open(staged, os.O_RDONLY | os.O_DIRECTORY)
    store_fd = os.open(canonical, os.O_RDONLY | os.O_DIRECTORY)
    try:
        yield staged, canonical, stage_fd, store_fd
    finally:
        os.close(stage_fd)
        os.close(store_fd)


@pytest.mark.parametrize("content", [NEW, OLD, b"x" * stage.MAX_CREDENTIAL_BYTES],
                         ids=["changed", "unchanged", "maximum"])
def test_publication_accepts_opaque_bytes_and_durably_replaces_only_auth(tmp_path, content):
    with directories(tmp_path, content) as (staged, canonical, stage_fd, store_fd):
        inode = (canonical / "auth.json").stat().st_ino
        checks = []
        result = stage.publish_credential(
            stage_fd, store_fd, owner_uid=os.getuid(), check_custody=lambda: checks.append(True),
        )
        assert result.replaced is (content != OLD) and result.durable is True
        assert result.changed is (content != OLD)
        assert checks == [True, True]
        assert (canonical / "auth.json").read_bytes() == content
        assert (staged / "auth.json").read_bytes() == content
        assert ((canonical / "auth.json").stat().st_ino != inode) is (content != OLD)
        assert stat.S_IMODE((canonical / "auth.json").stat().st_mode) == 0o600
        assert sorted(path.name for path in canonical.iterdir()) == ["auth.json"]


@pytest.mark.parametrize("bad", ["missing", "empty", "oversize", "symlink", "fifo",
                                "directory", "hardlink", "mode", "owner"])
def test_unpublishable_source_preserves_canonical_bytes(tmp_path, bad):
    with directories(tmp_path) as (staged, canonical, stage_fd, store_fd):
        source = staged / "auth.json"
        owner_uid = os.getuid()
        if bad in {"missing", "symlink", "fifo", "directory"}:
            source.unlink()
        if bad == "symlink":
            source.symlink_to(canonical / "auth.json")
        elif bad == "fifo":
            os.mkfifo(source, 0o600)
        elif bad == "directory":
            source.mkdir(mode=0o600)
        elif bad == "empty":
            source.write_bytes(b"")
        elif bad == "oversize":
            source.write_bytes(b"x" * (stage.MAX_CREDENTIAL_BYTES + 1))
        elif bad == "hardlink":
            os.link(source, staged / "second-link")
        elif bad == "mode":
            source.chmod(0o640)
        elif bad == "owner":
            owner_uid += 1
        inode = (canonical / "auth.json").stat().st_ino
        failure = None
        try:
            stage.publish_credential(stage_fd, store_fd, owner_uid=owner_uid,
                                     check_custody=lambda: None)
        except Exception as exc:
            failure = exc
        assert isinstance(failure, stage.CredentialPublicationError), failure
        assert failure.replaced is False and failure.durable is False
        expected_stage = "source-open" if bad in {"missing", "symlink"} else "source-check"
        assert failure.stage.value == expected_stage
        assert (canonical / "auth.json").read_bytes() == OLD
        assert (canonical / "auth.json").stat().st_ino == inode
        assert sorted(path.name for path in canonical.iterdir()) == ["auth.json"]
        assert NEW.decode().strip() not in str(failure)


@pytest.mark.parametrize("refusal", [1, 2])
def test_custody_refusal_before_open_or_before_replace_never_publishes(tmp_path, refusal):
    with directories(tmp_path) as (_, canonical, stage_fd, store_fd):
        checks = []

        def check():
            checks.append(True)
            if len(checks) == refusal:
                raise ContractViolation("fixture custody refused")

        failure = None
        try:
            stage.publish_credential(stage_fd, store_fd, owner_uid=os.getuid(),
                                     check_custody=check)
        except Exception as exc:
            failure = exc
        assert isinstance(failure, stage.CredentialPublicationError), failure
        assert failure.replaced is False
        assert failure.stage is stage.CredentialFailureStage.CUSTODY
        assert len(checks) == refusal
        assert (canonical / "auth.json").read_bytes() == OLD
        assert sorted(path.name for path in canonical.iterdir()) == ["auth.json"]


@pytest.mark.parametrize("directory_sync", [False, True])
def test_sync_failure_reports_whether_replacement_already_happened(
    tmp_path, monkeypatch, directory_sync,
):
    with directories(tmp_path) as (_, canonical, stage_fd, store_fd):
        real_sync = os.fsync
        observed = []

        def fail_sync(fd):
            is_directory = stat.S_ISDIR(os.fstat(fd).st_mode)
            observed.append(is_directory)
            if is_directory == directory_sync:
                raise OSError("fixture sync refusal")
            real_sync(fd)

        monkeypatch.setattr(stage.os, "fsync", fail_sync)
        failure = None
        try:
            stage.publish_credential(stage_fd, store_fd, owner_uid=os.getuid(),
                                     check_custody=lambda: None)
        except Exception as exc:
            failure = exc
        assert isinstance(failure, stage.CredentialPublicationError), failure
        assert failure.replaced is directory_sync and failure.durable is False
        assert failure.stage.value == ("directory-sync" if directory_sync else "file-sync")
        assert observed == ([False, True] if directory_sync else [False])
        assert (canonical / "auth.json").read_bytes() == (NEW if directory_sync else OLD)
        assert sorted(path.name for path in canonical.iterdir()) == ["auth.json"]


@pytest.mark.parametrize("refusal", [None, False, True])
def test_unchanged_credential_is_synced_without_replacement(tmp_path, monkeypatch, refusal):
    with directories(tmp_path, OLD) as (_, canonical, stage_fd, store_fd):
        inode = (canonical / "auth.json").stat().st_ino
        real_sync = os.fsync
        observed = []

        def sync(fd):
            is_directory = stat.S_ISDIR(os.fstat(fd).st_mode)
            observed.append(is_directory)
            if refusal is not None and is_directory is refusal:
                raise OSError("fixture unchanged sync refusal")
            real_sync(fd)

        monkeypatch.setattr(stage.os, "fsync", sync)
        failure = result = None
        try:
            result = stage.publish_credential(stage_fd, store_fd, owner_uid=os.getuid(),
                                              check_custody=lambda: None)
        except Exception as exc:
            failure = exc
        if refusal is None:
            assert failure is None
            assert result.replaced is False and result.changed is False and result.durable is True
            assert observed == [False, True]
        else:
            assert isinstance(failure, stage.CredentialPublicationError), failure
            assert failure.replaced is False and failure.durable is False
            assert failure.stage.value == ("file-sync" if refusal is False else "directory-sync")
            assert observed == ([False] if refusal is False else [False, True])
        assert (canonical / "auth.json").read_bytes() == OLD
        assert (canonical / "auth.json").stat().st_ino == inode
        assert sorted(path.name for path in canonical.iterdir()) == ["auth.json"]


@pytest.mark.parametrize("phase", ["copy", "canonical-open", "compare", "replace", "cleanup"])
def test_publication_failure_stage_is_closed_path_free_and_preserves_durability(
    tmp_path, monkeypatch, phase,
):
    with directories(tmp_path, OLD if phase in {"compare", "cleanup"} else NEW) as (
        _, canonical, stage_fd, store_fd,
    ):
        private = "/private-fixture/operator-store/opaque-secret-value"

        def refuse(*args, **kwargs):
            raise OSError(5, private, private)

        if phase == "canonical-open":
            real_open = os.open

            def opening(path, *args, **kwargs):
                if path == "auth.json" and kwargs.get("dir_fd") == store_fd:
                    refuse()
                return real_open(path, *args, **kwargs)

            monkeypatch.setattr(stage.os, "open", opening)
        elif phase == "compare":
            monkeypatch.setattr(stage, "_read_exact", refuse)
        else:
            monkeypatch.setattr(stage.os, {"copy": "write", "replace": "replace",
                                          "cleanup": "unlink"}[phase], refuse)
        failure = None
        try:
            stage.publish_credential(stage_fd, store_fd, owner_uid=os.getuid(),
                                     check_custody=lambda: None)
        except Exception as exc:
            failure = exc
        assert isinstance(failure, stage.CredentialPublicationError), failure
        assert failure.stage.value == phase
        assert failure.replaced is False
        assert failure.durable is (phase == "cleanup")
        if phase == "cleanup":
            assert failure.changed is False
        assert (canonical / "auth.json").read_bytes() == OLD
        displayed = "".join(traceback.format_exception(failure))
        assert private not in str(failure) and private not in displayed


def test_pinned_directory_fds_survive_path_replacement(tmp_path):
    with directories(tmp_path) as (staged, canonical, stage_fd, store_fd):
        moved_stage, moved_store = tmp_path / "original-stage", tmp_path / "original-store"
        staged.rename(moved_stage)
        canonical.rename(moved_store)
        staged.mkdir()
        canonical.mkdir()
        (staged / "auth.json").write_bytes(b"wrong staged path")
        (canonical / "auth.json").write_bytes(b"wrong canonical path")
        result = stage.publish_credential(stage_fd, store_fd, owner_uid=os.getuid(),
                                          check_custody=lambda: None)
        assert result.replaced is True and result.durable is True
        assert (moved_store / "auth.json").read_bytes() == NEW
        assert (canonical / "auth.json").read_bytes() == b"wrong canonical path"


def test_short_reads_compare_the_complete_snapshot_without_false_replacement(tmp_path, monkeypatch):
    content = OLD * 5_000
    with directories(tmp_path, content) as (_, canonical, stage_fd, store_fd):
        (canonical / "auth.json").write_bytes(content)
        inode = (canonical / "auth.json").stat().st_ino
        real_read = os.read

        def short_read(fd, count):
            return real_read(fd, min(count, 7))

        monkeypatch.setattr(stage.os, "read", short_read)
        result = stage.publish_credential(stage_fd, store_fd, owner_uid=os.getuid(),
                                          check_custody=lambda: None)
        assert result.replaced is False and result.changed is False and result.durable is True
        assert (canonical / "auth.json").read_bytes() == content
        assert (canonical / "auth.json").stat().st_ino == inode


def test_canonical_symlink_refuses_without_touching_its_target(tmp_path):
    with directories(tmp_path) as (_, canonical, stage_fd, store_fd):
        outside = tmp_path / "outside"
        outside.write_bytes(OLD)
        (canonical / "auth.json").unlink()
        (canonical / "auth.json").symlink_to(outside)
        failure = None
        try:
            stage.publish_credential(stage_fd, store_fd, owner_uid=os.getuid(),
                                     check_custody=lambda: None)
        except Exception as exc:
            failure = exc
        assert isinstance(failure, stage.CredentialPublicationError), failure
        assert failure.replaced is False
        assert (canonical / "auth.json").is_symlink()
        assert outside.read_bytes() == OLD


def test_invalid_canonical_metadata_reports_canonical_check(tmp_path):
    with directories(tmp_path) as (_, canonical, stage_fd, store_fd):
        (canonical / "auth.json").chmod(0o640)
        failure = None
        try:
            stage.publish_credential(stage_fd, store_fd, owner_uid=os.getuid(),
                                     check_custody=lambda: None)
        except Exception as exc:
            failure = exc
        assert isinstance(failure, stage.CredentialPublicationError), failure
        assert failure.stage is stage.CredentialFailureStage.CANONICAL_CHECK
        assert failure.replaced is False and failure.durable is False
        assert (canonical / "auth.json").read_bytes() == OLD


def test_source_open_uses_nofollow_and_nonblocking_flags(tmp_path, monkeypatch):
    with directories(tmp_path) as (_, _, stage_fd, store_fd):
        opened = []
        real_open = os.open

        def opening(path, flags, *args, **kwargs):
            if path == "auth.json" and kwargs.get("dir_fd") == stage_fd:
                opened.append(flags)
            return real_open(path, flags, *args, **kwargs)

        monkeypatch.setattr(stage.os, "open", opening)
        result = stage.publish_credential(stage_fd, store_fd, owner_uid=os.getuid(),
                                          check_custody=lambda: None)
        assert result.durable is True
        assert len(opened) == 1
        assert opened[0] & os.O_NOFOLLOW
        assert opened[0] & os.O_NONBLOCK


@pytest.mark.parametrize("change", ["grow", "replace", "metadata"])
def test_source_changes_during_copy_refuse_before_replacement(tmp_path, monkeypatch, change):
    with directories(tmp_path) as (staged, canonical, stage_fd, store_fd):
        real_read = os.read
        altered = []

        def changing_read(fd, count):
            chunk = real_read(fd, count)
            if not altered:
                altered.append(True)
                if change == "grow":
                    with (staged / "auth.json").open("ab") as stream:
                        stream.write(b"x" * (stage.MAX_CREDENTIAL_BYTES + 1))
                elif change == "replace":
                    replacement = staged / "other"
                    replacement.write_bytes(NEW)
                    replacement.chmod(0o600)
                    (staged / "auth.json").rename(staged / "retained")
                    os.replace(replacement, staged / "auth.json")
                else:
                    current = (staged / "auth.json").stat()
                    os.utime(staged / "auth.json", ns=(current.st_atime_ns,
                                                      current.st_mtime_ns + 1_000_000))
            return chunk

        monkeypatch.setattr(stage.os, "read", changing_read)
        failure = None
        try:
            stage.publish_credential(stage_fd, store_fd, owner_uid=os.getuid(),
                                     check_custody=lambda: None)
        except Exception as exc:
            failure = exc
        assert altered == [True]
        assert isinstance(failure, stage.CredentialPublicationError), failure
        assert failure.replaced is False
        assert (canonical / "auth.json").read_bytes() == OLD
        assert sorted(path.name for path in canonical.iterdir()) == ["auth.json"]


@pytest.mark.parametrize("stopped", [False, True])
def test_partial_writes_are_completed_or_refused_without_publishing(
    tmp_path, monkeypatch, stopped,
):
    with directories(tmp_path) as (_, canonical, stage_fd, store_fd):
        real_write = os.write
        writes = []

        def short_write(fd, data):
            writes.append(len(data))
            return 0 if stopped else real_write(fd, data[:1])

        monkeypatch.setattr(stage.os, "write", short_write)
        failure = result = None
        try:
            result = stage.publish_credential(stage_fd, store_fd, owner_uid=os.getuid(),
                                              check_custody=lambda: None)
        except Exception as exc:
            failure = exc
        assert writes
        if stopped:
            assert isinstance(failure, stage.CredentialPublicationError), failure
            assert failure.replaced is False
            assert (canonical / "auth.json").read_bytes() == OLD
        else:
            assert failure is None
            assert result.replaced is True and result.durable is True
            assert len(writes) == len(NEW)
            assert (canonical / "auth.json").read_bytes() == NEW
