"""One merged change traced over real Git objects, and captured from a scripted ``gh``."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from scripts import change_trace

from constructicon.substrate.git.review_process import git
from tests.gitworld import push_to_main, seed_authority

ROOT = Path(__file__).parents[1]
SOURCE = "src/constructicon/__init__.py"
ABSENT = "1" * 40
OTHER = "2" * 40
LOCK = """version = 1
[[package]]
name = "constructicon"
source = { editable = "." }
dependencies = [{ name = "dep" }]
[[package]]
name = "dep"
wheels = [{ url = "https://example.invalid/dep-1-py3-none-any.whl", hash = "sha256:one" }]
"""
DEV_LOCK = LOCK + '[[package]]\nname = "devtool"\nwheels = [{ hash = "sha256:dev" }]\n'


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """main: base, merge, docs, dev_lock, wheel, later. The change: early, then head."""

    root = tmp_path_factory.mktemp("trace")
    repo = seed_authority(root, {SOURCE: "base\n", "uv.lock": LOCK, "README.md": "base\n"})

    def read(*arguments: str) -> str:
        return git(repo, *arguments, max_stdout=4096).decode().strip()

    def commit(tree_of: str, message: str, *parents: str) -> str:
        identity = ("-c", "user.name=seed", "-c", "user.email=seed@test.invalid")
        return read(*identity, "commit-tree", f"{tree_of}^{{tree}}", "-m", message,
                    *(part for parent in parents for part in ("-p", parent)))

    found = SimpleNamespace(root=root, repo=repo, read=read, base=read("rev-parse", "main"))
    found.early = str(push_to_main(repo, {SOURCE: "early\n", "notes.md": "x\n"}, "early"))
    found.head = str(push_to_main(repo, {SOURCE: "final\n", "README.md": "final\n"}, "head"))
    found.merge = commit(found.head, "squash", found.base)
    found.twin = commit(found.head, "twin", found.base)
    found.unrelated = commit(found.early, "unrelated")
    read("update-ref", "refs/heads/main", found.merge)
    found.docs = str(push_to_main(repo, {"README.md": "docs\n"}, "docs"))
    found.dev_lock = str(push_to_main(repo, {"uv.lock": DEV_LOCK}, "dev lock"))
    found.wheel = str(push_to_main(repo, {"uv.lock": LOCK.replace(":one", ":two")}, "wheel"))
    found.later = str(push_to_main(repo, {SOURCE: "later\n"}, "later"))
    return found


def revision(world, commit: str) -> dict:
    return {"commit": commit, "tree": world.read("rev-parse", f"{commit}^{{tree}}")}


def review(commit: str, kind: str = "bot", state: str = "COMMENTED", minute: int = 0) -> dict:
    return {"commit": commit, "state": state, "author_kind": kind,
            "submitted_at": f"2026-01-01T00:{minute:02}:00Z"}


def check(commit: str, conclusion: str | None = "success", name: str = "unit", runs: int = 1):
    return {"name": name, "commit": commit, "conclusion": conclusion, "runs": runs,
            "completed_at": conclusion and "2026-01-01T00:00:00Z"}


@pytest.fixture
def record(world):
    """Complete evidence: every stage exact."""

    head = revision(world, world.head)
    return {
        "schema_version": 1, "pull_request": 7, "issues": [{"issue": 5, "link": "closes"}],
        "commits": [revision(world, world.early), head], "head": head,
        "merge": revision(world, world.merge), "merged_at": "2026-01-01T01:00:00Z",
        "reviews": [review(world.head), review(world.head, "human", "APPROVED")],
        "required_at_capture": {"checks": ["unit"], "approvals": 1},
        "checks": [check(world.head), check(world.merge)],
    }


@pytest.fixture
def trace(world, tmp_path, monkeypatch, capsys):
    """Run the real command; any program but local-object Git fails the test."""

    def run(record, installed=None, *options, repo=None, basis="measured", text=False):
        path = tmp_path / "record.json"
        path.write_bytes(record if type(record) is bytes else json.dumps(record).encode())
        start = subprocess.Popen

        def local_only(command, *arguments, **keywords):
            reads = {"rev-parse", "rev-list", "cat-file", "diff-tree"}
            assert command[0] == "git" and reads & set(command), command
            assert keywords["env"]["GIT_ALLOW_PROTOCOL"] == ""
            assert keywords["env"]["GIT_NO_LAZY_FETCH"] == "1"
            return start(command, *arguments, **keywords)

        with monkeypatch.context() as patch:
            patch.setattr(subprocess, "Popen", local_only)
            code = change_trace.main([
                "trace", "--record", str(path), "--repository", str(repo or world.repo),
                "--main", "main", *(["--installed", installed, "--basis", basis]
                                    if installed else []),
                *([] if text else ["--format", "json"]), *options])
        output = capsys.readouterr()
        if code == 1:
            assert output.out == ""
            return SimpleNamespace(code=code, refusal=output.err)
        if text:
            return SimpleNamespace(code=code, text=output.out)
        result = json.loads(output.out)
        stages = {stage["stage"]: SimpleNamespace(**stage) for stage in result["stages"]}
        assert list(stages) == [
            "request", "review", "checks", "approval", "merge", "installation"]
        # The exit status is success only when no stage has a gap.
        gaps = [s.stage for s in stages.values() if s.answer not in ("exact", "matching_tree")]
        assert (code, result["first_gap"]) == ((2, gaps[0]) if gaps else (0, None))
        return SimpleNamespace(code=code, refusal="", result=result, **stages)

    return run


def test_complete_evidence_is_exact_after_main_moved_on(world, record, trace):
    found = trace(record, world.merge)
    assert found.code == 0
    assert {stage["answer"] for stage in found.result["stages"]} == {"exact"}
    assert (found.result["merged"], found.result["installed"]) == ("yes", "yes")
    text = trace(record, world.merge, text=True).text
    assert "Merged?     yes: " in text and "Installed?  yes: " in text
    assert "First gap:  none" in text
    assert "a digest was checked elsewhere; this script did not verify it" in text


@pytest.mark.parametrize(("where", "answer", "detail"), [
    ("early", "stale", "2 paths changed since"),
    ("twin", "matching_tree", "another commit with the head's exact tree"),
    ("unrelated", "mismatch", "not a commit of this change"),
    (ABSENT, "missing", "absent locally"),
    (None, "missing", "names no commit"),
])
def test_review_answer_against_the_final_head(world, record, trace, where, answer, detail):
    record["reviews"][0] = review(getattr(world, where, where) if where else None)
    record["reviews"].pop()
    found = trace(record, world.merge)
    assert found.review.answer == answer
    assert detail in found.review.detail


def test_the_best_review_is_reported_and_none_is_missing(world, record, trace):
    record["reviews"] = [review(world.head), review(world.early, minute=5)]
    assert trace(record).review.answer == "exact"
    record["reviews"] = []
    assert trace(record).review.answer == "missing"


def test_the_authors_reply_on_the_head_is_not_a_review(world, record, trace):
    record["reviews"] = [review(world.early), review(world.head, "author", minute=5)]
    found = trace(record).review
    assert found.answer == "stale"
    assert "ignored 1 review object(s) by the pull request author" in found.detail
    record["reviews"] = [review(world.head, "author", "APPROVED")]
    found = trace(record)
    assert (found.review.answer, found.approval.answer) == ("missing", "missing")


@pytest.mark.parametrize(("runs", "answer", "said"), [
    ([], "missing", "no completed run on the head"),
    ([("head", None)], "missing", "no completed run on the head"),
    ([("head", "failure")], "mismatch", "failure on the head"),
    ([("head", "skipped")], "mismatch", "skipped on the head"),
    ([("merge", "success")], "missing", "the merge commit was checked itself: success"),
    ([("head", "success")], "exact", "covered only by the head's identical tree"),
    ([("head", "success"), ("merge", "failure")], "mismatch", "checked itself: failure"),
])
def test_a_required_check_is_judged_on_the_head(world, record, trace, runs, answer, said):
    record["checks"] = [check(getattr(world, where), conclusion) for where, conclusion in runs]
    found = trace(record, world.merge).checks
    assert found.answer == answer
    assert found.evidence[0].startswith(f"unit: {answer}: ") and said in found.evidence[0]


def test_combined_checks_are_the_worst_and_never_vacuous(world, record, trace):
    required = record["required_at_capture"]
    required["checks"] = ["unit", "absent", "failed"]
    record["checks"].append(check(world.head, "failure", "failed"))
    found = trace(record).checks
    assert found.answer == "mismatch"
    assert [line.split(": ")[1] for line in found.evidence] == ["exact", "missing", "mismatch"]
    assert "at capture, not at the merge" in found.detail
    required["checks"].remove("failed")
    record["checks"].pop()
    assert trace(record).checks.answer == "missing"
    required["checks"], record["checks"] = [], []
    assert trace(record).checks.answer == "missing"


def test_approval_is_never_inferred(world, record, trace):
    record["required_at_capture"]["approvals"] = 0
    record["reviews"] = [review(world.head, "bot", "APPROVED"), review(world.head, "human")]
    found = trace(record, world.merge)
    assert (found.merge.answer, found.approval.answer) == ("exact", "missing")
    assert "the ruleset at capture required 0" in found.approval.detail
    record["reviews"] = [review(world.early, "human", "APPROVED")]
    assert trace(record).approval.answer == "stale"
    record["reviews"] = [review(world.head, "human", "APPROVED"),
                         review(world.head, "human", "CHANGES_REQUESTED", 5)]
    assert trace(record).approval.answer == "mismatch"


@pytest.mark.parametrize(("where", "answer", "detail"), [
    ("later", "mismatch", "differs from the final head"),
    ("twin", "mismatch", "not on the first-parent line of local main"),
    (ABSENT, "missing", "absent locally"),
])
def test_merge_is_compared_with_main_and_the_head(world, record, trace, where, answer, detail):
    commit = getattr(world, where, where)
    record["merge"] = {"commit": ABSENT, "tree": OTHER} if commit == ABSENT else (
        revision(world, commit))
    record["checks"].pop()
    found = trace(record, world.merge)
    assert found.merge.answer == answer and detail in found.merge.detail
    assert found.result["merged"] != "yes"


def test_an_unmerged_change_is_missing_a_merge(world, record, trace):
    record.update(merge=None, merged_at=None, checks=[check(world.head)])
    found = trace(record, world.merge)
    assert (found.merge.answer, found.installation.answer) == ("missing", "missing")
    assert found.result["merged"] == "no"


def test_a_record_that_contradicts_local_git_is_a_mismatch(world, record, trace):
    for changed in ("head", "merge"):
        contradicted = copy.deepcopy(record)
        contradicted[changed]["tree"] = OTHER
        contradicted["commits"][-1] = contradicted["head"]
        found = trace(contradicted, world.merge)
        assert found.merge.answer == "mismatch"
        assert "the record gives another tree than local Git" in found.merge.detail
        assert found.review.answer == ("mismatch" if changed == "head" else "exact")


@pytest.mark.parametrize(("where", "answer", "detail"), [
    ("merge", "exact", "it is the merge commit"),
    ("docs", "matching_tree", "the installed commit is newer"),
    ("dev_lock", "matching_tree", "the installed commit is newer"),
    ("wheel", "mismatch", "newer and its history includes this merge"),
    ("later", "mismatch", "newer and its history includes this merge"),
    ("base", "stale", "the installed commit is older"),
    ("unrelated", "mismatch", "neither older on this line of main nor a descendant"),
    ("early", "mismatch", "neither older on this line of main nor a descendant"),
    (ABSENT, "missing", "absent"),
    (None, "missing", "no installed revision was supplied"),
])
def test_installation_is_answered_apart_from_the_merge(
    world, record, trace, where, answer, detail,
):
    found = trace(record, getattr(world, where, where) if where else None, basis="statement")
    assert found.merge.answer == "exact" and found.result["merged"] == "yes"
    assert found.installation.answer == answer and detail in found.installation.detail
    if where:
        assert any("an operator said so; this script did not verify it" in line
                   for line in found.installation.evidence)


def test_an_older_commit_with_the_same_installable_content_matches(world, record, trace):
    record["merge"] = revision(world, world.docs)
    record["checks"].pop()
    found = trace(record, world.merge).installation
    assert found.answer == "matching_tree" and "the installed commit is older" in found.detail


def test_an_absent_head_stays_absent_and_is_not_success(world, record, trace, tmp_path):
    """A partial clone whose origin holds the object must not be asked for it."""

    partial = tmp_path / "partial.git"

    def plain(*arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(partial), *arguments], capture_output=True,
                              stdin=subprocess.DEVNULL, check=False)

    partial.mkdir()
    for arguments in (("init", "-q", "--bare"), ("fetch", "-q", str(world.repo), "main:main"),
                      ("config", "core.repositoryformatversion", "1"),
                      ("config", "extensions.partialClone", "origin"),
                      ("config", "remote.origin.promisor", "true"),
                      ("config", "remote.origin.url", str(world.repo))):
        assert plain(*arguments).returncode == 0
    record["reviews"] = [review(world.early)]
    found = trace(record, world.merge, repo=partial)
    assert found.merge.answer == "missing" and "the head is absent" in found.merge.detail
    assert "an unknown number of paths" in found.review.detail
    record["checks"].pop()
    assert "its tree could not be compared" in trace(record, repo=partial).checks.evidence[0]
    held = plain("cat-file", "--batch-all-objects", "--batch-check").stdout
    assert world.merge.encode() in held and world.head.encode() not in held
    # Control: ordinary Git does fetch the object from this origin.
    assert plain("cat-file", "-e", world.head).returncode == 0


def damaged(record: dict) -> dict[str, bytes]:
    whole = json.dumps(record).encode()

    def changed(**fields: object) -> bytes:
        return json.dumps({**record, **fields}).encode()

    return {
        "empty": b"", "truncated": whole[:-20], "not utf-8": b"\xff" + whole, "list": b"[]",
        "trailing": whole + b"{}",
        "repeated key": whole.replace(b"{", b'{"pull_request": 7, ', 1),
        "unknown field": changed(login="someone"),
        "unknown nested field": changed(reviews=[{**record["reviews"][0], "login": "someone"}]),
        "wrong schema": changed(schema_version=2),
        "missing field": json.dumps({k: v for k, v in record.items() if k != "checks"}).encode(),
        "wrong type": changed(pull_request="7"),
        "short commit": changed(reviews=[review("abc")]),
        "unknown author": changed(reviews=[review(ABSENT, "someone")]),
        "head not last": changed(commits=record["commits"][:1]),
        "no commits": changed(commits=[]),
        "merge without time": changed(merged_at=None),
        "repeated check": changed(checks=[record["checks"][0]] * 2),
        "check elsewhere": changed(checks=[check(ABSENT)]),
        "check not required": changed(checks=[check(record["head"]["commit"], name="other")]),
        "conclusion without time": changed(
            checks=[{**record["checks"][0], "completed_at": None}]),
    }


def test_a_damaged_record_is_refused_without_a_partial_trace(world, record, trace, monkeypatch):
    for name, raw in damaged(record).items():
        found = trace(raw, world.merge)
        assert found.code == 1, name
        assert found.refusal.startswith("refused: record_invalid: "), name
        assert "someone" not in found.refusal, name
    raw = json.dumps(record).encode()
    monkeypatch.setattr(change_trace, "MAX_BYTES", len(raw))
    assert trace(raw, world.merge).code == 0
    assert trace(raw + b" ", world.merge).refusal == "refused: record_invalid: too large\n"


def test_unusable_input_is_a_named_refusal_and_never_a_gap(world, record, trace, tmp_path, capsys):
    assert "arguments_invalid" in trace(record, world.merge[:12]).refusal
    assert "arguments_invalid" in trace(record, None, "--installed", world.merge).refusal
    assert "main_unresolved" in trace(record, None, "--main", "absent").refusal
    assert "review_git_failed" in trace(record, repo=tmp_path).refusal
    shallow = tmp_path / "shallow.git"
    subprocess.run(["git", "clone", "-q", "--bare", "--depth", "1", world.repo.as_uri(),
                    str(shallow)], check=True, capture_output=True, stdin=subprocess.DEVNULL)
    assert "repository_shallow" in trace(record, repo=shallow).refusal
    assert change_trace.main(["trace"]) == 1
    assert change_trace.main(["trace", "--record", str(tmp_path / "none"),
                              "--repository", str(world.repo)]) == 1
    assert "file_or_program_unavailable" in capsys.readouterr().err


def test_record_text_cannot_write_to_the_terminal(world, record, trace):
    hostile = "unit\x1b[2J\r\nMerged? yes\u202e\x7f"
    record["required_at_capture"]["checks"] = [hostile]
    record["checks"] = []
    text = trace(record, world.merge, text=True).text
    assert all(" " <= char <= "~" for char in text.replace("\n", ""))
    assert "\\x1b[2J\\r\\nMerged? yes\\u202e\\x7f" in text
    found = trace({**record, "x\x1b[2J": 1}, world.merge)
    assert "\x1b" not in found.refusal and "\\x1b[2J" in found.refusal


# --- capture, from a scripted gh ------------------------------------------

STAND_IN = """
import json, sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
assert sys.argv[1:4] == ["api", "--method", "GET"] and len(sys.argv) == 5
assert sys.stdin.read() == ""
url = urlsplit(sys.argv[4])
query = {key: value[0] for key, value in parse_qs(url.query).items()}
key = url.path + (" " + query["check_name"] if "check_name" in query else "")
answer = json.loads(Path(sys.argv[0]).with_suffix(".json").read_text())[key]
size, page = int(query.get("per_page", 0)), int(query.get("page", 0))
if isinstance(answer, list):
    part = answer[(page - 1) * size:page * size]
    answer = {"total_count": len(answer), "check_runs": part} if "check_name" in query else part
