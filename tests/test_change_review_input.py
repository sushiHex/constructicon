"""The offline packet uses committed source as data and claims fresh output."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from examples import change_review, change_review_batch
from scripts.ops.change_review_input import main, prepare

from constructicon.api import change_review_advice as advice
from constructicon.core import control, identity
from constructicon.substrate.git import review_process


@pytest.fixture
def source_world(tmp_path, request):
    object_format = getattr(request, "param", "sha1")
    repository = tmp_path / "sample"
    repository.mkdir()
    change_review.git(repository, "init", "--quiet", f"--object-format={object_format}")
    change_review.git(repository, "config", "user.name", "Packet fixture")
    change_review.git(repository, "config", "user.email", "fixture@example.invalid")
    commits = []
    for label, body in (("before", change_review.DEMO_BEFORE),
                        ("after", change_review.DEMO_AFTER)):
        (repository / "calc.py").write_bytes(body.encode("utf-8"))
        change_review.git(repository, "add", "--", "calc.py")
        change_review.git(repository, "commit", "-qm", label)
        commits.append(change_review.git(repository, "rev-parse", "HEAD").decode().strip())
    before, after = commits
    for name, module in (
        ("examples/change_review.py", change_review),
        ("src/constructicon/api/change_review_advice.py", advice),
        ("src/constructicon/core/control.py", control),
        ("src/constructicon/core/identity.py", identity),
    ):
        target = repository / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(Path(module.__file__).read_bytes())
    change_review.git(repository, "add", "examples", "src")
    change_review.git(repository, "commit", "-qm", "pin preparation sources")
    controller = change_review.git(repository, "rev-parse", "HEAD").decode().strip()
    return repository, controller, before, after


def test_packet_uses_the_actual_summary_and_instruction_producers(source_world, tmp_path):
    repository, controller, before, after = source_world
    out = tmp_path / "packet"
    record = prepare(repository, controller, before, after, "calc.py", out)
    raw = (out / "summary.json").read_bytes()
    summary = advice.ChangeSummaryV2.model_validate_json(raw)
    bound = advice.bound_values(summary)
    assert record["summary_sha256"] == hashlib.sha256(raw).hexdigest()
    assert record["offline_pins"] == bound.projection()
    assert record["offline_pins_are_provisional"] is True
    assert record["execution_authorized"] is False
    assert record["change"] == {"before": before, "after": after, "path": "calc.py"}
    instruction = (out / "instruction.txt").read_bytes()
    assert instruction == bound.instruction.encode("utf-8")
    assert str(repository).encode() not in instruction and b"return sum" not in instruction
    assert b"\r" not in raw + instruction
    assert json.loads((out / "packet.json").read_bytes()) == record
    assert set(p.name for p in out.iterdir()) == {"summary.json", "instruction.txt", "packet.json"}


def test_an_occupied_output_is_never_replaced(source_world, tmp_path):
    out = tmp_path / "occupied"
    out.mkdir()
    (out / "keep").write_bytes(b"neighbor")
    with pytest.raises(FileExistsError):
        prepare(*source_world, "calc.py", out)
    assert {p.name: p.read_bytes() for p in out.iterdir()} == {"keep": b"neighbor"}


def test_selected_source_drift_refuses_before_claim(source_world, tmp_path):
    repository, _, before, after = source_world
    changed = repository / "src/constructicon/core/identity.py"
    changed.write_bytes(changed.read_bytes() + b"\n# different selected source\n")
    change_review.git(repository, "add", str(changed))
    change_review.git(repository, "commit", "-qm", "different identity source")
    controller = change_review.git(repository, "rev-parse", "HEAD").decode().strip()
    out = tmp_path / "refused"
    with pytest.raises(ValueError, match="imported source differs"):
        prepare(repository, controller, before, after, "calc.py", out)
    assert not out.exists()


def test_real_isolated_entry_prepares_and_refuses_reuse(source_world, tmp_path):
    repository, controller, before, after = source_world
    root = Path(__file__).resolve().parents[1]
    argv = [sys.executable, "-I", "-B", str(root / "scripts/ops/change_review_input.py"),
            "--repository", str(repository), "--controller", controller,
            "--before", before, "--after", after, "--path", "calc.py",
            "--out", str(tmp_path / "cli-packet")]
    runs = [subprocess.run(argv, cwd=tmp_path, stdin=subprocess.DEVNULL,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                           capture_output=True, timeout=30) for _ in range(2)]
    assert [(p.returncode, p.stderr) for p in runs] == [(0, b""), (1, b"")]
    assert json.loads(runs[0].stdout)["status"] == "prepared"
    assert json.loads(runs[1].stdout) == {
        "status": "refused", "reason": "consumer-input-unproved",
    }


@pytest.mark.parametrize("source_world, width", [("sha1", 40), ("sha256", 64)],
                         indirect=["source_world"])
def test_review_entries_require_repository_width_before_creating_state(
    source_world, width, tmp_path, monkeypatch, capsys,
):
    repository, controller, before, after = source_world
    assert len(controller) == len(before) == len(after) == width
    prefix_width = 40 if width == 64 else 12
    prefix = before[:prefix_width]
    # Git itself accepts this prefix. The review entries must refuse it.
    assert change_review.git(repository, "rev-parse", "--verify", prefix).strip() == before.encode()
    assert change_review.committed_blob_size(repository, before, "calc.py") == len(
        change_review.DEMO_BEFORE.encode()
    )
    with pytest.raises(ValueError, match="supply a full lowercase commit SHA"):
        change_review.committed_blob_size(repository, prefix, "calc.py")

    packet = tmp_path / "packet"
    for pins in ((controller[:prefix_width], before, after), (controller, prefix, after),
                 (controller, before, after[:prefix_width])):
        with pytest.raises(ValueError, match="supply a full lowercase commit SHA"):
            prepare(repository, *pins, "calc.py", packet)
        assert not packet.exists()
    assert prepare(repository, controller, before, after, "calc.py", packet)["change"] == {
        "before": before, "after": after, "path": "calc.py",
    }

    inventory_options = ["--repository", str(repository), "--after-commit", after]
    assert change_review_batch.main(
        ["inventory", *inventory_options, "--before-commit", before],
    ) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["before_commit"] == before and report["after_commit"] == after
    assert [file["path"] for file in report["files"]] == ["calc.py"]
    assert report["files"][0]["before"]["symbols"] == ["total"]
    assert report["files"][0]["after"]["symbols"] == ["count", "total"]

    state = tmp_path / "state"
    selection = [*inventory_options, "--before-commit", prefix]
    assert change_review_batch.main(
        ["--state", str(state), "inventory", *selection],
    ) == 1
    assert json.loads(capsys.readouterr().err)["error"].startswith("review_commit_invalid:")
    submit = ["--state", str(state), "submit", *selection, "--path", "calc.py", "--key", "test"]
    monkeypatch.setattr(sys, "argv", ["change_review", *submit])
    for cli in (change_review, change_review_batch):
        assert cli.main() == 1
        result = capsys.readouterr()
        assert result.out == ""
        assert json.loads(result.err)["error"].startswith("review_commit_invalid:")
        assert not state.exists()


def test_git_timeout_is_a_structured_refusal_at_review_entries(tmp_path, monkeypatch, capsys):
    run = subprocess.run
    repository = tmp_path / "private-repository"
    before, after = "1" * 40, "2" * 40
    out = tmp_path / "packet"
    state = tmp_path / "state"

    def slow_git(command, *, timeout, **kwargs):
        assert timeout == 15
        assert command[0] == "git"
        assert str(repository) in command
        if command[-2:] == ["rev-parse", "--show-object-format=storage"]:
            return subprocess.CompletedProcess(command, 0, stdout=b"sha1\n", stderr=b"")
        assert command[-3:] == ["cat-file", "-t", before]
        return run(
            [sys.executable, "-c", "import time; time.sleep(30)", *command],
            timeout=0.1, **kwargs,
        )

    monkeypatch.setattr(subprocess, "run", slow_git)
    assert main(["--repository", str(repository), "--controller", before,
                 "--before", before, "--after", after, "--path", "calc.py",
                 "--out", str(out)]) == 1
    packet_result = capsys.readouterr()
    assert packet_result.err == ""
    assert json.loads(packet_result.out) == {
        "status": "refused", "reason": "consumer-input-unproved",
    }
    assert not out.exists()

    monkeypatch.setattr(sys, "argv", [
        "change_review", "--state", str(state), "submit", "--repository", str(repository),
        "--before-commit", before, "--after-commit", after, "--path", "calc.py", "--key", "test",
    ])
    for cli in (change_review, change_review_batch):
        assert cli.main() == 1
        submit_result = capsys.readouterr()
        assert submit_result.out == ""
        assert json.loads(submit_result.err) == {"error": "review_git_timeout: cat-file timed out"}
        assert not state.exists()


class _FakeStdout:
    def __init__(self, data):
        self.data = data

    def read(self, size):
        return self.data[:size]


class _FakeProcess:
    """A child stepped by events: running until killed, or already exited."""

    def __init__(self, data, *, exited, killed_code):
        self.stdout = _FakeStdout(data)
        self.exited = exited
        self.killed_code = killed_code
        self.killed = threading.Event()
        self.settled = threading.Event()
        self.released = threading.Event()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def poll(self):
        if self.exited is not None:
            return self.exited
        return self.killed_code if self.killed.is_set() else None

    def kill(self):
        # Hold the deadline thread inside kill(), as a real kill can be when
        # the reader resumes: only what ran before it is visible to the caller.
        self.killed.set()
        self.settled.set()
        assert self.released.wait(10)

    def wait(self):
        if self.exited is not None:
            return self.exited
        assert self.killed.wait(10), "a running child was never killed"
        return self.killed_code


@pytest.fixture(params=[change_review, review_process])
def impl(request):
    return request.param


def _bounded_git(impl, tmp_path, monkeypatch, *, data=b"", exited=None, killed_code=-9, fires):
    process = _FakeProcess(data, exited=exited, killed_code=killed_code)

    class FakeTimer:
        def __init__(self, seconds, callback):
            assert seconds == 15

            def run():
                try:
                    callback()
                finally:
                    process.settled.set()

            self.thread = threading.Thread(target=run)

        def start(self):
            # Returns once the deadline has either finished or reached kill().
            if fires:
                self.thread.start()
                assert process.settled.wait(10)

        def cancel(self):
            process.released.set()

        def join(self):
            if fires:
                self.thread.join(10)
                assert not self.thread.is_alive()

    monkeypatch.setattr(impl.subprocess, "Popen", lambda *a, **k: process)
    monkeypatch.setattr(impl, "Timer", FakeTimer)
    return process, lambda: impl.git(tmp_path, "cat-file", "-t", "x", max_stdout=64)


def _refusal(call):
    with pytest.raises(ValueError) as caught:
        call()
    return str(caught.value)


@pytest.mark.parametrize("killed_code", [-9, 1, 0])
def test_bounded_git_killed_by_its_deadline_is_a_timeout(impl, tmp_path, monkeypatch, killed_code):
    # POSIX reports the signal, Windows reports 1, and a host that ignores
    # SIGCHLD can report 0: a killed read is never returned as output.
    process, call = _bounded_git(
        impl, tmp_path, monkeypatch, data=b"prefix", killed_code=killed_code, fires=True,
    )
    assert _refusal(call) == "review_git_timeout: cat-file timed out"
    assert process.killed.is_set()


def test_bounded_git_that_failed_before_its_deadline_is_a_failure(impl, tmp_path, monkeypatch):
    process, call = _bounded_git(impl, tmp_path, monkeypatch, exited=128, fires=True)
    assert _refusal(call) == "review_git_failed: cat-file exited 128"
    assert not process.killed.is_set()


def test_bounded_git_nonzero_exit_without_deadline_is_a_failure(impl, tmp_path, monkeypatch):
    _, call = _bounded_git(impl, tmp_path, monkeypatch, exited=128, fires=False)
    assert _refusal(call) == "review_git_failed: cat-file exited 128"


def test_bounded_git_that_finished_before_its_deadline_returns_output(impl, tmp_path, monkeypatch):
    process, call = _bounded_git(impl, tmp_path, monkeypatch, data=b"blob\n", exited=0, fires=True)
    assert call() == b"blob\n"
    assert not process.killed.is_set()


def test_bounded_git_oversize_output_refuses_before_deadline(impl, tmp_path, monkeypatch):
    _, call = _bounded_git(impl, tmp_path, monkeypatch, data=b"x" * 65, fires=True)
    assert _refusal(call) == "review_git_output_exceeded: bounded Git output exceeded"


def test_a_valid_wide_summary_is_an_opaque_instruction_bound_refusal(
    source_world, tmp_path, capsys,
):
    repository, controller, _, _ = source_world

    def functions(prefix, returned):
        return "\n".join(
            f"def {prefix}{'一' * 74}_{index:02}(): return {returned}"
            for index in range(25)
        )

    for label, source in (
        ("before", functions("共有", 1) + "\n" + functions("削除", 1)),
        ("after", functions("共有", 2) + "\n" + functions("追加", 2)),
    ):
        (repository / "calc.py").write_text(source, encoding="utf-8", newline="\n")
        change_review.git(repository, "add", "calc.py")
        change_review.git(repository, "commit", "-qm", label)
        commit = change_review.git(repository, "rev-parse", "HEAD").decode().strip()
        if label == "before":
            before = commit
        else:
            after = commit
    out = tmp_path / "too-wide"
    assert main(["--repository", str(repository), "--controller", controller,
                 "--before", before, "--after", after, "--path", "calc.py",
                 "--out", str(out)]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "status": "refused", "reason": "consumer-input-unproved",
    }
    assert not out.exists()
