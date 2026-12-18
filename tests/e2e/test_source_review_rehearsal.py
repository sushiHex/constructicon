"""Credential-free rehearsal of the derived bytes and private reply handoff."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from examples.change_review import git
from examples.change_review_commit import DOCUMENT_MAX_BYTES, ReviewSubject, derive_review_commit
from examples.source_review_rehearsal import (
    OfflineApproval,
    SimulatedUsage,
    instruction_for,
    rehearse_with_lifecycle,
    snapshot_window,
)

from constructicon.core.executor import Usage
from constructicon.substrate.executors.claude_read_worker import READ_PROGRAM

REVIEWED_PATH = "reviewed/charge.py"
UNRELATED_PATH = "outside.txt"
UNRELATED_BYTES = b"unrelated committed file marker\n"
BEFORE = "# café\ndef charge(cents):\n    return cents + 2".encode()
AFTER = b"# --- AFTER ---\ndef charge(cents):\n    return cents + 7\n"


@pytest.mark.parametrize("override", [{"simulated": False}, {"cost_usd": 0}])
def test_simulation_cannot_claim_real_usage_or_cost(override):
    with pytest.raises(TypeError):
        SimulatedUsage("window", "success", 1, 2, **override)


def _issue(parent, subject):
    return OfflineApproval.issue(parent, subject, instruction_for(subject),
                                 expires_at=datetime.now(UTC) + timedelta(minutes=10))


def _document(before: bytes, after: bytes) -> bytes:
    return (b"review document/2\nbefore-bytes %d\nafter-bytes %d\n"
            % (len(before), len(after)) + before + b"\n--- AFTER ---\n" + after)


def _subject(tmp_path: Path, after: bytes) -> ReviewSubject:
    repository = tmp_path / "source"
    (repository / "reviewed").mkdir(parents=True)
    git(repository, "init", "-q", "--object-format=sha1")
    git(repository, "config", "core.autocrlf", "false")
    (repository / UNRELATED_PATH).write_bytes(UNRELATED_BYTES)
    commits = []
    for body, message in ((BEFORE, "before"), (after, "after")):
        (repository / REVIEWED_PATH).write_bytes(body)
        git(repository, "add", "--", REVIEWED_PATH, UNRELATED_PATH)
        git(repository, "-c", "user.name=Review Fixture", "-c", "user.email=local@example.invalid",
            "commit", "-q", "-m", message)
        commits.append(git(repository, "rev-parse", "HEAD").decode().strip())
    return derive_review_commit(repository, *commits, REVIEWED_PATH, tmp_path / "derivation.git",
                                framing="v2")


def _read_worker(snapshot: Path, path: str) -> tuple[int, bytes]:
    if sys.platform != "linux":
        # The fixed program opens directory FDs with Linux flags. Exercise the
        # same relative file on other hosts without claiming that boundary.
        target = snapshot / path
        return (0, target.read_bytes()) if target.is_file() else (2, b"")
    result = subprocess.run(
        [sys.executable, "-I", "-c", READ_PROGRAM, path], cwd=snapshot,
        stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
    )
    assert result.stderr == b""
    return result.returncode, result.stdout


@pytest.mark.parametrize("maximum_size", [False, True], ids=["fresh-windows", "exact-read-bound"])
async def test_rehearsal_delivers_one_git_document_privately(tmp_path, maximum_size):
    after = AFTER
    if maximum_size:
        after += b"#" * 60_000
        after += b"#" * (DOCUMENT_MAX_BYTES - len(_document(BEFORE, after)))
    expected = _document(BEFORE, after)
    if maximum_size:
        assert len(expected) == DOCUMENT_MAX_BYTES
    subject = _subject(tmp_path, after)
    parent = tmp_path / "windows"
    parent.mkdir(mode=0o700)
    snapshots: list[Path] = []
    messages: list[tuple[str, bytes]] = []
    private_replies: list[str] = []
    quoted_reply = "Private response quoting the edit: return cents + 7"

    def read(snapshot: Path) -> bytes:
        snapshots.append(snapshot)
        assert {path.name for path in snapshot.iterdir()} == {"review.txt"}
        assert _read_worker(snapshot, UNRELATED_PATH) == (2, b"")
        assert _read_worker(snapshot, REVIEWED_PATH) == (2, b"")
        code, data = _read_worker(snapshot, "review.txt")
        assert code == 0
        return data

    def review(instruction: str, data: bytes) -> tuple[str, Usage]:
        messages.append((instruction, data))
        return quoted_reply, Usage()

    window_ids = set()
    count = 1 if maximum_size else 2
    for _ in range(count):
        receipt = await rehearse_with_lifecycle(
            subject, parent, approval=_issue(parent, subject), open_window=snapshot_window,
            meter=lambda _: None, read=read, review=review, collect=private_replies.append,
        )
        assert asdict(receipt) == {
            "window_id": receipt.window_id,
            "document_bytes": len(expected),
            "document_sha256": hashlib.sha256(expected).hexdigest(),
            "review_commit": subject.review_commit,
        }
        public = json.dumps(asdict(receipt))
        assert quoted_reply not in public
        assert "return cents" not in public
        assert REVIEWED_PATH not in public
        assert receipt.window_id
        window_ids.add(receipt.window_id)
    assert len(window_ids) == len(set(snapshots)) == len(snapshots) == count
    assert all(not snapshot.exists() for snapshot in snapshots)
    assert len(messages) == count
    assert private_replies == [quoted_reply] * count
    for instruction, data in messages:
        assert data == expected
        assert "Read review.txt once" in instruction
        assert "data" in instruction
        assert str(len(expected)) in instruction
        assert subject.document_sha256 in instruction
        assert subject.review_commit in instruction
        for private in (REVIEWED_PATH, str(tmp_path), "return cents", UNRELATED_PATH,
                        subject.before_ref.commit, subject.after_ref.commit):
            assert private not in instruction


@pytest.mark.parametrize("fault", ["subject", "read"])
async def test_rehearsal_refuses_mismatch_before_the_simulated_review(tmp_path, fault):
    subject = _subject(tmp_path, AFTER)
    if fault == "subject":
        subject = subject.model_copy(
            update={"document_sha256": "0" * 64},
        )
    parent = tmp_path / "windows"
    parent.mkdir(mode=0o700)
    reads = []

    def read(snapshot: Path) -> bytes:
        reads.append(snapshot)
        code, data = _read_worker(snapshot, "review.txt")
        assert code == 0
        return b"X" + data[1:]

    def review(instruction: str, data: bytes) -> str:
        pytest.fail("a mismatched subject or document reached the simulated reader")

    def collect(reply: str) -> None:
        pytest.fail("a mismatched subject or document reached private collection")

    with pytest.raises(ValueError, match=fault):
        await rehearse_with_lifecycle(
            subject, parent, approval=_issue(parent, subject), open_window=snapshot_window,
            meter=lambda _: None, read=read, review=review, collect=collect)
    assert len(reads) == (1 if fault == "read" else 0)
    assert all(not snapshot.exists() for snapshot in reads)


@pytest.mark.parametrize("fault", ["revoked", "collector", "partial", "missing"])
async def test_single_review_and_truthful_usage_even_if_delivery_fails(tmp_path, fault):
    subject = _subject(tmp_path, AFTER)
    approval = _issue(tmp_path, subject)
    observations = []
    deliveries = []
    reads = []

    def read(snapshot):
        reads.append(snapshot)
        if fault == "revoked":
            approval.revoke()
        return (snapshot / "review.txt").read_bytes()

    def review(instruction, document):
        assert fault != "revoked"
        if fault == "partial":
            return "private", Usage(input_tokens=0, output_tokens=-1)
        return "private", Usage()

    def collect(text):
        assert not reads[0].exists()
        deliveries.append(text)
        if fault == "collector":
            raise RuntimeError("delivery interrupted")

    async def run():
        return await rehearse_with_lifecycle(
            subject, tmp_path, approval=approval, open_window=snapshot_window,
            read=read, review=review, collect=collect, meter=observations.append,
        )

    if fault == "revoked":
        with pytest.raises(ValueError, match="revoked"):
            await run()
        assert not observations and not deliveries
    else:
        if fault == "collector":
            with pytest.raises(RuntimeError, match="delivery interrupted"):
                await run()
        else:
            await run()
        with pytest.raises(ValueError, match="already_spent"):
            await run()
        assert deliveries == ["private"]
        observation, = observations
        assert observation.simulated and observation.cost_usd is None
        assert observation.coverage == ("partial" if fault == "partial" else "unavailable")
        assert observation.input_tokens == (0 if fault == "partial" else None)
        assert observation.output_tokens is None
    assert len(reads) == 1 and not reads[0].exists()