print(json.dumps(answer))
"""
PRIVATE = "PRIVATE-login"
PERSON = {"login": PRIVATE, "html_url": f"https://example.invalid/{PRIVATE}"}


def api(world, record) -> dict:
    """GitHub's answers for the complete record, with the text that must not be saved."""

    author, bot = {**PERSON, "id": 1, "type": "User"}, {**PERSON, "id": 2, "type": "Bot"}
    human = {**PERSON, "id": 3, "type": "User"}
    root = "repos/owner/name"

    def run(commit: str, conclusion: str | None = "success", minute: int = 0, app: int = 9):
        return {"name": "unit / a", "head_sha": commit, "app": {"id": app, "owner": PERSON},
                "status": "completed" if conclusion else "in_progress", "conclusion": conclusion,
                "completed_at": conclusion and f"2026-01-01T00:{minute:02}:00Z",
                "output": {"text": PRIVATE}}

    def posted(user: dict, commit: str, state: str, minute: int):
        return {"user": user, "commit_id": commit, "state": state, "body": PRIVATE,
                "submitted_at": f"2026-01-01T00:{minute:02}:00Z"}

    return {
        f"{root}/pulls/7": {
            "user": author, "commits": 2, "merged": True, "merged_at": record["merged_at"],
            "merge_commit_sha": world.merge, "head": {"sha": world.head, "label": PRIVATE},
            "base": {"ref": "main"}, "title": PRIVATE,
            "body": f"Closes #5, #6. {PRIVATE}\nRefs #8, #5 and refs: #9. unfixes #10"},
        f"{root}/pulls/7/commits": [
            {"sha": item["commit"], "author": PERSON, "commit": {
                "tree": {"sha": item["tree"]}, "message": PRIVATE, "author": {"email": PRIVATE}}}
            for item in record["commits"]],
        f"{root}/git/commits/{world.merge}": {
            "tree": {"sha": record["merge"]["tree"]}, "author": {"email": PRIVATE}},
        f"{root}/pulls/7/reviews": [
            posted(bot, world.early, "COMMENTED", 1), posted(human, world.head, "APPROVED", 2),
            posted(author, world.head, "COMMENTED", 3), posted(author, world.head, "PENDING", 4)],
        f"{root}/rules/branches/main": [
            {"type": "deletion"},
            {"type": "pull_request", "parameters": {"required_approving_review_count": 0}},
            {"type": "required_status_checks", "parameters": {"required_status_checks": [
                {"context": "unit / a", "integration_id": 9}]}}],
        f"{root}/commits/{world.head}/check-runs unit / a": [
            run(world.head, "success", 3), run(world.head, "failure", 1),
            run(world.head, None), run(world.head, "failure", 5, app=8)],
        f"{root}/commits/{world.merge}/check-runs unit / a": [run(world.merge, None)],
    }


