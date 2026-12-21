"""The batch entry composes durable ordinary reviews without executing source."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from examples import change_review_batch as batch
from examples.change_review import (
    CHANNEL_ID,
    OPERATOR,
    SOURCE_BYTES,
    assemble,
    checked,
    git,
    register,
    wait_for,
)
from examples.change_review_inventory import MAX_INVENTORY_PATHS, bounded_patch
from scripts.ops.change_review_batch_prepare import prepare_batch_input

from constructicon.core.address import RunId
from constructicon.core.control import ChannelReplyResult, DetailChunk, DetailRef, command_id_for
from constructicon.core.graph import Graph
from constructicon.core.identity import canonical_json, digest
from constructicon.core.run import RunStatus
from constructicon.sdk.std import ADVISOR_COMPONENT

ROOT = Path(__file__).parents[2]


def entry(
    state: Path, *arguments: str, crash_at: str | None = None, crash_on: int = 1,
    wait_seconds: float | None = None,
) -> subprocess.CompletedProcess:
    command = [sys.executable, "-m", "examples.change_review_batch"]
    if crash_at is not None or wait_seconds is not None:
        # Replace only the existing fault probe or the app's observation deadline.
        code = """
import os
import examples.change_review as single
import examples.change_review_batch as batch
if os.environ['BATCH_REVIEW_WAIT_SECONDS']:
    batch.WAIT_SECONDS = float(os.environ['BATCH_REVIEW_WAIT_SECONDS'])
if os.environ['BATCH_REVIEW_CRASH_AT']:
    original = single.ControlPlane
    def injected(**kwargs):
        hits = 0
        def probe(name):
            nonlocal hits
            if name == os.environ['BATCH_REVIEW_CRASH_AT']:
                hits += 1
                if hits == int(os.environ['BATCH_REVIEW_CRASH_ON']):
                    os._exit(19)
        return original(**kwargs, command_ttl_s=0.01, fault_probe=probe)
    single.ControlPlane = injected
