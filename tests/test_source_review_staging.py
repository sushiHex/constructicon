"""Carry one bounded source document into guest custody through scripted SSH."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

import pytest
from scripts.ops import claude_read_commands as commands
from scripts.ops import claude_read_session as session

from constructicon.api.change_review_source import SourceReviewInput
from constructicon.api.source_review_guest import prepare_staged
from constructicon.substrate.git.review_document import (
    DOCUMENT_MAX_BYTES,
    expected_review_objects,
    read_review_document,
)
from tests.substrate.source_review_staging import ScriptedSsh

TARGET = "fixture@192.0.2.1"
ALIAS = "fixture"
NAMESPACE = "fixture"
BOOT = "10000000-0000-0000-0000-000000000000"
STAGE = "m8-cr-source-fixture"
SENTINEL = b"private review bytes \xce\xbb\n"


def _request(document: bytes) -> SourceReviewInput:
    return SourceReviewInput(
        review_commit=expected_review_objects(document)[1],
        document_sha256=hashlib.sha256(document).hexdigest(),
        document_bytes=len(document),
    )


@pytest.fixture
def scripted_ssh():
    if sys.platform != "linux" or os.geteuid() == 0:
        pytest.skip("guest staging requires a nonroot Linux account")
    # Guest preflight rejects /tmp ancestry, so use protected home ancestry.
    with tempfile.TemporaryDirectory(dir=Path.home()) as home:
        yield ScriptedSsh(Path(home))


@pytest.fixture
def captures(tmp_path):
    path = tmp_path / "captures"
    path.mkdir(mode=0o700)
    return path


def test_stage_exact_bound_and_guest_rebuild(scripted_ssh, tmp_path, captures):
    before = SENTINEL
    separator = b"\n--- AFTER ---\n"
    header = b"review document/2\nbefore-bytes %d\nafter-bytes %d\n"
    # The after count is five digits at this bound.
    after_size = DOCUMENT_MAX_BYTES - len(header % (len(before), 10000) + before + separator)
    document = header % (len(before), after_size) + before + separator + b"a" * after_size
    assert len(document) == DOCUMENT_MAX_BYTES
    request = _request(document)
    name = session.stage_source_document(
        document, request, captures, NAMESPACE, scripted_ssh.boot, TARGET, ALIAS, run=scripted_ssh,
    )

    assert name == STAGE
    directory = scripted_ssh.home / name
    leaf = directory / "review.txt"
    assert list(directory.iterdir()) == [leaf]
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(leaf.stat().st_mode) == 0o600
    assert leaf.read_bytes() == document
    parent = tmp_path / "custody"
    parent.mkdir(mode=0o700)
    custody = prepare_staged(directory, request, parent)
    assert read_review_document(custody.authority, request.review_commit) == document
    assert not list(directory.iterdir())
    assert len(scripted_ssh.calls) == 3
    assert all(SENTINEL.decode() not in arg for argv in scripted_ssh.calls for arg in argv)
    for suffix in ("preflight", "mkdir", "copy"):
        prefix = captures / f"{name}-{suffix}"
        assert prefix.with_suffix(".stdout").read_bytes() == b""
        assert prefix.with_suffix(".stderr").read_bytes() == b""
        assert json.loads(prefix.with_suffix(".status.json").read_bytes()) == {
            "completed": True, "returncode": 0, "timed_out": False,
        }


@pytest.mark.parametrize("fault", ["size", "digest", "commit", "namespace", "boot", "bound"])
def test_source_stage_rejects_bad_input_before_transport(captures, fault):
    document = SENTINEL
    request = _request(document)
    namespace, boot = NAMESPACE, BOOT
    if fault == "size":
        request = request.model_copy(update={"document_bytes": len(document) + 1})
    elif fault == "digest":
        request = request.model_copy(update={"document_sha256": "0" * 64})
    elif fault == "commit":
        request = request.model_copy(update={"review_commit": "0" * 40})
    elif fault == "namespace":
        namespace = "../fixture"
    elif fault == "boot":
        boot += "; invalid"
    else:
        document = b"a" * (DOCUMENT_MAX_BYTES + 1)
        request = request.model_copy(update={"document_bytes": len(document)})

    def unexpected_transport(*args, **kwargs):
        pytest.fail("invalid input reached transport")

    with pytest.raises(commands.Refused):
        session.stage_source_document(
            document, request, captures, namespace, boot, TARGET, ALIAS, run=unexpected_transport,
        )
    assert not list(captures.iterdir())


def test_source_stage_never_reopens_existing_directory(scripted_ssh, captures):
    directory = scripted_ssh.home / STAGE
    directory.mkdir(mode=0o700)
    prior = directory / "review.txt"
    prior.write_bytes(b"previous preparation")

    with pytest.raises(session.StagingPreflightRefused, match="destination-exists"):
        session.stage_source_document(
            SENTINEL, _request(SENTINEL), captures, NAMESPACE, scripted_ssh.boot, TARGET, ALIAS,
            run=scripted_ssh,
        )
    assert len(scripted_ssh.calls) == 1 and prior.read_bytes() == b"previous preparation"


def test_source_stage_checks_boot_before_mkdir(scripted_ssh, captures):
    assert scripted_ssh.boot != BOOT

    def changed_boot(argv, **kwargs):
        if not scripted_ssh.calls:
            # Only the first command runs against the expected boot in this fixture.
            argv = [*argv[:-1], argv[-1].replace(BOOT, scripted_ssh.boot)]
        return scripted_ssh(argv, **kwargs)

    with pytest.raises(commands.Refused):
        session.stage_source_document(
            SENTINEL, _request(SENTINEL), captures, NAMESPACE, BOOT, TARGET, ALIAS,
            run=changed_boot,
        )
    assert len(scripted_ssh.calls) == 2
    assert not (scripted_ssh.home / STAGE).exists()


@pytest.mark.parametrize(
    "replacement", [SENTINEL[:-1], b"a" * (DOCUMENT_MAX_BYTES + 1)], ids=["short", "oversize"],
)
def test_source_stage_rejects_wrong_transport_length(scripted_ssh, captures, replacement):
    def substitute(argv, **kwargs):
        if "input" in kwargs:
            kwargs["input"] = replacement
        return scripted_ssh(argv, **kwargs)

    with pytest.raises(commands.Refused):
        session.stage_source_document(
            SENTINEL, _request(SENTINEL), captures, NAMESPACE, scripted_ssh.boot, TARGET, ALIAS,
            run=substitute,
        )
    assert len(scripted_ssh.calls) == 3
    assert not list((scripted_ssh.home / STAGE).iterdir())
    assert json.loads((captures / f"{STAGE}-copy.status.json").read_bytes()) == {
        "completed": True, "returncode": 1, "timed_out": False,
    }


def test_source_upload_does_not_replace_or_follow_existing_leaf(scripted_ssh, captures):
    prior = scripted_ssh.home / "prior.txt"
    prior.write_bytes(b"earlier data")
    leaf = scripted_ssh.home / STAGE / "review.txt"

    def insert_leaf(argv, **kwargs):
        if "input" in kwargs:
            leaf.symlink_to(prior)
        return scripted_ssh(argv, **kwargs)

    with pytest.raises(commands.Refused):
        session.stage_source_document(
            SENTINEL, _request(SENTINEL), captures, NAMESPACE, scripted_ssh.boot, TARGET, ALIAS,
            run=insert_leaf,
        )
    assert len(scripted_ssh.calls) == 3
    assert leaf.is_symlink() and prior.read_bytes() == b"earlier data"
