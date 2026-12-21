"""Exercise the same retained state through the operator and redacted report."""

import hashlib
import json
from pathlib import Path

import pytest
from examples import change_review_report as report
from examples.change_review import SOURCE_BYTES
from examples.change_review_html import ACTIONS, render
from examples.change_review_inventory import (
    MAX_INSPECTION_BYTES,
    MAX_INVENTORY_PATHS,
    bounded_patch,
    inspect_patch,
)

from tests.e2e.test_change_review_batch_example import entry, output, source_commits


def run(capsys, state, *args, code=0):
    assert report.main(["--state", str(state), *map(str, args)]) == code
    captured = capsys.readouterr()
    if code == 1:
        assert not captured.out
        return json.loads(captured.err)["error"]
    assert not captured.err
    if "html" in args:
        return captured.out
    assert len(captured.out.encode()) <= report.batch.MAX_RESPONSE_BYTES
    return json.loads(captured.out)


def start(capsys, state, pair, code=0):
    repository, before, after = pair
    return run(capsys, state, "open", "--repository", repository, "--before-commit",
               before, "--after-commit", after, code=code)


def decide(draft: Path) -> dict:
    doc = json.loads(draft.read_text(encoding="utf-8"))
    doc.update(decision="hold", reason="<script>private()</script>")
    doc["usage"]["input_tokens"] = 11
    draft.write_text(json.dumps(doc))
    return doc