raise SystemExit(batch.main())
"""
        command = [sys.executable, "-c", code]
    return subprocess.run(
        [*command, "--state", str(state), *arguments],
        cwd=ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8",
             "BATCH_REVIEW_CRASH_AT": crash_at or "",
             "BATCH_REVIEW_CRASH_ON": str(crash_on),
             "BATCH_REVIEW_WAIT_SECONDS": "" if wait_seconds is None else str(wait_seconds)},
        stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
        timeout=90, check=False,
    )


def output(process: subprocess.CompletedProcess, *, returncode: int = 0) -> dict:
    assert process.returncode == returncode, (process.returncode, process.stdout, process.stderr)
    response = json.loads(process.stdout)
    assert len(process.stdout.encode("utf-8")) <= batch.MAX_RESPONSE_BYTES
    assert response["schema_version"] == 1
    assert response["run_id"] == response["result"]["run_id"]
    return response


def source_commits(
    root: Path, before: dict[str, bytes], after: dict[str, bytes],
) -> tuple[Path, str, str]:
    repository = root / "source"
    repository.mkdir()
    git(repository, "init", "--quiet")
    commits = []
    previous: set[str] = set()
    for files in (before, after):
        removed = sorted(previous - files.keys())
        if removed:
            git(repository, "rm", "--quiet", "--", *removed)
        for name, raw in files.items():
            path = repository / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        if files:
            git(repository, "add", "--", *files)
        git(repository, "-c", "user.name=Example", "-c", "user.email=example@example.invalid",
            "commit", "--quiet", "--allow-empty", "-m", "fixture")
        commits.append(git(repository, "rev-parse", "HEAD").decode("ascii").strip())
        previous = set(files)
    return repository, commits[0], commits[1]


def inventory_entry(
    repository: Path, before: str, after: str, *options: str, diff: str | None = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "examples.change_review_batch", *options, "inventory",
         "--repository", str(repository), "--before-commit", before, "--after-commit", after,
         *([] if diff is None else ["--local-diff", diff])],
        cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=False,
    )


def test_inventory_uses_literal_committed_paths_and_distinguishes_directory(tmp_path, monkeypatch):
    repository, before, after = source_commits(
        tmp_path,
        {"deleted.py": b"pass\n", "encoding.py": b"pass\n", "module.py/data.txt": b"x",
         "nested/[first].py": b"def previous(): pass\n", "syntax.py": b"pass\n"},
        {"encoding.py": b"\xff", "module.py": b"# Present but no public definitions\n",
         "nested/[first].py": b"async def current(): return '\\q'\n", "empty.py": b"",
         "sibling/new.py": b"", "syntax.py": b"def broken(:\n"},
    )
    (repository / "nested/[first].py").write_bytes(b"def dirty(): pass\n")
    state = tmp_path / "unused-state"
    result = inventory_entry(repository, before, after, "--state", str(state))
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["tests_executed"] is False
    assert report["rename_detection"] is False
    assert report["review_submitted"] is False
    assert [item["path"] for item in report["files"]] == [
        "deleted.py", "empty.py", "encoding.py", "module.py", "nested/[first].py",
        "sibling/new.py", "syntax.py",
    ]
    _, empty, _, directory, modified, _, _ = report["files"]
    assert empty["change"] == "added"
    assert empty["before"]["status"] == "absent" and empty["before"]["symbols"] is None
    assert empty["after"]["status"] == "empty" and empty["after"]["symbols"] == []
    assert directory["change"] == "two_sided"
    assert directory["before"]["status"] == "skipped"
    assert directory["before"]["mode"] == "040000"
    assert directory["before"]["reason"] == "unsupported_mode"
    assert directory["after"]["status"] == "inspected" and directory["after"]["symbols"] == []
    assert modified["before"]["symbols"] == ["previous"]
    assert modified["after"]["symbols"] == ["current"]
    assert not state.exists()
    for warning_filter in ("always", "error"):
        monkeypatch.setenv("PYTHONWARNINGS", warning_filter)
        subdirectory = inventory_entry(repository / "nested", before, after)
        assert subdirectory.returncode == 0 and subdirectory.stderr == b""
        assert json.loads(subdirectory.stdout) == report
    text = inventory_entry(repository, before, after, "--format", "text")
    assert text.returncode == 0, text.stderr
    assert b"rename_detection: false\nreview_submitted: false\n" in text.stdout
    assert (
        b'deleted: "deleted.py"\n  two-sided batch input excluded: after: absent\n'
        b'  --format text inventory --local-diff <path>' in text.stdout
    )
    assert b'added: "empty.py"\n  two-sided batch input excluded: before: absent\n' in text.stdout
    assert b"--allow-local-patch" not in text.stdout
    assert (b'two_sided: "module.py"\n  two-sided batch input excluded: before: unsupported_mode\n'
            in text.stdout)
    assert (b'two_sided: "nested/[first].py"\n'
            b'  two-sided batch input: no source-side exclusion found\n' in text.stdout)
    assert (b'two_sided: "encoding.py"\n  two-sided batch input excluded: after: invalid_utf8\n'
            in text.stdout)
    assert (b'two_sided: "syntax.py"\n'
            b'  two-sided batch input: no source-side exclusion found\n' in text.stdout)
    assert b'"symbols": ["current"]' in text.stdout


def test_local_diff_is_literal_bounded_and_separate_from_submission(tmp_path):
    path = "nested/[a].py"
    prefix = b"# padding\n" * 4000
    repository, before, after = source_commits(
        tmp_path, {path: prefix + b"x = 1\n", "old.py": b"lost = 3\n"},
        {path: prefix + b"x = 2\n", "nested/a.py": b"other = 23\n",
         "added.py": b"# \x1b[31m\n", "big.py": b"#" * 4097},
    )
    (repository / path).write_bytes(b"dirty = 1\n")
    state = tmp_path / "unused"

    def show(name):
        return inventory_entry(repository / "nested", before, after, "--format", "text",
                               "--state", str(state), diff=name)

    result = show(path)
    assert result.returncode == 0, result.stderr
    assert b"source_bytes_exceeded" in result.stdout and b"review_submitted: false" in result.stdout
    assert b"-x = 1" in result.stdout and b"+x = 2" in result.stdout
    assert b"dirty =" not in result.stdout and b"other =" not in result.stdout
    assert b"-lost = 3" in show("old.py").stdout
    added = show("added.py")
    assert b"\\x1b" in added.stdout and b"\x1b" not in added.stdout
    for name, reason in (("big.py", b"review_git_output_exceeded"),
                         ("missing.py", b"inventory_diff_path")):
        refused = show(name)
        assert refused.returncode == 1 and not refused.stdout and reason in refused.stderr
    machine = inventory_entry(repository, before, after, diff=path)
    assert machine.returncode == 2 and not machine.stdout
    assert not state.exists()


def test_inventory_refuses_a_bound_overflow_and_non_commit_oid(tmp_path):
    repository, before, after = source_commits(
        tmp_path, {}, {f"file{index}.py": b"" for index in range(MAX_INVENTORY_PATHS + 1)},
    )
    result = inventory_entry(repository, before, after)
    assert result.returncode == 1 and result.stdout == b""
    assert b"inventory_path_count_exceeded" in result.stderr
    tree = git(repository, "rev-parse", "HEAD^{tree}").decode("ascii").strip()
    wrong_type = inventory_entry(repository, before, tree)
    assert wrong_type.returncode == 1 and wrong_type.stdout == b""
    assert b"review_commit_invalid" in wrong_type.stderr
    same_commit = inventory_entry(repository, after, after)
    assert same_commit.returncode == 0, same_commit.stderr
    assert json.loads(same_commit.stdout)["files"] == []
    with pytest.raises(ValueError, match="review_git_output_exceeded"):
        git(repository, "ls-tree", "-z", after, max_stdout=1)


def submit_arguments(
    repository: Path, before: str, after: str, paths: tuple[str, ...], *, key: str = "batch-1",
) -> tuple[str, ...]:
    return ("submit", "--repository", str(repository), "--before-commit", before,
            "--after-commit", after, *(arg for path in paths for arg in ("--path", path)),
            "--key", key)


def by_path(response: dict) -> dict[str, dict]:
    return {file["path"]: file for file in response["files"]}


def assert_public_result(state: Path, response: dict) -> None:
    _, control = assemble(state / "review.db")
    retained = checked(control.runs_result(OPERATOR, RunId(response["run_id"])))
    # Metering belongs to the root run and is retained exactly once, unchanged.
    assert response["result"] == retained.model_dump(mode="json")
    assert response["result"]["result_schema_version"] == 3
    assert "metering" not in response
    for file in response["files"]:
        assert file["usage"] == {
            "coverage": "unknown", "reason": "run metering is not attributed per file",
        }


def test_fresh_cli_batch_keeps_each_review_separate_and_replays_the_whole_run(
    tmp_path: Path,
) -> None:
    marker = tmp_path / "source-was-executed"
    attack = (f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n"
              "def new_alpha(): return 2\n").encode()
    repository, before, after = source_commits(
        tmp_path,
        {"alpha.py": b"def old_alpha(): return 1\n", "nested/beta.py": b"def beta(): pass\n"},
        {"alpha.py": attack, "nested/beta.py": b"def broken(:\n"},
    )
    state = tmp_path / "state"
    submitted = output(entry(state, *submit_arguments(
        repository, before, after, ("nested/beta.py", "alpha.py"),
    )))
    assert submitted["result"]["status"] == "parked"
    assert submitted["mapping_status"] == "complete" and submitted["partial"] is False
    assert [file["path"] for file in submitted["files"]] == ["alpha.py", "nested/beta.py"]
    files = by_path(submitted)
    alpha, beta = files["alpha.py"], files["nested/beta.py"]
    assert alpha["file_id"] != beta["file_id"]
    assert alpha["request"]["message_id"] != beta["request"]["message_id"]
    assert all(file["status"] == "parked" for file in files.values())
    assert alpha["analysis"]["symbols"] == {
        "added": ["new_alpha"], "removed": ["old_alpha"], "changed": [],
    }
    assert beta["analysis"]["comparison_available"] is False
    assert beta["analysis"]["syntax_errors"] == {"after": "line 1: SyntaxError"}
    assert beta["analysis"]["symbols"] == beta["analysis"]["counts"] == {}
    assert all(file["analysis"]["tests_executed"] is False for file in files.values())
    assert not marker.exists()
    assert_public_result(state, submitted)

    replay = output(entry(state, *submit_arguments(
        repository / ".." / "source", before, after, ("alpha.py", "nested/beta.py"),
    )))
    assert replay["run_id"] == submitted["run_id"]
    assert replay["submission"]["command"]["replayed"] is True
    assert replay["result"] == submitted["result"]
    system, control = assemble(state / "review.db")
    assert checked(control.runs_list(OPERATOR)).page.count == 1
    manifest = system.manifest_for_run(RunId(submitted["run_id"]))
    assert len(manifest.source_graph.nodes) == 2
    assert all(isinstance(node.body, Graph) for node in manifest.source_graph.nodes)
    assert {item.component for item in manifest.resolved_components} == {
        "example/prepare-python-review", ADVISOR_COMPONENT,
    }
    assert len(manifest.resolved_components) == 4
    assert system.describe().components == ()
    inputs = system.inputs_for_run(RunId(submitted["run_id"]))
    assert len(inputs) == 2 and "Path(" not in json.dumps(inputs)
    assert {change["after_ref"]["commit"] for change in inputs.values()} == {after}
    assert {change["after_ref"]["repository"] for change in inputs.values()} == {
        str(repository.resolve()),
    }
    for file in files.values():
        request = system._journal.channel_message(
            channel_id=CHANNEL_ID, message_id=file["request"]["message_id"],
        )
        assert request is not None
        assert request.envelope.run_id == submitted["run_id"]
        assert request.envelope.path.scope.segments == (
            batch.ROOT_NAME, file["file_id"], "review",
        )
        assert request.envelope.payload["analysis"] == inputs[f"change_{file['file_id']}"]
        assert request.recipient_actor_id == OPERATOR.actor_id

    conflict = entry(state, *submit_arguments(repository, before, before, ("alpha.py",)))
    assert conflict.returncode == 1
    assert "control.idempotency.conflict" in conflict.stderr
    run_id = submitted["run_id"]
    missing = entry(state, "reply", "--run-id", run_id, "--file-id", "file_" + "0" * 64,
                    "--advice", "Do not route this.", "--key", "bad-membership")
    assert missing.returncode == 1
    assert "batch_file" in json.loads(missing.stderr)["error"]
    observed = output(entry(state, "status", "--run-id", run_id))
    assert observed["result"] == submitted["result"]
    assert [file["reply"] for file in observed["files"]] == [None, None]

    reply_args = ("reply", "--run-id", run_id, "--file-id", alpha["file_id"],
                  "--advice", "Alpha needs a regression test.", "--key", "alpha-advice")
    answered = output(entry(state, *reply_args))
    answer_files = by_path(answered)
    assert answered["result"]["status"] == "parked"
    assert answer_files["alpha.py"]["status"] == "succeeded"
    assert answer_files["alpha.py"]["advice"]["advice"] == "Alpha needs a regression test."
    assert answer_files["alpha.py"]["advice"]["actor_id"] == OPERATOR.actor_id
    assert answered["reply"]["request_id"] == alpha["request"]["message_id"]
    assert answer_files["nested/beta.py"]["status"] == "parked"
    assert answer_files["nested/beta.py"]["advice"] is None
    assert answer_files["nested/beta.py"]["request"]["message_id"] == beta["request"]["message_id"]
    assert answer_files["nested/beta.py"]["request"]["acknowledged"] is False
    replay_reply = output(entry(state, *reply_args))
    assert replay_reply["reply"]["command"]["replayed"] is True
    assert replay_reply["result"] == answered["result"]
    changed_reply = entry(state, *("Different advice." if arg == "Alpha needs a regression test."
                                  else arg for arg in reply_args))
    assert changed_reply.returncode == 1
    assert "control.idempotency.conflict" in changed_reply.stderr
    crosswire = entry(state, *(beta["file_id"] if arg == alpha["file_id"] else arg
                              for arg in reply_args))
    assert crosswire.returncode == 1 and "control.idempotency.conflict" in crosswire.stderr

    finished = output(entry(state, "reply", "--run-id", run_id, "--file-id", beta["file_id"],
                            "--advice", "Fix beta syntax first.", "--key", "beta-advice"))
    assert finished["result"]["status"] == "succeeded"
    assert all(file["status"] == "succeeded" for file in finished["files"])
    assert by_path(finished)["nested/beta.py"]["advice"]["advice"] == "Fix beta syntax first."
    assert by_path(finished)["nested/beta.py"]["analysis"] == beta["analysis"]
    assert_public_result(state, finished)
    assert output(entry(state, "status", "--run-id", run_id))["result"] == finished["result"]
    assert not marker.exists()
    assert checked(control.runs_list(OPERATOR)).page.count == 1


@pytest.mark.parametrize(
    "seam", ["after_plan", "after_domain_mutation", "after_command_completion"],
)
def test_reply_process_death_has_durable_evidence_and_status_never_recovers(
    tmp_path: Path, seam: str,
) -> None:
    repository, before, after = source_commits(
        tmp_path, {"a.py": b"", "b.py": b""},
        {"a.py": b"def a(): pass\n", "b.py": b"def b(): pass\n"},
    )
    state = tmp_path / "state"
    submitted = output(entry(state, *submit_arguments(repository, before, after, ("a.py", "b.py"))))
    run_id = submitted["run_id"]
    first = by_path(submitted)["a.py"]
    arguments = ("reply", "--run-id", run_id, "--file-id", first["file_id"],
                 "--advice", "Retain this exact reply.", "--key", "crashed-reply")
    died = entry(state, *arguments, crash_at=f"channels_reply.{seam}")
    assert died.returncode == 19, (died.returncode, died.stdout, died.stderr)
    system, control = assemble(state / "review.db")
    journal = system._journal
    command_id = command_id_for(OPERATOR.actor_id, "channels_reply", "crashed-reply")
    command = journal.command(command_id)
    assert command is not None and command.plan is not None
    assert command.state == ("committed" if seam == "after_command_completion" else "prepared")
    assert checked(control.commands_status(OPERATOR, command_id)).state == command.state
    stored_reply = journal.channel_reply_for(
        channel_id=CHANNEL_ID, request_id=first["request"]["message_id"],
    )
    if seam == "after_plan":
        assert stored_reply is None
        assert command.plan["plan"]["kind"] == "channel_reply"
    else:
        assert stored_reply is not None
        assert stored_reply.envelope.payload["advice"] == "Retain this exact reply."
        writer = journal.channel_message_writer(message_id=stored_reply.message_id)
        assert writer is not None and writer.command_id == command_id
    assert checked(control.runs_status(OPERATOR, RunId(run_id))).status is RunStatus.PARKED
    events_before = journal.events(RunId(run_id))
    observed = output(entry(state, "status", "--run-id", run_id))
    assert observed["result"]["status"] == "parked"
    assert by_path(observed)["a.py"]["status"] == (
        "parked" if seam == "after_plan" else "reply_recorded"
    )
    assert by_path(observed)["b.py"]["status"] == "parked"
    assert journal.events(RunId(run_id)) == events_before
    assert journal.command(command_id) == command

    resumed = output(entry(state, *arguments))
    assert by_path(resumed)["a.py"]["status"] == "succeeded"
    assert by_path(resumed)["b.py"]["status"] == "parked"
    assert resumed["reply"]["command"]["command_id"] == command_id
    assert resumed["reply"]["command"]["replayed"] is (seam == "after_command_completion")
    assert by_path(resumed)["a.py"]["advice"]["advice"] == "Retain this exact reply."
    if stored_reply is not None:
        assert resumed["reply"]["message_id"] == str(stored_reply.message_id)
    finished = output(entry(
        state, "reply", "--run-id", run_id, "--file-id", by_path(resumed)["b.py"]["file_id"],
        "--advice", "Second file only.", "--key", "second-reply",
    ))
    assert finished["result"]["status"] == "succeeded"
    assert_public_result(state, finished)
    assert checked(control.runs_list(OPERATOR)).page.count == 1
    events = journal.events(RunId(run_id))
    resolutions = system.manifest_for_run(RunId(run_id)).resolved_components
    inspect_paths = {item.scope for item in resolutions
                     if item.component == "example/prepare-python-review"}
    assert len(inspect_paths) == 2
    assert all(sum(event.kind == "NodeCompleted" and event.path is not None
                   and event.path.scope == path for event in events) == 1
               for path in inspect_paths)
    assert sum(event.kind == "RunSucceeded" for event in events) == 1
    assert len({row.message_id for row in [
        journal.channel_reply_for(channel_id=CHANNEL_ID, request_id=file["request"]["message_id"])
        for file in submitted["files"]
    ] if row is not None}) == 2


@pytest.fixture
def batch_reply_input(tmp_path: Path) -> tuple[Path, dict, list[dict[str, str]], Path]:
    repository, before, after = source_commits(
        tmp_path, {"a.py": b"", "b.py": b""},
        {"a.py": b"def a(): pass\n", "b.py": b"def b(): pass\n"},
    )
    state = tmp_path / "state"
    submitted = output(entry(state, *submit_arguments(repository, before, after, ("a.py", "b.py"))))
    files = by_path(submitted)
    replies = [
        {"file_id": files["b.py"]["file_id"], "advice": "Review b first.", "key": "reply-b"},
        {"file_id": files["a.py"]["file_id"], "advice": "Review a next.", "key": "reply-a"},
    ]
    path = tmp_path / "replies.json"
    path.write_text(json.dumps(replies), encoding="utf-8")
    return state, submitted, replies, path


def test_reply_many_replays_committed_item_after_process_death(batch_reply_input) -> None:
    state, submitted, replies, path = batch_reply_input
    run_id = submitted["run_id"]
    arguments = ("reply-many", "--run-id", run_id, "--replies", str(path))
    died = entry(state, *arguments, crash_at="channels_reply.after_command_completion")
    assert died.returncode == 19, (died.returncode, died.stdout, died.stderr)
    assert died.stdout == ""

    system, _ = assemble(state / "review.db")
    journal = system._journal
    files = {file["file_id"]: file for file in submitted["files"]}
    first, second = replies
    first_command = command_id_for(OPERATOR.actor_id, "channels_reply", first["key"])
    second_command = command_id_for(OPERATOR.actor_id, "channels_reply", second["key"])
    committed = journal.command(first_command)
    assert committed is not None and committed.state == "committed"
    assert journal.command(second_command) is None
    stored = journal.channel_reply_for(
        channel_id=CHANNEL_ID, request_id=files[first["file_id"]]["request"]["message_id"],
    )
    assert stored is not None
    assert stored.envelope.payload["advice"] == first["advice"]
    assert journal.channel_reply_for(
        channel_id=CHANNEL_ID, request_id=files[second["file_id"]]["request"]["message_id"],
    ) is None

    resumed = output(entry(state, *arguments))
    assert resumed["result"]["status"] == "succeeded"
    assert resumed["wait_status"] == "settled"
    returned_ids = [reply["file_id"] for reply in resumed["replies"]]
    assert returned_ids == [item["file_id"] for item in replies]
    assert resumed["replies"][0]["message_id"] == str(stored.message_id)
    observed = {file["file_id"]: file for file in resumed["files"]}
    for item, reply, replayed in zip(replies, resumed["replies"], (True, False), strict=True):
        file_id = item["file_id"]
        result = ChannelReplyResult.model_validate(
            {name: value for name, value in reply.items() if name != "file_id"},
        )
        command_id = command_id_for(OPERATOR.actor_id, "channels_reply", item["key"])
        assert result.command.command_id == command_id
        assert result.command.replayed is replayed
        assert str(result.request_id) == files[file_id]["request"]["message_id"]
        assert str(result.message_id) == observed[file_id]["reply"]["message_id"]
        assert observed[file_id]["advice"]["advice"] == item["advice"]
        assert observed[file_id]["advice"]["actor_id"] == OPERATOR.actor_id
        writer = journal.channel_message_writer(message_id=result.message_id)
        assert writer is not None and writer.command_id == result.command.command_id

    events = journal.events(RunId(run_id))
    replay = output(entry(state, *arguments))
    assert replay["result"] == resumed["result"]
    for previous, again in zip(resumed["replies"], replay["replies"], strict=True):
        assert again == {**previous, "command": {**previous["command"], "replayed": True}}
    assert journal.events(RunId(run_id)) == events
    assert_public_result(state, resumed)


def test_reply_many_recovers_an_interior_reply_recorded_before_completion(tmp_path: Path) -> None:
    paths = ("c.py", "b.py", "a.py")
    repository, before, after = source_commits(
        tmp_path, dict.fromkeys(paths, b""),
        {name: f"x = {i}\n".encode() for i, name in enumerate(paths)},
    )
    state = tmp_path / "state"
    submitted = output(entry(state, *submit_arguments(repository, before, after, paths)))
    run_id = submitted["run_id"]
    files = by_path(submitted)
    replies = [
        {"file_id": files[name]["file_id"], "advice": f"Review {name}.", "key": f"reply-{name}"}
        for name in paths
    ]
    path = tmp_path / "replies.json"
    path.write_text(json.dumps(replies), encoding="utf-8")
    arguments = ("reply-many", "--run-id", run_id, "--replies", str(path))
    db = state / "review.db"

    def snapshot(database: Path) -> tuple[str, ...]:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as connection:
            return tuple(sorted(connection.iterdump()))

    original_effects = [row for row in snapshot(db) if row.startswith('INSERT INTO "effects"')]
    assert len(original_effects) == len(paths)
    died = entry(state, *arguments, crash_at="channels_reply.after_domain_mutation", crash_on=2)
    assert died.returncode == 19 and died.stdout == "", (died.returncode, died.stdout, died.stderr)
    system, control = assemble(db)
    journal = system._journal
    command_ids = [command_id_for(OPERATOR.actor_id, "channels_reply", row["key"])
                   for row in replies]
    first, interior, last = (journal.command(identity) for identity in command_ids)
    assert first is not None and first.state == "committed"
    assert interior is not None and interior.state == "prepared" and interior.plan is not None
    assert last is None
    request_ids = [files[name]["request"]["message_id"] for name in paths]
    stored = [journal.channel_reply_for(channel_id=CHANNEL_ID, request_id=identity)
              for identity in request_ids]
    assert stored[2] is None
    stored_ids = []
    for message, row, command_id in zip(stored[:2], replies[:2], command_ids[:2], strict=True):
        assert message is not None
        assert message.envelope.payload["advice"] == row["advice"]
        writer = journal.channel_message_writer(message_id=message.message_id)
        assert writer is not None and writer.command_id == command_id
        stored_ids.append(str(message.message_id))

    # A conflicting retry gets its own copy because opening the worker can
    # consume an already-recorded reply even when this invocation refuses.
    conflict_state = tmp_path / "conflict"
    conflict_state.mkdir()
    conflict_db = conflict_state / db.name
    with closing(sqlite3.connect(db)) as source, closing(sqlite3.connect(conflict_db)) as target:
        source.backup(target)
    changed = [replies[0], {**replies[1], "advice": "Changed interior reply."}, replies[2]]
    path.write_text(json.dumps(changed), encoding="utf-8")
    refused = entry(conflict_state, *arguments)
    assert refused.returncode == 1 and refused.stdout == ""
    assert "control.idempotency.conflict" in json.loads(refused.stderr)["error"]
    prefixes = ('INSERT INTO "channel_messages"', 'INSERT INTO "commands"', 'INSERT INTO "effects"')
    assert [row for row in snapshot(conflict_db) if row.startswith(prefixes)] == [
        row for row in snapshot(db) if row.startswith(prefixes)
    ]

    path.write_text(json.dumps(replies), encoding="utf-8")
    resumed = output(entry(state, *arguments))
    assert resumed["run_id"] == run_id and resumed["result"]["status"] == "succeeded"
    returned = resumed["replies"]
    assert [item["request_id"] for item in returned] == request_ids
    assert [item["file_id"] for item in returned] == [row["file_id"] for row in replies]
    assert [item["command"]["command_id"] for item in returned] == list(map(str, command_ids))
    assert [item["command"]["replayed"] for item in returned] == [True, False, False]
    assert [item["message_id"] for item in returned[:2]] == stored_ids
    assert [by_path(resumed)[name]["advice"]["advice"] for name in paths] == [
        row["advice"] for row in replies
    ]
    assert checked(control.runs_list(OPERATOR)).page.count == 1
    final = snapshot(db)
    assert [row for row in final if row.startswith('INSERT INTO "effects"')] == original_effects
    assert sum(row.startswith('INSERT INTO "channel_messages"') for row in final) == 2 * len(paths)
    replay = output(entry(state, *arguments))
    assert replay == {**resumed, "replies": [
        {**item, "command": {**item["command"], "replayed": True}} for item in returned
    ]}
    assert snapshot(db) == final


def test_reply_many_preflights_every_item_before_writing(batch_reply_input) -> None:
    state, submitted, replies, path = batch_reply_input
    run_id = submitted["run_id"]
    arguments = ("reply-many", "--run-id", run_id, "--replies", str(path))
    system, _ = assemble(state / "review.db")
    journal = system._journal
    before = journal.events(RunId(run_id))
    first, second = replies
    for invalid, error in (
        ({**second, "advice": 123}, "batch_replies_invalid"),
        ({**second, "unexpected": "field"}, "batch_replies_invalid"),
        ({**second, "file_id": first["file_id"]}, "batch_replies_duplicate"),
        ({**second, "file_id": "file_" + "0" * 64}, "batch_file_unknown"),
        ({**second, "key": first["key"]}, "batch_replies_duplicate"),
        ({**second, "advice": "é" * (batch.MAX_ADVICE_BYTES // 2 + 1)},
         "batch_advice_bytes_exceeded"),
    ):
        path.write_text(json.dumps([first, invalid], ensure_ascii=False), encoding="utf-8")
        refused = entry(state, *arguments)
        assert refused.returncode == 1 and refused.stdout == "", (invalid, refused.stderr)
        assert json.loads(refused.stderr)["error"].startswith(error + ":")
        assert journal.events(RunId(run_id)) == before
        for item in replies:
            command_id = command_id_for(OPERATOR.actor_id, "channels_reply", item["key"])
            assert journal.command(command_id) is None
        for file in submitted["files"]:
            assert journal.channel_reply_for(
                channel_id=CHANNEL_ID, request_id=file["request"]["message_id"],
            ) is None


def test_final_file_preflight_failure_creates_no_state(tmp_path: Path) -> None:
    repository, before, after = source_commits(
        tmp_path, {"a.py": b"", "z.py": b""},
        {"a.py": b"def valid(): pass\n", "z.py": b"\xff"},
    )
    state = tmp_path / "state"
    refused = entry(state, *submit_arguments(repository, before, after, ("a.py", "z.py")))
    assert refused.returncode == 1
    assert json.loads(refused.stderr)["error"]
    assert not state.exists()


@pytest.mark.parametrize("side", ["before", "after"])
def test_oversized_git_blob_identifies_the_file_and_revision_without_creating_state(
    tmp_path: Path, side: str,
) -> None:
    path = "nested/z oversized.py"
    oversized = b"#" + "\N{SNOWMAN}".encode("utf-8") * (SOURCE_BYTES // 3 + 1)
    at_limit = b"#" * SOURCE_BYTES
    repository, before, after = source_commits(
        tmp_path, {"a.py": at_limit, path: oversized if side == "before" else b""},
        {"a.py": b"pass\n", path: oversized if side == "after" else b""},
    )
    assert len(batch.prepare_batch(repository, before, after, ("a.py",))) == 1

    text = inventory_entry(repository, before, after, "--format", "text")
    assert text.returncode == 0, text.stderr
    assert (b'two_sided: "a.py"\n  two-sided batch input: no source-side exclusion found\n'
            in text.stdout)
    assert (
        f'two_sided: "{path}"\n  two-sided batch input excluded: {side}: source_bytes_exceeded\n'
        '  submit --allow-local-patch: partial review if'.encode() in text.stdout
    )

    state = tmp_path / "state"
    refused = entry(state, *submit_arguments(repository, before, after, ("a.py", path)))
    revision = before if side == "before" else after
    assert refused.returncode == 1
    assert refused.stdout == ""
    assert json.loads(refused.stderr)["error"] == (
        f'source_bytes_exceeded: "{path}" at {side} revision {revision} '
        f"is {len(oversized)} bytes (maximum {SOURCE_BYTES} bytes per file); "
        "batch refused before submission"
    )
    assert not state.exists()


def test_opt_in_retains_only_patch_evidence_and_accepts_a_human_reply(tmp_path: Path) -> None:
    path = "nested/[é].py"
    padding = b"# padding\n" * (SOURCE_BYTES // 10 + 2)
    repository, before, after = source_commits(
        tmp_path,
        {path: padding + b"answer = 'sentinel-before'\n", "small.py": b"def f(): return 0\n"},
        {path: padding + b"answer = 'sentinel-after'\n", "small.py": b"def f(): return 1\n"},
    )
    (repository / path).write_bytes(b"dirty-worktree\n")
    state = tmp_path / "state"
    arguments = (*submit_arguments(repository, before, after, (path, "small.py")),
                 "--allow-local-patch")
    submitted = output(entry(state, *arguments))
    patch, small = (by_path(submitted)[name] for name in (path, "small.py"))
    assert submitted["result"]["status"] == "parked"
    assert patch["evidence_partial"] is True and "evidence_partial" not in small
    evidence = patch["analysis"]
    assert evidence["before_ref"]["commit"] == before
    assert evidence["after_ref"]["commit"] == after
    assert evidence["after_ref"]["paths"] == [path]
    assert evidence["before_blob"] == git(
        repository, "rev-parse", f"{before}:{path}",
    ).decode("ascii").strip()
    assert evidence["after_blob"] == git(
        repository, "rev-parse", f"{after}:{path}",
    ).decode("ascii").strip()
    raw = bounded_patch(repository, before, after, path, retained=True)
    assert evidence["patch_sha256"] == hashlib.sha256(raw).hexdigest()
    assert evidence["patch_bytes"] == len(raw)
    assert evidence["tests_executed"] is False
    assert "counts" not in evidence and "symbols" not in evidence

    run_id = submitted["run_id"]
    file_id = patch["file_id"]
    status = ("status", "--run-id", run_id)
    seen = output(entry(state, *status))
    assert by_path(seen)[path]["analysis"] == evidence
    replay = output(entry(state, *arguments))
    assert replay["run_id"] == run_id and replay["submission"]["command"]["replayed"]
    report = entry(state, "--format", "text", *status)
    assert report.returncode == 0, report.stderr
    assert "evidence_partial: true" in report.stdout and evidence["patch_sha256"] in report.stdout
    for durable_or_public in (json.dumps(submitted).encode(), (state / "review.db").read_bytes(),
                              report.stdout.encode()):
        assert b"sentinel-before" not in durable_or_public
        assert b"sentinel-after" not in durable_or_public
    show = ("--format", "text", *status, "--local-diff", file_id)
    displayed = entry(state, *show)
    assert displayed.returncode == 0, displayed.stderr
    assert "sentinel-before" in displayed.stdout and "sentinel-after" in displayed.stdout
    assert "dirty-worktree" not in displayed.stdout
    git(repository, "config", "core.quotePath", "false")
    refused = entry(state, *show)
    assert refused.returncode == 1 and not refused.stdout
    assert "batch_patch_mismatch" in refused.stderr
    json_display = entry(state, *status, "--local-diff", file_id)
    assert json_display.returncode == 2 and not json_display.stdout

    system, control = assemble(state / "review.db")
    native_out = tmp_path / "native"
    try:
        with pytest.raises(ValueError, match="batch_patch_human_only"):
            prepare_batch_input(
                system, control, run_id=RunId(run_id), file_id=file_id, controller=after,
                controller_repository=repository, out=native_out,
            )
        assert not native_out.exists()
    finally:
        asyncio.run(control.shutdown())

    for item in (patch, small):
        command = ("reply", "--run-id", run_id, "--file-id", item["file_id"],
                   "--key", item["file_id"], "--advice", "Add an input boundary test.")
        replied = output(entry(state, *command))
        assert by_path(replied)[item["path"]]["status"] == "succeeded"
        if item is patch:
            patch_reply = replied["reply"]
    assert replied["result"]["status"] == "succeeded"
    assert by_path(replied)[path]["evidence_partial"] is True
    assert replied["result"]["metering"]["attempt_count"] == 0
    # An otherwise corresponding reply is insufficient for a native handback.
    meter = replied["result"]["metering"]
    report = {
        "schema_version": 1, "file_id": file_id, "request_id": patch_reply["request_id"],
        "binding_sha256": "0" * 64, "reply_command": patch_reply,
        "batch_root": {"run_id": run_id, "status": "succeeded", "metering": meter},
        "native_window": {
            "run_id": "run-" + "0" * 32, "window": "0" * 32,
            "accepted_read_sha256": "0" * 64, "approval_sha256": "0" * 64, "approval_slot": None,
            "summary_sha256": "0" * 64, "instruction_digest": "sha256:" + "0" * 64,
            "metering": meter,
        },
        "wait_status": "settled", "partial": False, "usage_relation": "separate_not_attributed",
    }
    raw_report = canonical_json(report).encode("utf-8")
    report_path = tmp_path / "handback.json"
    report_path.write_bytes(raw_report)
    refused_handback = entry(
        state, *status, "--handback", str(report_path),
        "--handback-sha256", hashlib.sha256(raw_report).hexdigest(),
    )
    assert refused_handback.returncode == 1 and not refused_handback.stdout
    assert "batch_patch_human_only" in refused_handback.stderr


@pytest.mark.parametrize(("replacement", "refusal"), [
    (b"#" * 4_097, "review_git_output_exceeded"),
    (b"\0binary", "inventory_diff_unavailable"),
    (b"\xff\n", "inventory_diff_invalid_utf8"),
    (b"same\n", "inventory_diff_unavailable"),
    (None, "review_source_invalid"),
])
def test_local_patch_opt_in_refuses_before_creating_state(tmp_path, replacement, refusal):
    path = "large.py"
    padding = b"# padding\n" * (SOURCE_BYTES // 10 + 2)
    repository, before, after = source_commits(
        tmp_path, {path: padding + b"same\n"},
        {path: padding + replacement} if replacement is not None else {},
    )
    state = tmp_path / "state"
    result = entry(state, *submit_arguments(repository, before, after, (path,)),
                   "--allow-local-patch")
    assert result.returncode == 1 and not result.stdout
    assert refusal in result.stderr
    assert not state.exists()


def test_batch_reports_all_oversized_git_blobs_before_submission(tmp_path: Path) -> None:
    at_limit = b"#" * SOURCE_BYTES
    repository, before, after = source_commits(
        tmp_path,
        {"a.py": at_limit, "b.py": at_limit + b"b", "nested/z.py": b""},
        {"a.py": at_limit, "b.py": at_limit + b"bb", "nested/z.py": at_limit + b"zzz"},
    )
    state = tmp_path / "state"
    expected_error = (
        f'source_bytes_exceeded: "b.py" at before revision {before} '
        f"is {SOURCE_BYTES + 1} bytes (maximum {SOURCE_BYTES} bytes per file); "
        f'"b.py" at after revision {after} '
        f"is {SOURCE_BYTES + 2} bytes (maximum {SOURCE_BYTES} bytes per file); "
        f'"nested/z.py" at after revision {after} '
        f"is {SOURCE_BYTES + 3} bytes (maximum {SOURCE_BYTES} bytes per file); "
        "batch refused before submission"
    )
    for paths in (("a.py", "b.py", "nested/z.py"), ("nested/z.py", "b.py", "a.py")):
        refused = entry(state, *submit_arguments(repository, before, after, paths))
        assert refused.returncode == 1
        assert refused.stdout == ""
        assert json.loads(refused.stderr)["error"] == expected_error
        assert not state.exists()

    # Reuse the same key to submit the file whose two revisions fit exactly.
    submitted = output(entry(state, *submit_arguments(repository, before, after, ("a.py",))))
    assert submitted["result"]["status"] == "parked"
    assert [file["path"] for file in submitted["files"]] == ["a.py"]
    assert submitted["submission"]["command"]["replayed"] is False
    _, control = assemble(state / "review.db")
    assert checked(control.runs_list(OPERATOR)).page.count == 1


def test_batch_reports_absent_revisions_and_same_key_keeps_a_committed_empty_blob(
    tmp_path: Path,
) -> None:
    repository, before, after = source_commits(
        tmp_path,
        {"nested/z removed.py": b"", "kept.py": b""},
        {"a added.py": b"", "kept.py": b"def added(): pass\n"},
    )
    # Git -C may point inside the checkout; selected paths are root-relative.
    repository = repository / "nested"
    repository.mkdir(exist_ok=True)
    state = tmp_path / "state"
    refused = entry(state, *submit_arguments(
        repository, before, after, ("nested/z removed.py", "kept.py", "a added.py"),
        key="absent-retry",
    ))
    assert refused.returncode == 1
    assert refused.stdout == ""
    assert json.loads(refused.stderr)["error"] == (
        f'review_source_invalid: "a added.py" at before revision {before} is absent; '
        f'"nested/z removed.py" at after revision {after} is absent; '
        "batch refused before submission"
    )
    assert not state.exists()

    submitted = output(entry(state, *submit_arguments(
        repository, before, after, ("kept.py",), key="absent-retry",
    )))
    assert submitted["result"]["status"] == "parked"
    assert submitted["submission"]["command"]["replayed"] is False
    assert [file["path"] for file in submitted["files"]] == ["kept.py"]
    review = submitted["files"][0]["analysis"]
    assert review["comparison_available"] is True
    assert review["symbols"] == {"added": ["added"], "removed": [], "changed": []}
    system, control = assemble(state / "review.db")
    inputs = system.inputs_for_run(RunId(submitted["run_id"]))
    assert len(inputs) == 1
    assert next(iter(inputs.values()))["before_ref"]["commit"] == before
    assert checked(control.runs_list(OPERATOR)).page.count == 1


def test_batch_reports_absence_and_oversized_blobs_in_path_and_side_order(tmp_path: Path) -> None:
    large = b"#" * (SOURCE_BYTES + 1)
    repository, before, after = source_commits(
        tmp_path,
        {"b.py": large, "z.py": large + b"#"},
        {"a.py": large + b"##", "b.py": large + b"###"},
    )
    state = tmp_path / "state"
    refused = entry(state, *submit_arguments(repository, before, after, ("z.py", "b.py", "a.py")))
    assert refused.returncode == 1
    assert refused.stdout == ""
    assert json.loads(refused.stderr)["error"] == (
        f'review_source_invalid: "a.py" at before revision {before} is absent; '
        f'"a.py" at after revision {after} '
        f"is {SOURCE_BYTES + 3} bytes (maximum {SOURCE_BYTES} bytes per file); "
        f'"b.py" at before revision {before} '
        f"is {SOURCE_BYTES + 1} bytes (maximum {SOURCE_BYTES} bytes per file); "
        f'"b.py" at after revision {after} '
        f"is {SOURCE_BYTES + 4} bytes (maximum {SOURCE_BYTES} bytes per file); "
        f'"z.py" at before revision {before} '
        f"is {SOURCE_BYTES + 2} bytes (maximum {SOURCE_BYTES} bytes per file); "
        f'"z.py" at after revision {after} is absent; '
        "batch refused before submission"
    )
    assert not state.exists()


@pytest.mark.parametrize("path", ["dir.py", "link.py", "submodule.py"])
def test_batch_refuses_nonordinary_tree_entries_as_invalid_sources(
    tmp_path: Path, path: str,
) -> None:
    repository, before, _ = source_commits(
        tmp_path, {"dir.py/child.py": b"target.py"}, {"dir.py/child.py": b"target.py"},
    )
    blob = git(repository, "rev-parse", "HEAD:dir.py/child.py").decode("ascii").strip()
    git(repository, "update-index", "--add", "--cacheinfo", f"120000,{blob},link.py")
    git(repository, "update-index", "--add", "--cacheinfo", f"160000,{before},submodule.py")
    git(repository, "-c", "user.name=Example", "-c", "user.email=example@example.invalid",
        "commit", "--quiet", "-m", "nonordinary entries")
    commit = git(repository, "rev-parse", "HEAD").decode("ascii").strip()
    state = tmp_path / "state"
    refused = entry(state, *submit_arguments(repository, commit, commit, (path,)))
    assert refused.returncode == 1
    assert refused.stdout == ""
    assert json.loads(refused.stderr)["error"] == (
        "review_source_invalid: select an ordinary committed file"
    )
    assert not state.exists()


def test_file_count_bound_binds_and_file_identity_ignores_commits_and_batch_index(
    tmp_path: Path,
) -> None:
    assert batch.MAX_FILES == 16
    names = tuple(f"file_{index:02}.py" for index in range(batch.MAX_FILES + 1))
    repository, before, after = source_commits(
        tmp_path, dict.fromkeys(names, b""), dict.fromkeys(names, b"def added(): pass\n"),
    )
    allowed = batch.prepare_batch(repository, before, after, names[:batch.MAX_FILES])
    assert len(allowed) == batch.MAX_FILES
    one = batch.prepare_batch(repository / ".." / "source", before, before, (names[1],))
    assert set(one) <= set(allowed)
    assert next(iter(one.values())).after_ref.commit == before
    state = tmp_path / "state"
    refused = entry(state, *submit_arguments(repository, before, after, names))
    assert refused.returncode == 1
    assert "batch_file" in json.loads(refused.stderr)["error"]
    assert not state.exists()
    duplicate = entry(state, *submit_arguments(repository, before, after, (names[0], names[0])))
    assert duplicate.returncode == 1
    assert "batch_path_duplicate" in json.loads(duplicate.stderr)["error"]
    assert not state.exists()


def test_missing_and_occupied_state_paths_refuse_without_creating_authority(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    status = entry(missing, "status", "--run-id", "run-missing")
    assert status.returncode == 1 and "store_missing" in json.loads(status.stderr)["error"]
    assert not missing.exists()
    repository, before, after = source_commits(
        tmp_path, {"a.py": b"", "b.py": b""}, {"a.py": b"pass\n", "b.py": b"pass\n"},
    )
    occupied = tmp_path / "occupied"
    occupied.write_bytes(b"operator-owned")
    refused = entry(occupied, *submit_arguments(repository, before, after, ("a.py", "b.py")))
    assert refused.returncode == 1 and json.loads(refused.stderr)["error"]
    assert occupied.read_bytes() == b"operator-owned"


def test_cancelled_root_does_not_report_unfinished_file_as_waiting_for_advice(
    tmp_path: Path,
) -> None:
    repository, before, after = source_commits(
        tmp_path, {"a.py": b"", "b.py": b""},
        {"a.py": b"def a(): pass\n", "b.py": b"def b(): pass\n"},
    )
    state = tmp_path / "state"
    files = batch.prepare_batch(repository, before, after, ("a.py", "b.py"))
    state.mkdir()

    async def cancel() -> RunId:
        _, control = assemble(state / "review.db")
        try:
            versions = await register(control)
            submitted = checked(await control.runs_start(
                OPERATOR, proposal=batch.batch_graph(versions, files),
                inputs={f"change_{identity}": change.model_dump(mode="json")
                        for identity, change in files.items()},
                idempotency_key="cancel-before-first-attempt",
            ))
            # Cancel before the first park. The existing control contract treats
            # an already parked attempt as terminal for cancellation purposes.
            requested = checked(await control.runs_cancel(
                OPERATOR, run_id=submitted.run_id, idempotency_key="cancel-batch",
            ))
            assert requested.status == "cancel_requested"
            await wait_for(control, submitted.run_id, allow_parked=False)
            return submitted.run_id
        finally:
            await control.shutdown()

    run_id = asyncio.run(cancel())
    cancelled = output(entry(state, "status", "--run-id", run_id), returncode=1)
    assert cancelled["result"]["status"] == "cancelled"
    assert len(cancelled["files"]) == 2
    assert all(file["status"] in {"cancelled", "not_completed"} for file in cancelled["files"])
    assert all(file["advice"] is None for file in cancelled["files"])
    assert_public_result(state, cancelled)


def test_response_limit_binds_without_changing_the_retained_result() -> None:
    assert batch.MAX_RESPONSE_BYTES == 262_144
    retained = {
        "result_schema_version": 3, "run_id": "run-projection", "status": "parked",
        "outputs": {"a": "retained output"},
        "metering": {"coverage": "partial", "attempt_count": 7, "estimate": None},
    }
    response = {
        "schema_version": 1, "run_id": "run-projection", "partial": False,
        "limitations": [], "result": retained,
        "files": [{"analysis": "\N{SNOWMAN}" * (batch.MAX_RESPONSE_BYTES // 3),
                   "advice": "Advice that may be omitted."}],
    }
    retained_before = copy.deepcopy(retained)
    assert len(canonical_json(response).encode()) > batch.MAX_RESPONSE_BYTES
    bounded = batch.bounded_response(response)
    assert bounded["partial"] is True and bounded["limitations"]
    assert len(canonical_json(bounded).encode()) <= batch.MAX_RESPONSE_BYTES
    assert bounded["files"][0]["analysis"] is None
    assert "analysis" in bounded["files"][0]["omitted"]
    assert bounded["result"] == retained_before

    # Root V3 is an existing contract. A response cannot silently rewrite its
    # published outputs just to fit the app's independent projection limit.
    retained["outputs"] = {"wide": "x" * batch.MAX_RESPONSE_BYTES}
    wide_before = copy.deepcopy(retained)
    with pytest.raises(ValueError, match="batch_response_unbounded"):
        batch.bounded_response(response)
    assert retained == wide_before


def test_detail_limit_binds_at_the_public_chunk_reader() -> None:
    assert batch.MAX_DETAIL_BYTES == 4_194_304
    text = '{"data":"' + "x" * (batch.MAX_DETAIL_BYTES + 1) + '"}'
    reference = DetailRef(uri="detail:test", digest=digest("detail-test", 1, text))

    class Reader:
        calls = 0

        def details_read(self, actor, ref, *, cursor, max_bytes):
            assert actor == OPERATOR and ref == reference
            self.calls += 1
            offset = 0 if cursor is None else int(cursor)
            end = min(offset + max_bytes, len(text))
            return DetailChunk(
                uri=ref.uri, media_type=ref.media_type, digest=ref.digest,
                text=text[offset:end], offset=offset, total_bytes=len(text),
                next_cursor=str(end) if end < len(text) else None,
            )

    reader = Reader()
    with pytest.raises(ValueError, match="batch_detail_bytes_exceeded"):
        batch.read_detail(reader, reference)
    assert reader.calls == 1


def test_exact_response_byte_limit_survives_a_windows_text_stdout_wrapper(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    response = {"result": {"status": "parked"}, "padding": ""}
    response["padding"] = "x" * (
        batch.MAX_RESPONSE_BYTES - 1 - len(canonical_json(response).encode("utf-8"))
    )
    expected = (canonical_json(response) + "\n").encode("utf-8")
    assert len(expected) == batch.MAX_RESPONSE_BYTES

    async def execute(args):
        assert args.command == "status" and args.run_id == "run-byte-boundary"
        return response

    raw = io.BytesIO()
    translated = io.TextIOWrapper(raw, encoding="utf-8", newline="\r\n")
    with monkeypatch.context() as patch:
        patch.setattr(batch, "execute", execute)
        patch.setattr(batch.sys, "stdout", translated)
        returned = batch.main([
            "--state", str(tmp_path / "state"), "status", "--run-id", "run-byte-boundary",
        ])
        translated.flush()
        actual = raw.getvalue()
    assert returned == 0
    assert actual == expected
    assert not (tmp_path / "state").exists()


def test_status_recovers_mapping_before_start_command_completion_without_starting_the_run(
    tmp_path: Path,
) -> None:
    repository, before, after = source_commits(
        tmp_path, {"a.py": b"", "b.py": b""},
        {"a.py": b"def a(): pass\n", "b.py": b"def b(): pass\n"},
    )
    state = tmp_path / "state"
    arguments = submit_arguments(repository, before, after, ("b.py", "a.py"), key="start-crash")
    died = entry(state, *arguments, crash_at="runs_start.after_domain_mutation")
    assert died.returncode == 19, (died.returncode, died.stdout, died.stderr)
    system, control = assemble(state / "review.db")
    command_id = command_id_for(OPERATOR.actor_id, "runs_start", "start-crash")
    command = system._journal.command(command_id)
    assert command is not None and command.state == "prepared" and command.plan is not None
    plan = command.plan["plan"]
    assert plan["kind"] == "run_creation"
    run_id = RunId(plan["run_id"])
    head = system._journal.run_head(run_id)
    assert head is not None
    assert head.record.status is RunStatus.PENDING
    assert head.record.origin.command_id == command_id
    assert head.record.owner_id is None
    events_before = system._journal.events(run_id)
    assert events_before == []
    inputs = system.inputs_for_run(run_id)
    assert len(inputs) == 2

    observed = output(entry(state, "status", "--run-id", run_id))
    assert observed["mapping_status"] == "complete"
    assert observed["partial"] is False
    assert observed["result"]["status"] == "pending"
    assert {file["path"] for file in observed["files"]} == {"a.py", "b.py"}
    assert all(file["status"] == "pending" for file in observed["files"])
    assert all(file["analysis_provenance"] == "sealed_preflight" for file in observed["files"])
    assert all(file["request"] is None and file["reply"] is None and file["advice"] is None
               for file in observed["files"])
    assert system._journal.command(command_id) == command
    assert system._journal.events(run_id) == events_before
    assert_public_result(state, observed)

    resumed = output(entry(state, *arguments))
    assert resumed["run_id"] == run_id
    assert resumed["submission"]["command"]["command_id"] == command_id
    assert resumed["result"]["status"] == "parked"
    assert len({file["request"]["message_id"] for file in resumed["files"]}) == 2
    assert all(file["status"] == "parked" for file in resumed["files"])
    assert system._journal.command(command_id).state == "committed"
    assert checked(control.runs_list(OPERATOR)).page.count == 1
    assert sum(event.kind == "RunStarted" for event in system._journal.events(run_id)) == 1
    assert_public_result(state, resumed)


def test_wait_deadline_preserves_the_durable_run_and_original_key_for_recovery(
    tmp_path: Path,
) -> None:
    repository, before, after = source_commits(
        tmp_path, {"a.py": b""}, {"a.py": b"def added(): pass\n"},
    )
    state = tmp_path / "state"
    arguments = submit_arguments(repository, before, after, ("a.py",), key="wait-deadline")
    # The real CLI and worker remain intact. Only the local observer's deadline
    # changes; expiry must preserve durable identity rather than invent failure.
    timed = output(entry(state, *arguments, wait_seconds=0), returncode=2)
    run_id = RunId(timed["run_id"])
    assert timed["wait_status"] == "timed_out" and timed["partial"] is True
    assert any("batch_wait_timeout" in limitation for limitation in timed["limitations"])
    assert timed["submission"]["run_id"] == run_id
    assert timed["result"]["status"] in {"pending", "running", "parked"}
    assert timed["files"][0]["analysis"]["symbols"]["added"] == ["added"]
    system, control = assemble(state / "review.db")
    command_id = command_id_for(OPERATOR.actor_id, "runs_start", "wait-deadline")
    command = system._journal.command(command_id)
    assert command is not None and command.state == "committed"
    assert command.idempotency_key == "wait-deadline"
    assert command.plan["plan"]["run_id"] == run_id
    assert timed["submission"]["command"]["command_id"] == command_id
    assert system._journal.cancel_requested(run_id) is False
    events_before = system._journal.events(run_id)

    observed = output(entry(state, "status", "--run-id", run_id))
    assert "wait_status" not in observed
    assert observed["run_id"] == run_id
    assert system._journal.command(command_id) == command
    assert system._journal.events(run_id) == events_before
    assert system._journal.cancel_requested(run_id) is False
    assert_public_result(state, observed)

    recovered = output(entry(state, *arguments))
    assert recovered["run_id"] == run_id
    assert recovered["submission"]["command"]["command_id"] == command_id
    assert recovered["submission"]["command"]["replayed"] is True
    assert recovered["wait_status"] == "settled"
    assert recovered["result"]["status"] == "parked"
    assert recovered["files"][0]["request"] is not None
    finished = output(entry(
        state, "reply", "--run-id", run_id, "--file-id", recovered["files"][0]["file_id"],
        "--advice", "Recovered advice.", "--key", "after-wait-deadline",
    ))
    assert finished["wait_status"] == "settled"
    assert finished["result"]["status"] == "succeeded"
    assert finished["files"][0]["advice"]["advice"] == "Recovered advice."
    assert checked(control.runs_list(OPERATOR)).page.count == 1
    assert_public_result(state, finished)