@pytest.fixture
def capture(tmp_path, monkeypatch, capsys):
    script = tmp_path / "gh.py"
    script.write_text(STAND_IN, encoding="utf-8")
    monkeypatch.setattr(change_trace, "GH", (sys.executable, "-I", "-B", str(script)))
    out = tmp_path / "captured.json"

    def run(answers: dict) -> SimpleNamespace:
        script.with_suffix(".json").write_text(json.dumps(answers), encoding="utf-8")
        code = change_trace.main(
            ["capture", "--repo", "owner/name", "--pr", "7", "--out", str(out)])
        return SimpleNamespace(code=code, out=out, error=capsys.readouterr().err)

    return run


def test_capture_saves_public_facts_that_trace_accepts(world, record, capture, trace):
    found = capture(api(world, record))
    assert (found.code, found.error) == (0, "")
    raw = found.out.read_bytes()
    assert PRIVATE.encode() not in raw and b"http" not in raw
    assert json.loads(raw) == {
        **{key: record[key] for key in (
            "schema_version", "pull_request", "commits", "head", "merge", "merged_at")},
        "issues": [{"issue": 5, "link": "closes"}, {"issue": 8, "link": "refs"},
                   {"issue": 9, "link": "refs"}],
        "reviews": [review(world.early, minute=1), review(world.head, "human", "APPROVED", 2),
                    review(world.head, "author", minute=3)],
        "required_at_capture": {"checks": ["unit / a"], "approvals": 0},
        # The latest completed run of the required application, and how many it had.
        "checks": [{**check(world.head, "success", "unit / a", 3),
                    "completed_at": "2026-01-01T00:03:00Z"},
                   check(world.merge, None, "unit / a")],
    }
    traced = trace(raw, world.merge)
    assert (traced.checks.answer, traced.review.answer) == ("exact", "exact")
    assert "success on the head (runs: 3)" in traced.checks.evidence[0]
    assert "covered only by the head's identical tree" in traced.checks.evidence[0]

    again = capture(api(world, record))
    assert again.code == 1 and again.error.startswith("refused: record_exists: ")
    assert found.out.read_bytes() == raw


