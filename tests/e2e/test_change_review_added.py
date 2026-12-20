"""Added source is sealed as one-sided local evidence through the normal batch entry."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from examples import change_review_batch as batch
from examples.change_review import (
    OPERATOR,
    SOURCE_BYTES,
    SYMBOL_LIMIT,
    assemble,
    checked,
    git,
    register,
)
from examples.change_review_added import (
    ADDED_COMPONENT,
    ADDED_SCOPE,
    AddedReviewInput,
    added_inspection,
)
from scripts.ops.change_review_batch_prepare import select_binding

from constructicon.core.address import RunId
from tests.e2e.test_change_review_batch_example import (
    by_path,
    entry,
    output,
    source_commits,
    submit_arguments,
)


def test_added_file_parks_reopens_and_replays_with_a_zero_byte_baseline_sibling(tmp_path):
    marker = tmp_path / "source-executed"
    source = (f"open({str(marker)!r}, 'w').close()\ndef new_definition(): pass\n").encode()
    repository, before, after = source_commits(
        tmp_path, {"formerly_empty.py": b""},
        {"formerly_empty.py": source, "nested/[added].py": source, "new_empty.py": b""},
    )
    (repository / "nested/[added].py").write_bytes(b"def dirty_definition(): pass\n")
    state = tmp_path / "state"
    args = submit_arguments(repository, before, after,
                            ("nested/[added].py", "formerly_empty.py", "new_empty.py"))
    refused = entry(state, *args, "--allow-local-patch")
    assert refused.returncode == 1 and "review_source_invalid" in refused.stderr
    assert not state.exists()
    args = (*args, "--allow-added")
    submitted = output(entry(state, *args))
    assert submitted["result"]["status"] == "parked"
    run_id = submitted["run_id"]
    files = by_path(submitted)
    added = files["nested/[added].py"]
    assert added["evidence_scope"] == ADDED_SCOPE
    assert added["analysis"]["before_status"] == "absent"
    assert added["analysis"]["before_ref"]["commit"] == before
    assert added["analysis"]["after_ref"]["commit"] == after
    assert added["analysis"]["after_bytes"] == len(source)
    assert added["analysis"]["after_blob"] == git(
        repository, "rev-parse", f"{after}:nested/[added].py",
    ).decode().strip()
    assert added["analysis"]["symbols"] == ["new_definition"]
    assert added["analysis"]["symbol_count"] == 1
    assert added["analysis"]["tests_executed"] is False
    assert "before_hash" not in added["analysis"]
    assert "evidence_partial" not in added
    added_empty = files["new_empty.py"]
    assert added_empty["analysis"]["before_status"] == "absent"
    assert added_empty["analysis"]["after_bytes"] == 0
    assert added_empty["analysis"]["symbols"] == []
    ordinary = files["formerly_empty.py"]
    assert "evidence_scope" not in ordinary
    assert ordinary["analysis"]["before_hash"]
    assert ordinary["analysis"]["comparison_available"] is True
    assert ordinary["analysis"]["symbols"] == {
        "added": ["new_definition"], "changed": [], "removed": [],
    }
    requests = {file["file_id"]: file["request"]["message_id"] for file in files.values()}
    assert len(set(requests.values())) == len(files) == 3

    async def check_native_boundary():
        system, control = assemble(state / "review.db")
        try:
            assert checked(control.runs_list(OPERATOR)).page.count == 1
            retained, manifest = batch.retained_batch(system, control, RunId(run_id))
            assert isinstance(retained[added["file_id"]], AddedReviewInput)
            assert {entry.component for entry in manifest.resolved_components} == {
                ADDED_COMPONENT, batch.PREPARE_COMPONENT, batch.ADVISOR_COMPONENT,
            }
            for require_unanswered in (True, False):
                with pytest.raises(ValueError, match="batch_added_human_only"):
                    select_binding(system, control, RunId(run_id), added["file_id"],
                                   require_unanswered=require_unanswered)
            # An addition with the same after content cannot block a valid sibling.
            binding = select_binding(system, control, RunId(run_id), ordinary["file_id"])
            assert binding["request_id"] == requests[ordinary["file_id"]]
        finally:
            await control.shutdown()

    asyncio.run(check_native_boundary())
    assert output(entry(state, *args))["submission"]["command"]["replayed"] is True
    # Status and local replies reconstruct the graph and exact requests without source access.
    repository.rename(tmp_path / "unavailable")
    reopened = output(entry(state, "status", "--run-id", run_id))
    assert reopened["files"] == submitted["files"]
    text = entry(state, "--format", "text", "status", "--run-id", run_id)
    assert text.returncode == 0, text.stderr
    assert f'evidence_scope: "{ADDED_SCOPE}"' in text.stdout
    assert 'before_status: "absent"' in text.stdout
    assert 'symbols: ["new_definition"]' in text.stdout
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps([
        {"file_id": file_id, "advice": "Scripted advice.", "key": f"answer-{index}"}
        for index, file_id in enumerate(requests)
    ]), encoding="utf-8")
    reply_args = ("reply-many", "--run-id", run_id, "--replies", str(answers))
    answered = output(entry(state, *reply_args))
    assert answered["result"]["status"] == "succeeded"
    assert {reply["file_id"]: reply["request_id"] for reply in answered["replies"]} == requests
    assert len({reply["message_id"] for reply in answered["replies"]}) == len(files)
    replay = output(entry(state, *reply_args))
    assert replay["files"] == answered["files"]
    assert all(reply["command"]["replayed"] for reply in replay["replies"])
    assert not marker.exists()


def test_added_preflight_bounds_source_and_refuses_non_python_deletions_and_invalid_text(tmp_path):
    source_at_limit = b"#" * (SOURCE_BYTES - 1) + b"\n"
    repository, before, after = source_commits(
        tmp_path, {"deleted.py": b"pass\n"},
        {"exact.py": source_at_limit, "wide.py": source_at_limit + b"\n",
         "encoding.py": b"\xff", "embedded_nul.py": b"#\0\n", "other.txt": b"pass\n",
         "broken.py": b"def invalid(:\n", "bom.py": b"\xef\xbb\xbfdef ok(): pass\n",
         "many.py": b"\n".join(f"def sym_{index:03d}(): pass".encode()
                               for index in range(SYMBOL_LIMIT + 1))},
    )
    selected = batch.prepare_batch(repository, before, after, (
        "exact.py", "broken.py", "bom.py", "many.py",
    ), allow_added=True)
    files = {change.after_ref.paths[0]: change for change in selected.values()}
    assert files["exact.py"].after_bytes == SOURCE_BYTES
    assert files["bom.py"].symbols == ["ok"]
    assert files["broken.py"].symbols is None
    assert files["broken.py"].syntax_error == "line 1: SyntaxError"
    assert files["many.py"].symbol_count == SYMBOL_LIMIT + 1
    assert len(files["many.py"].symbols) == SYMBOL_LIMIT
    assert files["many.py"].symbols_partial is True

    for path, reason in (
        ("wide.py", "source_bytes_exceeded"),
        ("encoding.py", "batch_added_encoding_invalid"),
        ("embedded_nul.py", "batch_added_encoding_invalid"),
        ("deleted.py", "review_source_invalid"),
        ("missing.py", "review_source_invalid"),
        ("other.txt", "review_source_invalid"),
    ):
        with pytest.raises(ValueError, match=reason):
            batch.prepare_batch(repository, before, after, ("exact.py", path),
                                allow_added=True, allow_local_patch=True)


def test_added_preflight_requires_ordinary_git_entries_on_both_sides(tmp_path):
    repository, before, after = source_commits(
        tmp_path, {"directory.py/data.txt": b"a"}, {"directory.py": b"pass\n"},
    )
    blob = git(repository, "rev-parse", f"{after}:directory.py").decode().strip()
    git(repository, "update-index", "--add", "--cacheinfo", f"120000,{blob},link.py")
    git(repository, "update-index", "--add", "--cacheinfo", f"160000,{before},gitlink.py")
    git(repository, "update-index", "--add", "--cacheinfo", f"100755,{blob},executable.py")
    git(repository, "-c", "user.name=Example", "-c", "user.email=example@example.invalid",
        "commit", "--quiet", "-m", "fixture modes")
    modes = git(repository, "rev-parse", "HEAD").decode().strip()
    for path in ("link.py", "gitlink.py", "directory.py"):
        with pytest.raises(ValueError, match="review_source_invalid"):
            batch.prepare_batch(repository, before, modes, (path,), allow_added=True)
    added, = batch.prepare_batch(repository, before, modes, ("executable.py",),
                                 allow_added=True).values()
    assert added.before_status == "absent" and added.after_blob == blob


def test_batch_status_rejects_native_handback_for_added_scope(monkeypatch):
    monkeypatch.setattr(batch, "read_handback", lambda *_: SimpleNamespace(
        file_id="addition", reply_command=SimpleNamespace(command=SimpleNamespace(command_id="id")),
    ))
    with pytest.raises(ValueError, match="batch_added_human_only"):
        batch.observe_handback(None, {"files": [
            {"file_id": "addition", "evidence_scope": ADDED_SCOPE},
        ]}, Path("unused"), "unused")


async def test_added_input_only_reopens_the_exact_batch_graph(tmp_path):
    repository, before, after = source_commits(tmp_path, {}, {"new.py": b"def one(): pass\n"})
    files = batch.prepare_batch(repository, before, after, ("new.py",), allow_added=True)
    system, control = assemble(tmp_path / "review.db")
    try:
        versions = await register(control, added_inspection())
        proposal = batch.batch_graph(versions, files).model_copy(update={"name": "other-review"})
        admitted = checked(await control.runs_start(
            OPERATOR, proposal=proposal, idempotency_key="lookalike-review",
            inputs={f"change_{identity}": change.model_dump(mode="json")
                    for identity, change in files.items()},
        ))
        assert batch.ADDED_COMPONENT in {
            pin.component for pin in system.manifest_for_run(admitted.run_id).resolved_components
        }
        with pytest.raises(ValueError, match="batch_membership_invalid: run is not the exact"):
            batch.retained_batch(system, control, admitted.run_id)
    finally:
        await control.shutdown()