def test_inspect_from_pins_keeps_coverage_private_and_unchanged(tmp_path, capsys):
    name = "lib/[a].py"
    common = b"# padding\n" * (SOURCE_BYTES // 10 + 1) + b"# visible context\n"
    change = b"# <script> & \xe2\x80\xae\n" + b"# added text\n" * 360
    pair = source_commits(
        tmp_path, {name: common + b"# old\n", "lib/a.py": b""},
        {name: common + change, "lib/a.py": b"# unrelated\n"},
    )
    state = tmp_path / "case"
    opened = start(capsys, state, pair)
    assert (opened["outside"], opened["tracks"][0]["coverage"]) == (2, "uncertain")
    with pytest.raises(ValueError, match="review_git_output_exceeded"):
        bounded_patch(*pair, name, retained=True)
    (pair[0] / name).write_bytes(b"# worktree edit\n")
    inventory = json.loads((state / "inventory.json").read_bytes())["snapshot"]["inventory"]
    patch = inspect_patch(pair[0], inventory, name)
    assert 4096 < len(patch) <= MAX_INSPECTION_BYTES
    args = ("inspect", "--path", name)
    html = ("--format", "html")
    private = (*html, "--private")
    assert run(capsys, state, *html, *args, code=1) == "private_html_only"
    assert run(capsys, state, "--private", *args, code=1) == "private_html_only"
    assert run(capsys, state, *private, "inspect", "--path", "*.py", code=1) == (
        "inventory_diff_path"
    )
    view = run(capsys, state, *private, *args)
    assert all(s in view for s in (
        *pair[1:], name, hashlib.sha256(patch).hexdigest(), "default-src 'none'",
        "Review coverage is unchanged", "visible context", "-# old",
        r"+# &lt;script&gt; &amp; \u202e",
    ))
    assert view.count("+# added text") == 360
    assert all(s not in view for s in ("<script", "\u202e", "worktree edit", "unrelated"))
    status = ("status", "--no-run")
    assert "inspect --path" in run(capsys, state, *private, *status)
    public = run(capsys, state, *html, *status)
    assert name not in public and "visible context" not in public
    refreshed = run(capsys, state, *status)
    for value in (opened, refreshed):
        del value["generated_at"]
    assert refreshed == opened and not (state / "review.db").exists()
    (state / "inventory.json").write_bytes(b"{}")
    assert run(capsys, state, *private, *args, code=1) == "inventory_required"


def test_inspect_refuses_incomplete_or_non_text_output(tmp_path, capsys):
    failures = {
        "large.py": (b"x" * MAX_INSPECTION_BYTES, "review_git_output_exceeded"),
        "binary.py": (b"bad\0data", "inventory_diff_unavailable"),
        "encoding.py": (b"# \xff\n", "inventory_diff_invalid_utf8"),
        "many.py": (b"\n" * 15000, "report_too_large"),
    }
    files = {k: v[0] for k, v in failures.items()}
    pair = source_commits(tmp_path, {"dir.py/nested.txt": b"inside"}, {**files, "dir.py": b"pass"})
    failures["dir.py"] = (b"pass", "inventory_diff_mode")
    state = tmp_path / "case"
    start(capsys, state, pair)
    for name, (_, expected) in failures.items():
        assert run(capsys, state, "--format", "html", "--private",
                   "inspect", "--path", name, code=1) == expected


def test_added_only_private_decision_reopens_without_a_run(tmp_path, capsys):
    pair = source_commits(tmp_path, {}, {"secret.py": b"def private(): pass\n", "b.py": b""})
    state = tmp_path / "case"
    opened = start(capsys, state, pair)
    assert opened["status"] == "no_run"
    assert (opened["changed"], opened["selected"], opened["outside"]) == (2, 0, 2)
    assert opened["next_action"] == "edit_selection"
    assert json.loads((state / "selection.json").read_bytes()) == ["b.py", "secret.py"]
    assert all(t["evidence"] == "after_only" for t in opened["tracks"])
    assert not (state / "review.db").exists()
    draft = state / "decision.json"
    run(capsys, state, "status", "--no-run", "--template", draft)
    doc = decide(draft)
    assert run(capsys, state, "status", "--no-run", "--template", draft, code=1) == "file_exists"
    args = ("status", "--no-run", "--assessment", draft)
    view = run(capsys, state, *args)
    assert view["assessment"]["status"] == "current"
    assert view["assessment"]["decision"]["usage"]["input_tokens"] == 11
    assert view["assessment"]["decision"]["usage"]["output_tokens"] is None
    assert doc["binding"]["requests"] == []
    page = run(capsys, state, "--format", "html", *args)
    assert ACTIONS[view["next_action"]] in page and "2 new files" in page
    for text in [page, json.dumps(view)]:
        assert all(token not in text for token in ["secret.py", "private()", str(tmp_path)])
    local = run(capsys, state, "--format", "html", "--private", *args)
    assert "secret.py" in local and "&lt;script&gt;" in local and "<script" not in local
    assert not (state / "review.db").exists()
    doc["reason"] = None
    draft.write_text(json.dumps(doc))
    assert run(capsys, state, *args, code=1) == "assessment_invalid"


def test_waiting_recovery_replay_and_exact_observation(tmp_path, capsys, monkeypatch):
    pair = source_commits(tmp_path, {"one.py": b"", "two.py": b""}, {
        "one.py": b"# one", "two.py": b"# two", "new.py": b"# three",
    })
    state = tmp_path / "case"
    start(capsys, state, pair)
    selection = state / "selection.json"
    selection.write_text('["one.py", "unknown.py"]')
    assert run(capsys, state, "submit", "--key", "original", code=1) == "selection_invalid"
    assert not (state / "review.db").exists()
    selection.write_text('["one.py", "two.py"]')
    submitted = run(capsys, state, "submit", "--key", "original")
    run_id = submitted["run_id"]
    assert run(capsys, state, "submit", "--key", "original")["run_id"] == run_id
    selection.write_text('["one.py"]')
    assert run(capsys, state, "submit", "--key", "original", code=1) == (
        "control.idempotency.conflict"
    )
    first, second = [t["file_id"] for t in submitted["tracks"] if t["coverage"] == "selected"]
    args = ("status", "--run-id", run_id)
    reply = ("reply", "--run-id", run_id, "--advice", "<img src=x>", "--file-id")
    output(entry(state, *reply, second, "--key", "second"))
    draft = state / "waiting.json"
    waiting = run(capsys, state, *args, "--template", draft)
    assert waiting["next_action"] == "answer_request"
    assert waiting["selected"] == 2 and waiting["outside"] == 1
    doc = decide(draft)
    assert len(doc["binding"]["requests"]) == 2
    assert sum(bool(r["reply_digest"]) for r in doc["binding"]["requests"]) == 1
    died = entry(state, *reply, first, "--key", "first",
                 crash_at="channels_reply.after_domain_mutation")
    assert died.returncode == 19
    interrupted = run(capsys, state, *args, "--assessment", draft)
    assert interrupted["next_action"] == "resume_original"
    assert interrupted["assessment"]["status"] == "history"
    output(entry(state, *reply, first, "--key", "first"))

    def forbidden(*args, **kwargs):
        pytest.fail("refresh attempted Git or worker recovery")

    monkeypatch.setattr("examples.change_review.git", forbidden)
    monkeypatch.setattr("examples.change_review_inventory.git", forbidden)
    monkeypatch.setattr("constructicon.api.run_host.RunHost.recover", forbidden)
    complete = run(capsys, state, *args, "--assessment", draft)
    assert complete["status"] == "succeeded" and complete["next_action"] == "inspect_pinned_files"
    assert complete["assessment"]["status"] == "history"
    assert "img src" not in json.dumps(complete)
    local = run(capsys, state, "--format", "html", "--private", *args)
    assert "&lt;img src=x&gt;" in local and "<img" not in local
    final = state / "final.json"
    run(capsys, state, *args, "--template", final)
    doc = decide(final)
    assert doc["binding"]["complete"] is True
    current = run(capsys, state, *args, "--assessment", final)
    assert current["assessment"]["status"] == "current"
    assert current["usage"] == "unmeasured"
    doc["binding"]["requests"][0]["reply_digest"] = "sha256:" + "0" * 64
    final.write_text(json.dumps(doc))
    assert run(capsys, state, *args, "--assessment", final)["assessment"]["status"] == "history"
    inventory = state / "inventory.json"
    original = json.loads(inventory.read_bytes())
    for field in ("repository", "before_commit", "after_commit", "path"):
        snapshot = json.loads(json.dumps(original["snapshot"]))
        if field == "repository":
            snapshot["repository"] += "-other"
        elif field == "path":
            snapshot["inventory"]["files"][-1]["path"] = "xyz.py"
        else:
            snapshot["inventory"][field] = "f" * 40
        inventory.write_text(json.dumps({"snapshot": snapshot, "sha256": report._sha(snapshot)}))
        unknown = run(capsys, state, *args, code=2)
        assert unknown["scope"] == "mismatch" and unknown["selected"] == 2
        assert unknown["outside"] is unknown["changed"] is None
        assert unknown["next_action"] == "restore_inventory"
    inventory.unlink()
    assert run(capsys, state, *args, code=2)["scope"] == "missing"


def test_large_change_requires_selection_and_reopens_every_gap(tmp_path, capsys, monkeypatch):
    names = [f"member-{index:02}.py" for index in range(18)]
    big = b"#" * SOURCE_BYTES + b"\n"
    pair = source_commits(
        tmp_path, {names[0]: b"pass\n", names[1]: big, names[2]: b"pass\n"},
        {names[0]: b"# edited\n", names[1]: big + b"# edited\n",
         **{name: b"pass\n" for name in names[3:]}},
    )
    state = tmp_path / "case"
    opened = start(capsys, state, pair)
    assert opened["scope"] == "known" and opened["status"] == "no_run"
    assert (opened["changed"], opened["selected"], opened["outside"]) == (18, 0, 18)
    assert opened["run_id"] is None and opened["next_action"] == "choose_selection"
    assert [t["coverage"] for t in opened["tracks"]] == [
        "unselected", "uncertain", "excluded", *["unselected"] * 15,
    ]
    assert all(not t["advisers"] for t in opened["tracks"])
    snapshot = (state / "inventory.json").read_bytes()
    inventory = json.loads(snapshot)["snapshot"]["inventory"]
    assert [row["path"] for row in inventory["files"]] == names
    selection = state / "selection.json"
    assert json.loads(selection.read_bytes()) == []
    no_run = ("status", "--no-run")
    private = run(capsys, state, "--format", "html", "--private", *no_run)
    assert ACTIONS["choose_selection"] in private and "18 files outside any run" in private
    assert all(name in private for name in names)
    assert all(name not in json.dumps(opened) for name in names)

    def forbidden(*args, **kwargs):
        pytest.fail("rejected selection dispatched or refresh tried to do work")

    submit = ("submit", "--key", "explicit")
    with monkeypatch.context() as patch:
        patch.setattr(report.batch, "execute", forbidden)
        for invalid, reason in (
            ([], "selection_invalid"),
            (names[:17], "selection_path_count_exceeded"),
            ([names[0], "missing.py"], "selection_invalid"),
            ([names[0], names[0]], "selection_invalid"),
            ([names[0], {}], "selection_invalid"),
        ):
            selection.write_text(json.dumps(invalid), encoding="utf-8")
            assert run(capsys, state, *submit, code=1) == reason
            assert not (state / "review.db").exists()

    selection.write_text(json.dumps([names[-1], names[0]]), encoding="utf-8")
    assert run(capsys, state, *no_run)["selected"] == 0
    submitted = run(capsys, state, *submit)
    assert (submitted["changed"], submitted["selected"], submitted["outside"]) == (18, 2, 16)
    assert submitted["status"] == "parked" and submitted["next_action"] == "answer_request"
    assert [t["file_id"] for t in submitted["tracks"]] == [t["file_id"] for t in opened["tracks"]]
    for index, track in enumerate(submitted["tracks"]):
        if index in (0, len(names) - 1):
            assert track["coverage"] == "selected"
            assert len(track["advisers"]) == 1 and track["advisers"][0]["request_id"]
        else:
            assert track == opened["tracks"][index]

    selection.write_text("[]", encoding="utf-8")
    monkeypatch.setattr("examples.change_review.git", forbidden)
    monkeypatch.setattr("examples.change_review_inventory.git", forbidden)
    monkeypatch.setattr("constructicon.api.run_host.RunHost.recover", forbidden)
    status = ("status", "--run-id", submitted["run_id"])
    reopened = run(capsys, state, *status)
    assert (reopened["changed"], reopened["selected"], reopened["outside"]) == (18, 2, 16)
    assert reopened["tracks"] == submitted["tracks"]
    assert reopened["through_event_seq"] == submitted["through_event_seq"]
    assert (state / "inventory.json").read_bytes() == snapshot
    public = run(capsys, state, "--format", "html", *status)
    assert "16 files outside the run" in public and all(name not in public for name in names)


def test_no_python_changes_are_distinct_from_refusal(tmp_path, capsys):
    pair = source_commits(
        tmp_path, {}, {f"n{i}.py": b"" for i in range(MAX_INVENTORY_PATHS + 1)},
    )
    state = tmp_path / "case"
    opened = start(capsys, state, pair, code=2)
    for view in [opened, run(capsys, state, "status", "--no-run", code=2)]:
        assert view["scope"] == "too_many_paths" and view["next_action"] == "split_change"
        assert view["changed"] is None and view["after_commit"] == pair[2]
    empty = start(capsys, tmp_path / "empty", (pair[0], pair[1], pair[1]))
    assert empty["changed"] == 0 and empty["next_action"] == "no_python_changes"
    (state / "inventory.json").write_text('{"bad":')
    assert run(capsys, state, "status", "--no-run", code=2)["scope"] == "unavailable"


def test_partial_patch_requires_opt_in_and_remains_limited(tmp_path, capsys):
    large = b"#" * SOURCE_BYTES + b"\n"
    pair = source_commits(tmp_path, {"big.py": large, "old.py": b""},
                          {"big.py": large + b"# end\n"})
    state = tmp_path / "case"
    case = start(capsys, state, pair)
    assert [t["coverage"] for t in case["tracks"]] == ["uncertain", "excluded"]
    selection = state / "selection.json"
    assert json.loads(selection.read_bytes()) == []
    selection.write_text('["big.py"]')
    assert run(capsys, state, "submit", "--key", "patch", code=1) == "source_bytes_exceeded"
    submitted = run(capsys, state, "submit", "--key", "patch", "--allow-local-patch")
    assert submitted["tracks"][0]["limited"] is True
    assert submitted["tracks"][0]["evidence"] == "partial_patch"
    assert "Limited" in render(report.Report.model_validate(submitted), {}, None)