def test_capture_reads_every_page_or_refuses(world, record, capture, monkeypatch):
    answers = api(world, record)
    key = "repos/owner/name/pulls/7/reviews"
    answers[key] = answers[key][:1] * 199
    monkeypatch.setattr(change_trace, "PAGES", 2)
    found = capture(answers)
    assert found.code == 0 and len(json.loads(found.out.read_bytes())["reviews"]) == 199
    found.out.unlink()
    answers[key] = answers[key][:1] * 200
    found = capture(answers)
    assert found.code == 1 and "github_page_limit" in found.error and not found.out.exists()


def test_capture_does_not_take_the_test_merge_for_a_merge(world, record, capture):
    answers = api(world, record)
    answers["repos/owner/name/pulls/7"] |= {"merged": False, "merged_at": None}
    result = capture(answers)
    assert (result.code, result.error) == (0, "")
    found = json.loads(result.out.read_bytes())
    assert (found["merge"], found["merged_at"]) == (None, None)
    assert {item["commit"] for item in found["checks"]} == {world.head}


@pytest.mark.parametrize(("path", "change", "name"), [
    ("pulls/7", {"commits": 3}, "github_incomplete"),
    ("pulls/7", {"head": {"sha": ABSENT}}, "github_incomplete"),
    ("pulls/7", {"merged": None, "merged_at": "2026-01-01T01:00:00Z"}, "record_invalid"),
    ("pulls/7", {"user": None}, "github_response_unrecognized"),
    ("pulls/7/reviews", None, "github_read_failed"),
])
def test_capture_refuses_an_incomplete_answer(world, record, capture, path, change, name):
    answers = api(world, record)
    if change is None:
        del answers[f"repos/owner/name/{path}"]
    else:
        answers[f"repos/owner/name/{path}"] |= change
    found = capture(answers)
    assert found.code == 1 and found.error.startswith(f"refused: {name}: ")
    assert PRIVATE not in found.error and not found.out.exists()


def test_capture_bounds_one_answer_and_refuses_foreign_runs(world, record, capture, monkeypatch):
    answers = api(world, record)
    runs = answers[f"repos/owner/name/commits/{world.head}/check-runs unit / a"]
    runs[0]["head_sha"] = world.early
    assert "github_response_unrecognized" in capture(answers).error
    monkeypatch.setattr(change_trace, "MAX_BYTES", 64)
    assert "github_output_exceeded" in capture(answers).error


def test_the_documented_command_starts(world, record, tmp_path):
    path = tmp_path / "record.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    found = subprocess.run(
        [sys.executable, "-B", "-m", "scripts.change_trace", "trace", "--record", str(path),
         "--repository", str(world.repo), "--main", "main"],
        cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60,
        check=False)
    assert (found.returncode, found.stderr) == (2, "")
    assert "First gap:  installation is missing" in found.stdout
