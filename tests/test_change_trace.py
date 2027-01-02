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
from scripts.ci.m8_host_artifacts import controller_closure, select_wheel

from constructicon.substrate.git.review_process import git
from tests.gitworld import push_to_main, seed_authority

ROOT = Path(__file__).parents[1]
SOURCE = "src/constructicon/__init__.py"
ABSENT = "1" * 40
OTHER = "2" * 40


def lock(linux: str = "a", windows: str = "b", pure: str = "c", more: str = "") -> str:
    """A uv.lock with one digest letter for each wheel."""

    def wheel(name: str, letter: str) -> str:
        return (f'{{ url = "https://example.invalid/{name}.whl", '
                f'hash = "sha256:{letter * 64}" }}')

    return f"""version = 1
[[package]]
name = "constructicon"
source = {{ editable = "." }}
dependencies = [{{ name = "native" }}, {{ name = "pure" }}]
[[package]]
name = "native"
wheels = [
    {wheel("native-1.0-cp312-cp312-manylinux_2_17_x86_64", linux)},
    {wheel("native-1.0-cp312-cp312-win_amd64", windows)},
]
[[package]]
name = "pure"
wheels = [{wheel("pure-2.0-py3-none-any", pure)}]
{more}"""


DEV = '[[package]]\nname = "devtool"\nwheels = []\n'
LOCKS = {"dev_lock": lock(more=DEV), "windows": lock(windows="d"), "swapped": lock("c", "b", "a")}


def test_the_lock_fixtures_are_ones_the_installer_accepts():
    for text in (lock(), *LOCKS.values()):
        chosen = [select_wheel(package, 39) for package in controller_closure(text.encode())]
        assert [wheel["name"] for wheel in chosen] == ["native", "pure"]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """main: base, merge, docs, dev_lock, windows, swapped, later. The change: early, head."""

    repo = seed_authority(tmp_path_factory.mktemp("trace"), {
        SOURCE: "base\n", "uv.lock": lock(), "README.md": "base\n"})

    def read(*arguments: str) -> str:
        return git(repo, *arguments, max_stdout=4096).decode().strip()

    def commit(tree_of: str, message: str, *parents: str) -> str:
        identity = ("-c", "user.name=seed", "-c", "user.email=seed@test.invalid")
        return read(*identity, "commit-tree", f"{tree_of}^{{tree}}", "-m", message,
                    *(part for parent in parents for part in ("-p", parent)))

    found = SimpleNamespace(repo=repo, read=read, base=read("rev-parse", "main"))
    found.early = str(push_to_main(repo, {SOURCE: "early\n", "notes.md": "x\n"}, "early"))
    found.head = str(push_to_main(repo, {SOURCE: "final\n", "README.md": "final\n"}, "head"))
    found.merge = commit(found.head, "squash", found.base)
    found.twin = commit(found.head, "twin", found.base)
    found.unrelated = commit(found.early, "unrelated")
    read("update-ref", "refs/heads/main", found.merge)
    found.docs = str(push_to_main(repo, {"README.md": "docs\n"}, "docs"))
    for name, text in LOCKS.items():
        setattr(found, name, str(push_to_main(repo, {"uv.lock": text}, name)))
    found.later = str(push_to_main(repo, {SOURCE: "later\n"}, "later"))
    # The twin is reachable from main, but only through a second parent.
    read("update-ref", "refs/remotes/origin/main",
         commit(found.later, "join", found.later, found.twin))
    read("merge-base", "--is-ancestor", found.twin, "refs/remotes/origin/main")
    # Git resolves a bare origin/main to this tag before the remote branch.
    read("update-ref", "refs/tags/origin/main", found.base)
    return found


def revision(world, commit: str) -> dict:
    return {"commit": commit, "tree": world.read("rev-parse", f"{commit}^{{tree}}")}


def at(minute: int) -> str:
    """The merge is at minute 60."""

    return f"2026-01-01T{minute // 60:02}:{minute % 60:02}:00Z"


def review(commit: str | None, kind: str = "bot", state: str = "COMMENTED", minute: int = 0,
           reviewer: int = 1) -> dict:
    return {"commit": commit, "state": state, "author_kind": kind, "reviewer": reviewer,
            "submitted_at": at(minute)}


def finding(commit: str, minute: int = 0, answered: int | None = None, changed: bool = False,
            kind: str = "bot", reviewer: int = 1) -> dict:
    return {"commit": commit, "author_kind": kind, "reviewer": reviewer, "lines_changed": changed,
            "submitted_at": at(minute), "answered_at": answered and at(answered)}


def check(commit: str, conclusion: str | None = "success", name: str = "unit", runs: int = 1):
    return {"name": name, "commit": commit, "conclusion": conclusion, "runs": runs,
            "completed_at": conclusion and "2026-01-01T00:00:00Z"}


@pytest.fixture
def record(world):
    """Complete evidence: every stage exact."""

    head = revision(world, world.head)
    return {
        "schema_version": 1, "pull_request": 7, "issues": {"5": "closes"},
        "commits": [revision(world, world.early), head], "head": head,
        "merge": revision(world, world.merge), "merged_at": "2026-01-01T01:00:00Z",
        "reviews": [review(world.head), review(world.head, "human", "APPROVED", reviewer=2)],
        "connector_comments_unused": 0, "findings": [],
        "required_checks_at_capture": ["unit"], "required_approvals_at_capture": 1,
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
                *(["--installed", installed, "--basis", basis] if installed else []),
                *([] if text else ["--format", "json"]), *options])
        output = capsys.readouterr()
        if code == 1:
            assert output.out == ""
            return SimpleNamespace(code=code, refusal=output.err)
        if text:
            return SimpleNamespace(code=code, text=output.out)
        result = json.loads(output.out)
        stages = {stage["stage"]: SimpleNamespace(**stage) for stage in result["stages"]}
        read = json.loads(path.read_bytes()).get("findings") is not None
        assert list(stages) == ["request", "review", *["findings"] * read, "checks", "approval",
                                "merge", "installation"]
        # The exit status is success only when no stage has a gap.
        gaps = [s.stage for s in stages.values() if s.answer not in ("exact", "matching_tree")]
        assert (code, result["first_gap"]) == ((2, gaps[0]) if gaps else (0, None))
        return SimpleNamespace(code=code, refusal="", result=result, **stages)

    return run


def test_complete_evidence_is_exact_after_main_moved_on(world, record, trace):
    """The default main is the remote branch, even beside a tag named origin/main."""

    found = trace(record, world.merge)
    assert found.code == 0
    assert {stage["answer"] for stage in found.result["stages"]} == {"exact"}
    assert (found.result["merged"], found.result["controller"]) == ("yes", "yes")
    text = trace(record, world.merge, text=True).text
    assert f"Merged?     yes: {world.merge[:12]} is on origin/main with" in text
    assert "Controller? yes: " in text and "Installed?" not in text
    assert "First gap:  none" in text
    assert f"Reviewed?   yes: {world.head[:12]} has the final content\n" in text
    assert "Findings?   no inline finding\n" in text
    assert "a digest was checked elsewhere; this script did not verify it" in text


@pytest.mark.parametrize(("where", "answer", "detail"), [
    ("early", "stale", "2 paths changed since"),
    ("twin", "matching_tree", "another commit with the head's exact tree"),
    ("unrelated", "mismatch", "not a commit of this change"),
    (ABSENT, "missing", "absent locally"),
    (None, "missing", "names no commit"),
])
def test_review_answer_against_the_final_head(world, record, trace, where, answer, detail):
    record["reviews"] = [review(getattr(world, where, where) if where else None)]
    found = trace(record, world.merge)
    assert found.review.answer == answer
    assert detail in found.review.detail


def test_the_best_review_is_reported_and_none_is_missing(world, record, trace):
    record["reviews"] = [review(world.head), review(world.early, minute=5)]
    assert trace(record).review.answer == "exact"
    record["reviews"] = []
    assert trace(record).review.answer == "missing"


def test_an_older_record_still_traces_and_says_what_it_could_not_read(world, record, trace):
    del record["connector_comments_unused"]
    note = "captured before clean connector reviews were read"
    found = trace(record, world.merge)
    assert found.code == 0
    assert found.review.answer == "exact" and note in found.review.detail
    record["reviews"] = []
    found = trace(record).review
    assert found.answer == "missing" and note in found.detail
    record["connector_comments_unused"] = 0
    assert trace(record).review.detail == "no review was recorded"
    del record["findings"]
    record["reviews"] = [review(world.head, "human", "APPROVED")]
    found, note = trace(record, world.merge), "captured before inline findings were read"
    assert (found.code, found.result["findings"]) == (0, note)
    assert found.review.detail.endswith(f"; {note}")


@pytest.mark.parametrize(("reviews", "said"), [
    ([], "no review was recorded"),
    ([("early", 1), ("head", 60), ("head", 61)], "yes: {head} has the final content"),
    ([("early", 2), ("twin", 1)], "yes: {twin} has the final content"),
    ([("early", 1), ("head", 61)], "only after the merge: {head} has the final content"),
    ([("early", 61)], "only after the merge: {early}; the last 2 of 3 commits had no review"),
    # No commit of the change is named, as after a force push. Then the newest review is given.
    ([("docs", 1), ("base", 2)],
     "an older revision: {base}; the last 3 of 3 commits had no review"),
    ([("early", 1), ("base", 2)],
     "an older revision: {early}; the last 2 of 3 commits had no review"),
    ([("early", 61), ("base", 1)],
     "an older revision: {base}; the last 3 of 3 commits had no review"),
])
def test_only_a_review_of_the_final_content_before_the_merge_is_a_yes(
    world, record, reviews, said,
):
    def answer() -> str:
        return change_trace.reviewed(change_trace.parse(json.dumps(record).encode()))

    record["commits"].insert(1, revision(world, world.twin))
    record["reviews"] = [review(getattr(world, where), minute=minute) for where, minute in reviews]
    assert answer() == said.format(
        **{name: getattr(world, name)[:12] for name in ("base", "early", "twin", "head")})
    record.update(merge=None, merged_at=None, checks=[])
    assert "after the merge" not in answer()


@pytest.mark.parametrize(("known", "answer", "said"), [
    ([{"answered": 5}], "exact", "0 of 1 open (not answered, lines unchanged); 1 answered"),
    ([{"answered": 5, "changed": True}, {"changed": True}], "stale",
     "0 of 2 open (not answered, lines unchanged); 1 not answered, but the lines changed since"
     "; 1 answered"),
    ([{}, {"changed": True}, {"minute": 61}], "missing",
     "2 of 3 open (not answered, lines unchanged); 1 not answered, but the lines changed since"
     "; 1 came after the merge"),
    ([{"answered": 60}, {"answered": 61}], "exact",
     "0 of 2 open (not answered, lines unchanged); 2 answered; 1 answered after the merge"),
])
def test_the_worst_inline_finding_decides(world, record, trace, known, answer, said):
    record["findings"] = [finding(world.early, **item) for item in known]
    found = trace(record, world.merge)
    assert (found.findings.answer, found.findings.detail) == (answer, said)
    assert found.result["findings"] == said
    for item, line in zip(known, found.findings.evidence, strict=True):
        assert line.startswith(f"bot finding at {world.early}")
        assert ("submitted after the merge" in line) == (item.get("minute") == 61)
        assert ("answered after the merge" in line) == (item.get("answered") == 61)
    assert f"Findings?   {said}\n" in trace(record, world.merge, text=True).text


def test_the_authors_reply_on_the_head_is_not_a_review(world, record, trace):
    record["reviews"] = [review(world.early), review(world.head, "author", minute=5)]
    found = trace(record).review
    assert found.answer == "stale"
    assert "ignored 1, dismissed or by the pull request author" in found.detail
    assert f"author COMMENTED at {world.head}: ignored" in found.evidence
    record["reviews"] = [review(world.head, "author", "APPROVED")]
    found = trace(record)
    assert (found.review.answer, found.approval.answer) == ("missing", "missing")
    assert found.result["reviewed"] == "no review was recorded"


def test_a_dismissed_review_counts_for_nothing(world, record, trace):
    record["reviews"] = [review(world.head, "human", "DISMISSED")]
    found = trace(record)
    assert (found.review.answer, found.approval.answer) == ("missing", "missing")
    assert f"human DISMISSED at {world.head}: ignored" in found.review.evidence
    assert found.result["reviewed"] == "no review was recorded"


@pytest.mark.parametrize(("decisions", "answer"), [
    ([(1, "APPROVED")], "exact"),
    ([(1, "APPROVED"), (1, "COMMENTED")], "exact"),
    ([(1, "CHANGES_REQUESTED"), (1, "COMMENTED")], "mismatch"),
    ([(1, "APPROVED"), (1, "CHANGES_REQUESTED")], "mismatch"),
    ([(1, "CHANGES_REQUESTED"), (1, "APPROVED")], "exact"),
    ([(1, "CHANGES_REQUESTED"), (2, "APPROVED")], "mismatch"),
    ([(1, "APPROVED"), (1, "DISMISSED")], "missing"),
    ([(1, "CHANGES_REQUESTED"), (1, "DISMISSED"), (2, "APPROVED")], "exact"),
])
def test_approval_follows_each_reviewers_latest_decision(world, record, trace, decisions, answer):
    ordered = [review(world.head, "human", state, minute, reviewer)
               for minute, (reviewer, state) in enumerate(decisions)]
    for reviews in (ordered, ordered[::-1]):  # Time decides, not the order in the record.
        record["reviews"] = reviews
        found = trace(record).approval
        assert found.answer == answer
        assert ("requests changes" in found.detail) == (answer == "mismatch")


def test_approval_is_never_inferred(world, record, trace):
    record["required_approvals_at_capture"] = 0
    record["reviews"] = [review(world.head, "bot", "APPROVED"),
                         review(world.head, "bot", "NO_FINDINGS"),
                         review(world.head, "human", reviewer=2)]
    found = trace(record, world.merge)
    assert (found.merge.answer, found.approval.answer) == ("exact", "missing")
    assert "the ruleset at capture required 0" in found.approval.detail
    record["reviews"] = [review(world.early, "human", "APPROVED")]
    assert trace(record).approval.answer == "stale"


def test_evidence_from_after_the_merge_says_so(world, record, trace):
    on_time, late = (review(world.head, "human", "APPROVED", minute) for minute in (60, 61))
    record["reviews"] = [late]
    found = trace(record)
    for stage in (found.review, found.approval):
        assert stage.answer == "exact"
        assert "after the merge" in stage.detail and "after the merge" in stage.evidence[0]
    record["reviews"] = [on_time, late]
    found = trace(record).review  # Evidence from before the merge is preferred.
    assert "after the merge" not in found.detail
    assert ["after the merge" in line for line in found.evidence] == [True, False]
    late["state"] = "CHANGES_REQUESTED"
    found = trace(record).approval
    assert found.answer == "mismatch" and "after the merge" in found.detail


@pytest.mark.parametrize(("head", "merge", "answer"), [
    ("none", "none", "missing"),
    ("success", "none", "matching_tree"),
    ("success", "success", "exact"),
    ("none", "success", "exact"),
    ("failure", "none", "mismatch"),
    ("skipped", "none", "mismatch"),
    ("failure", "success", "mismatch"),
    ("success", "failure", "mismatch"),
    (None, "none", "missing"),
    ("success", None, "matching_tree"),
    ("none", None, "missing"),
])
def test_a_check_is_judged_for_the_revision_that_merged(world, record, trace, head, merge, answer):
    record["checks"] = [check(commit, conclusion, runs=2) for commit, conclusion in (
        (world.head, head), (world.merge, merge)) if conclusion != "none"]
    found = trace(record, world.merge).checks
    said = [f"{where} no run" if conclusion == "none"
            else f"{where} {conclusion or 'unfinished'} (latest of 2)"
            for where, conclusion in (("head", head), ("merge commit", merge))]
    assert found.evidence == [f"unit: {answer}: {said[0]}; {said[1]}"]
    assert found.answer == answer


def test_a_head_check_carries_over_only_with_the_tree(world, record, trace):
    record["checks"] = [check(world.head)]
    record["merge"] = revision(world, world.later)
    found = trace(record).checks
    assert found.answer == "stale" and "differs from the head" in found.detail
    record["merge"] = {"commit": ABSENT, "tree": OTHER}
    found = trace(record).checks
    assert found.answer == "missing" and "cannot be compared" in found.detail
    record.update(merge=None, merged_at=None)
    assert trace(record).checks.answer == "exact"


def test_combined_checks_are_the_worst_and_never_vacuous(world, record, trace):
    record["required_checks_at_capture"] = ["unit", "absent", "failed"]
    record["checks"].append(check(world.head, "failure", "failed"))
    found = trace(record).checks
    assert found.answer == "mismatch"
    assert [line.split(": ")[1] for line in found.evidence] == ["exact", "missing", "mismatch"]
    assert "1 of 3 required contexts hold" in found.detail
    assert "at capture, not at the merge" in found.detail
    record["required_checks_at_capture"].remove("failed")
    record["checks"].pop()
    assert trace(record).checks.answer == "missing"
    record["required_checks_at_capture"], record["checks"] = [], []
    assert trace(record).checks.answer == "missing"


@pytest.mark.parametrize(("where", "answer", "detail"), [
    ("later", "mismatch", "differs from the head"),
    ("twin", "mismatch", "not on the first-parent line of local origin/main"),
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
    ("windows", "mismatch", "newer and its history includes this merge"),
    ("swapped", "mismatch", "newer and its history includes this merge"),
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
    assert found.result["controller"] == change_trace.VERDICT[answer]
    if where:
        assert any("an operator said so; this script did not verify it" in line
                   for line in found.installation.evidence)


def test_the_installation_says_what_it_cannot_show(world, record, trace):
    nothing, outside = "contains nothing the controller installs", "outside the controller"
    found = trace(record, world.merge).installation.detail
    assert nothing not in found and f"2 of 3 changed paths are {outside}" in found
    assert "does not show whether they were delivered" in found

    record["checks"].pop()
    record["merge"] = revision(world, world.docs)
    found = trace(record, world.merge)
    assert found.installation.answer == "matching_tree"
    assert "the installed commit is older" in found.installation.detail
    assert nothing in found.installation.detail
    assert f"1 of 1 changed paths are {outside}" in found.installation.detail
    assert not found.result["controller"].startswith("yes")

    for where in ("later", "dev_lock"):
        record["merge"] = revision(world, getattr(world, where))
        found = trace(record, getattr(world, where)).installation.detail
        assert nothing not in found and outside not in found

    # After a rebase merge, the first parent already holds part of the change.
    record["merge"] = record["head"]
    found = trace(record, world.head, "--main", world.head)
    assert (found.merge.answer, found.installation.answer) == ("exact", "exact")
    assert "which paths this change touched is unknown" in found.installation.detail


def test_an_absent_head_stays_absent_and_is_not_success(world, record, trace, tmp_path):
    """A partial clone whose origin holds the object must not be asked for it."""

    partial = tmp_path / "partial.git"

    def plain(*arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(partial), *arguments], capture_output=True,
                              stdin=subprocess.DEVNULL, check=False)

    partial.mkdir()
    for arguments in (("init", "-q", "--bare"),
                      ("fetch", "-q", str(world.repo), "main:refs/remotes/origin/main"),
                      ("config", "core.repositoryformatversion", "1"),
                      ("config", "extensions.partialClone", "origin"),
                      ("config", "remote.origin.promisor", "true"),
                      ("config", "remote.origin.url", str(world.repo))):
        assert plain(*arguments).returncode == 0
    record["reviews"] = [review(world.early)]
    record["checks"].pop()
    found = trace(record, world.merge, repo=partial)
    assert found.merge.answer == "missing" and "the head is absent" in found.merge.detail
    assert "an unknown number of paths" in found.review.detail
    assert found.checks.answer == "missing" and "cannot be compared" in found.checks.detail
    held = plain("cat-file", "--batch-all-objects", "--batch-check").stdout
    assert world.merge.encode() in held and world.head.encode() not in held
    # Control: ordinary Git does fetch the object from this origin.
    assert plain("cat-file", "-e", world.head).returncode == 0


def damaged(record: dict) -> dict[str, bytes]:
    whole = json.dumps(record).encode()

    def changed(**fields: object) -> bytes:
        return json.dumps({**record, **fields}).encode()

    def reviewed(**fields: object) -> bytes:
        return changed(reviews=[{**record["reviews"][0], **fields}])

    def found(**fields: object) -> bytes:
        return changed(findings=[{**finding(ABSENT), **fields}])

    return {
        "empty": b"", "truncated": whole[:-20], "not utf-8": b"\xff" + whole, "list": b"[]",
        "trailing": whole + b"{}",
        "repeated key": whole.replace(b"{", b'{"pull_request": 7, ', 1),
        "unknown field": changed(login="someone"),
        "unknown nested field": reviewed(login="someone"),
        "wrong schema": changed(schema_version=2),
        "missing field": json.dumps({k: v for k, v in record.items() if k != "checks"}).encode(),
        "wrong type": changed(pull_request="7"),
        "short commit": reviewed(commit="abc"),
        "unknown author": reviewed(author_kind="someone"),
        "unknown state": reviewed(state="PENDING"),
        "connector state from a person": reviewed(state="NO_FINDINGS", author_kind="human"),
        "connector state without a count": changed(connector_comments_unused=None, reviews=[
            {**record["reviews"][0], "state": "NO_FINDINGS"}]),
        "negative count": changed(connector_comments_unused=-1),
        "text of a finding": found(body="someone"),
        "finding by the author": found(author_kind="author"),
        "finding without a commit": found(commit=None),
        "reviewer is not an ordinal": reviewed(reviewer="someone"),
        "impossible time": reviewed(submitted_at="2026-99-99T25:00:00Z"),
        "time without a zone": changed(merged_at="2026-01-01T01:00:00"),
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
    assert "of bounded size" in trace(raw + b" ", world.merge).refusal


def test_unusable_input_is_a_named_refusal_and_never_a_gap(world, record, trace, tmp_path, capsys):
    assert "arguments_invalid" in trace(record, world.merge[:12]).refusal
    assert "arguments_invalid" in trace(record, None, "--installed", world.merge).refusal
    assert "main_unresolved" in trace(record, None, "--main", "absent").refusal
    assert "review_git_failed" in trace(record, repo=tmp_path).refusal
    shallow = tmp_path / "shallow.git"
    subprocess.run(["git", "clone", "-q", "--bare", "--depth", "1", world.repo.as_uri(),
                    str(shallow)], check=True, capture_output=True, stdin=subprocess.DEVNULL)
    assert "repository_shallow" in trace(record, None, "--main", "main", repo=shallow).refusal
    assert change_trace.main(["trace"]) == 1
    assert change_trace.main(["trace", "--record", str(tmp_path / "none"),
                              "--repository", str(world.repo)]) == 1
    assert "file_or_program_unavailable" in capsys.readouterr().err


def test_record_text_cannot_write_to_the_terminal(world, record, trace):
    hostile = "unit\x1b[2J\r\nMerged? yes\u202e\x7f"
    record["required_checks_at_capture"] = [hostile]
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
*options, path = sys.argv[1:]
rendered = ["-H", "Accept: application/vnd.github.html+json"] if path.endswith("/pulls/7") else []
assert options == ["api", "--method", "GET", *rendered]
assert sys.stdin.read() == ""
url = urlsplit(path)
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
AUTHOR, BOT, HUMAN = ({**PERSON, "id": 7700000 + number, "type": kind}
                      for number, kind in enumerate(("User", "Bot", "User")))
CODEX = {"login": "chatgpt-codex-connector[bot]", "id": 199175422, "type": "Bot"}
# As the connector posts it, with the commit filled in.
SUMMARY = (
    '<!-- codex-pull-request-review-summary -->\n<!-- codex-review-state:v1 {"code_review":'
    '{"commit_sha":"COMMIT","has_any_findings":false,"has_unresolved_findings":false,'
    '"status":"completed"},"security_review":{"commit_sha":null,"has_any_findings":null,'
    f'"has_unresolved_findings":null,"status":null}}}} -->\n\n<details>\n{PRIVATE}</details>')
RECEIPT = ("<!-- codex-review-receipt:v1 -->\n\nCodex Review: Didn't find any major issues.\n\n"
           f"**Reviewed commit:** `{PRIVATE}`")
API = "repos/owner/name"
SITE = "https://github.example/owner/name"
RULES = f"{API}/rules/branches/main"
COMMENTS = f"{API}/issues/7/comments"
INLINE = f"{API}/pulls/7/comments"


def issue(number: int, site: str = SITE, kind: str = "issues") -> str:
    """A reference as GitHub renders it. Only ``href`` tells a pull request from an issue."""
    return (f'<a class="issue-link js-issue-link" data-id="1" data-url="{site}/issues/{number}" '
            f'href="{site}/{kind}/{number}">#{number}</a>')


def run(identity: int, commit: str, conclusion: str | None = "success", minute: int = 0,
        app: int = 9) -> dict:
    return {"id": identity, "name": "unit / a", "head_sha": commit,
            "app": {"id": app, "owner": PERSON}, "conclusion": conclusion,
            "status": "completed" if conclusion else "in_progress", "output": {"text": PRIVATE},
            "completed_at": conclusion and f"2026-01-01T00:{minute:02}:00Z"}


def comment(body: str | None, user: dict | None = CODEX, minute: int = 50) -> dict:
    """The connector posts the comment when a review starts and edits it when the review ends."""
    return {"id": minute, "user": user, "body": body, "created_at": at(0), "updated_at": at(minute),
            "performed_via_github_app": {"id": 1144995, "owner": PERSON}}


def inline(minute: int, user: dict, commit: str, **fields: object) -> dict:
    """A comment on a line. GitHub names the opening comment in every reply, and in no opener."""
    return {"id": minute, "user": user, "original_commit_id": commit, "commit_id": OTHER,
            "subject_type": "line", "line": 3, "created_at": at(minute), "updated_at": at(99),
            "pull_request_review_id": minute,
            "body": PRIVATE, "path": PRIVATE, "html_url": PERSON["html_url"], **fields}


def requires(ruleset: int, app: int | None) -> dict:
    return {"type": "required_status_checks", "ruleset_id": ruleset, "parameters": {
        "required_status_checks": [{"context": "unit / a", "integration_id": app}]}}


def api(world, record) -> dict:
    """GitHub's answers for the complete record, with the text that must not be saved."""

    def posted(identity: int, user: dict, commit: str, state: str):
        return {"id": identity, "user": user, "commit_id": commit, "state": state,
                "body": PRIVATE, "submitted_at": f"2026-01-01T00:{identity:02}:00Z"}

    return {
        f"{API}/pulls/7": {
            "user": AUTHOR, "commits": 2, "merged": True, "merged_at": record["merged_at"],
            "merge_commit_sha": world.merge, "head": {"sha": world.head, "label": PRIVATE},
            "base": {"ref": "main", "repo": {"html_url": SITE}}, "title": PRIVATE,
            "body_html": f'<p><span class="issue-keyword">Closes</span> {issue(5)}, {issue(6)}. '
                         f"{PRIVATE}<br>\nRefs {issue(8)}, {issue(5)}</p>"},
        f"{API}/pulls/7/commits": [
            {"sha": item["commit"], "author": PERSON, "commit": {
                "tree": {"sha": item["tree"]}, "message": PRIVATE, "author": {"email": PRIVATE}}}
            for item in record["commits"]],
        f"{API}/git/commits/{world.merge}": {
            "tree": {"sha": record["merge"]["tree"]}, "author": {"email": PRIVATE}},
        f"{API}/pulls/7/reviews": [
            posted(1, BOT, world.early, "COMMENTED"), posted(2, HUMAN, world.head, "APPROVED"),
            posted(3, AUTHOR, world.head, "COMMENTED"), posted(4, HUMAN, world.head, "COMMENTED"),
            posted(5, AUTHOR, world.head, "PENDING")],
        COMMENTS: [comment(PRIVATE, HUMAN)],
        INLINE: [inline(1, BOT, world.early), inline(3, AUTHOR, world.early, in_reply_to_id=1)],
        RULES: [
            {"type": "deletion"}, requires(1, 9), requires(2, 9),
            {"type": "pull_request", "parameters": {"required_approving_review_count": 0}}],
        # The newest run finished first, and another application posted a later one.
        f"{API}/commits/{world.head}/check-runs unit / a": [
            run(12, world.head, "success", 3), run(11, world.head, "failure", 9),
            run(13, world.head, "failure", 9, app=8)],
        f"{API}/commits/{world.merge}/check-runs unit / a": [],
    }


@pytest.fixture
def capture(tmp_path, monkeypatch, capsys):
    script = tmp_path / "gh.py"
    script.write_text(STAND_IN, encoding="utf-8")
    monkeypatch.setattr(change_trace, "GH", (sys.executable, "-I", "-B", str(script)))
    out = tmp_path / "captured.json"

    def captured(answers: dict, save: bool = True) -> SimpleNamespace:
        script.with_suffix(".json").write_text(json.dumps(answers), encoding="utf-8")
        code = change_trace.main(["capture", "--repo", "owner/name", "--pr", "7",
                                  *(["--out", str(out)] if save else [])])
        text, error = capsys.readouterr()
        return SimpleNamespace(code=code, out=out, text=text, error=error)

    return captured


def test_capture_saves_public_facts_that_trace_accepts(world, record, capture, trace):
    found = capture(api(world, record))
    assert (found.code, found.error) == (0, "")
    raw = found.out.read_bytes()
    assert PRIVATE.encode() not in raw and b"http" not in raw and b"77000" not in raw
    assert json.loads(raw) == {
        **{key: record[key] for key in (
            "schema_version", "pull_request", "commits", "head", "merge", "merged_at")},
        "issues": {"5": "closes", "8": "refs"},
        "reviews": [review(world.early, "bot", "COMMENTED", 1, 1),
                    review(world.head, "human", "APPROVED", 2, 2),
                    review(world.head, "author", "COMMENTED", 3, 3),
                    review(world.head, "human", "COMMENTED", 4, 2)],
        "connector_comments_unused": 0, "findings": [finding(world.early, 1, answered=3)],
        "required_checks_at_capture": ["unit / a"], "required_approvals_at_capture": 0,
        "checks": [{**check(world.head, "success", "unit / a", 2),
                    "completed_at": "2026-01-01T00:03:00Z"}],
    }
    traced = trace(raw, world.merge)
    assert (traced.checks.answer, traced.review.answer, traced.approval.answer) == (
        "matching_tree", "exact", "exact")

    again = capture(api(world, record))
    assert again.code == 1 and again.error.startswith("refused: record_exists: ")
    assert found.out.read_bytes() == raw


def test_capture_answers_before_the_merge_without_a_file(world, record, capture):
    answers = api(world, record)
    lines = (f"Pull request #7 at {world.head[:12]}, %s\n"
             f"Reviewed?   yes: {world.head[:12]} has the final content\n"
             "Findings?   0 of 1 open (not answered, lines unchanged); 1 answered\n")
    for merged, save in (("merged", True), ("not merged", False)):
        found = capture(answers, save)
        assert (found.code, found.text, found.error) == (0, lines % merged, "")
        assert found.out.exists() == save
        found.out.unlink(missing_ok=True)
        answers[f"{API}/pulls/7"] |= {"merged": False, "merged_at": None}


def test_a_finding_opens_a_thread_and_the_author_or_a_person_answers(world, record, capture):
    def reply(minute: int, user: dict) -> dict:
        return inline(minute, user, world.head, in_reply_to_id=1)

    def known(*comments: dict) -> list[dict]:
        return json.loads(saved(capture(api(world, record) | {INLINE: list(comments)})))["findings"]

    opener = inline(1, BOT, world.early)
    # No answer: the reviewer's own reply, another bot's and one in another thread.
    assert known(opener, reply(2, BOT), reply(3, CODEX), reply(4, AUTHOR) | {
        "in_reply_to_id": 9}) == [finding(world.early, 1)]
    assert known(opener, reply(3, CODEX), reply(5, HUMAN), reply(4, AUTHOR)) == [
        finding(world.early, 1, answered=4)]
    person = inline(1, HUMAN, world.early)
    assert known(person, reply(2, HUMAN)) == [finding(world.early, 1, kind="human", reviewer=2)]
    # A bot that opened the pull request answers as its author, and its own threads do not count.
    answers = api(world, record)
    answers[f"{API}/pulls/7"]["user"] = CODEX
    answers[INLINE] = [opener, reply(2, CODEX), inline(3, CODEX, world.head)]
    assert json.loads(saved(capture(answers)))["findings"] == [finding(world.early, 1, answered=2)]
    # Only a comment on a line loses it when outdated. An account without a review is new here.
    assert known(inline(1, CODEX, world.early, line=None),
                 inline(2, CODEX, world.head, line=None, subject_type="file")) == [
        finding(world.early, 1, changed=True, reviewer=4), finding(world.head, 2, reviewer=4)]


@pytest.mark.parametrize(("state", "body", "opens", "counts"), [
    ("COMMENTED", "", False, False), ("COMMENTED", "", True, True),
    ("COMMENTED", PRIVATE, False, True), ("APPROVED", "", False, True)])
def test_a_reply_alone_is_no_review_of_the_newest_commit(
        world, record, capture, state, body, opens, counts):
    """GitHub wraps every reply in a review object that names the newest commit."""
    answers = api(world, record)
    first, wrapper = answers[f"{API}/pulls/7/reviews"][0], {
        "id": 4, "user": HUMAN, "commit_id": world.head, "state": state, "body": body,
        "submitted_at": at(4)}
    answers[f"{API}/pulls/7/reviews"] = [first, wrapper]
    answers[INLINE] = [inline(1, BOT, world.early), inline(4, HUMAN, world.head, in_reply_to_id=1)]
    if opens:
        answers[INLINE].append(inline(5, HUMAN, world.head, pull_request_review_id=4))
    found = capture(answers, save=False)
    assert ("Reviewed?   yes" in found.text, found.error) == (counts, ""), found.text


def saved(result: SimpleNamespace) -> bytes:
    assert (result.code, result.error) == (0, "")
    raw = result.out.read_bytes()
    result.out.unlink()
    return raw


@pytest.mark.parametrize(("where", "minute", "answer", "late"), [
    ("head", 61, "exact", True), ("early", 50, "stale", False),
    ("twin", 50, "matching_tree", False)])
def test_a_clean_connector_review_counts_like_a_review_object(
    world, record, capture, trace, where, minute, answer, late,
):
    commit = getattr(world, where)
    raw = saved(capture(api(world, record) | {f"{API}/pulls/7/reviews": [], COMMENTS: [
        comment(SUMMARY.replace("COMMIT", commit), minute=minute)]}))
    assert json.loads(raw)["reviews"] == [review(commit, "bot", "NO_FINDINGS", minute)]
    assert not any(text in raw for text in (PRIVATE.encode(), b"codex", b"199175422"))
    found = trace(raw).review
    assert found.answer == answer and "without a usable result" not in found.detail
    assert ("submitted after the merge" in found.detail) == late
    assert found.evidence[0].startswith(f"bot NO_FINDINGS at {commit}")


@pytest.fixture
def heard(world, record, monkeypatch):
    """The real capture over these connector comments, with the answers of ``gh`` in memory."""

    answers = api(world, record) | {f"{API}/pulls/7/reviews": [], RULES: []}
    monkeypatch.setattr(change_trace, "github", lambda path, *_: answers[path])
    monkeypatch.setattr(change_trace, "pages", answers.__getitem__)

    def captured(*bodies: str) -> bytes:
        answers[COMMENTS] = [comment(body.replace("COMMIT", world.head) or None, minute=minute)
                             for minute, body in enumerate(bodies, 1)]
        return change_trace.capture("owner/name", 7)

    return captured


def test_an_unusable_connector_comment_is_counted_and_never_evidence(world, heard, trace):
    empty = SUMMARY[SUMMARY.index('{"commit_sha":null'):SUMMARY.index("} -->")]
    found = SUMMARY[SUMMARY.index('{"commit_sha":"COMMIT"'):SUMMARY.index(',"security_review"')]
    changes = [
        # The code review is clean, and the security review has findings, is running or failed.
        (empty, found.replace("false", "true")),
        (empty, empty.replace('"status":null', '"status":"running"')),
        (empty, empty.replace('"status":null', '"status":"failed"')),
        ('{"code_review"', '{"partial":true,"code_review"'), ("null}} -->", "null}} --> partial"),
        ('"completed"', '"running"'), ('"completed"', '"failed"'), ('"completed"', "null"),
        ('"COMMIT"', "null"), ("COMMIT", world.head[:10]),
        # Findings that no review object holds, and two answers that contradict each other.
        ("false", "true"), ('any_findings":false', 'any_findings":true'),
        ('unresolved_findings":false', 'unresolved_findings":true'),
        ("false", "null"), ("false", "0"), ('"status":"completed"', '"state":"completed"'),
        ('"status":"completed"', '"status":"completed","partial":true'),
        ('"status":"completed"', '"status":"running","status":"completed"'),
        ('"security_review"', '"other_review"'), ("null}}", "null}"), (":v1 ", ":v2 "),
        ('"completed"', "[" * 9999),
        ("-->\n<!--", "-->\n\n<!--"), ("<!-- codex-pull", "> <!-- codex-pull"),
        (SUMMARY, "**Reviewed commit:** `COMMIT`"), (SUMMARY, "")]
    assert all(old in SUMMARY for old, _ in changes)
    for change in changes:  # One at a time, because two summaries are refused for that alone.
        raw = heard(SUMMARY.replace(*change))
        saw = json.loads(raw)
        assert (saw["reviews"], saw["connector_comments_unused"]) == ([], 1), change
    stage = trace(raw).review
    assert stage.answer == "missing"
    assert stage.detail.endswith("; connector comments without a usable result: 1")


@pytest.mark.parametrize(("bodies", "reviews", "unused"), [
    ([RECEIPT, SUMMARY, RECEIPT], 1, 0),
    ([RECEIPT, RECEIPT], 0, 2),
    ([RECEIPT, SUMMARY.replace('"completed"', '"running"')], 0, 2),
    # Any other connector comment is still counted, and so is a receipt of an unknown version.
    ([SUMMARY, "Codex could not start a review."], 1, 1),
    ([SUMMARY, RECEIPT.replace(":v1", ":v2")], 1, 1),
    # Two summaries are no evidence, whatever each of them says.
    ([SUMMARY, SUMMARY], 0, 2),
    ([SUMMARY, SUMMARY.replace(":v1", ":v2"), RECEIPT], 0, 3),
])
def test_only_one_usable_summary_replaces_the_receipts(world, heard, bodies, reviews, unused):
    found = json.loads(heard(*bodies))
    assert [(item["commit"], item["state"]) for item in found["reviews"]] == (
        [(world.head, "NO_FINDINGS")] * reviews)
    assert found["connector_comments_unused"] == unused


def test_the_same_text_from_another_account_is_ignored(world, record, capture):
    users = [HUMAN, BOT, AUTHOR, {**CODEX, "id": 7700009},
             {**CODEX, "id": 7700009, "type": "User"}, None]
    found = json.loads(saved(capture(api(world, record) | {
        f"{API}/pulls/7/reviews": [], COMMENTS: [
            comment(SUMMARY.replace("COMMIT", world.head), user, minute)
            for minute, user in enumerate(users, 1)]})))
    assert (found["reviews"], found["connector_comments_unused"]) == ([], 0)


def test_connector_findings_are_read_from_the_review_object(world, record, capture, trace):
    answers = api(world, record)
    held = {**answers[f"{API}/pulls/7/reviews"][0], "user": CODEX}
    summary = comment(SUMMARY.replace("false", "true").replace("COMMIT", world.early))
    receipt = comment(RECEIPT, minute=51)
    answers |= {f"{API}/pulls/7/reviews": [held], COMMENTS: [summary, receipt]}
    raw = saved(capture(answers))
    found = json.loads(raw)
    assert found["reviews"] == [review(world.early, minute=1)]
    assert found["connector_comments_unused"] == 0 and trace(raw).review.answer == "stale"
    # A later clean review of the head is newer evidence from the same reviewer.
    answers[COMMENTS] = [comment(SUMMARY.replace("COMMIT", world.head))]
    raw = saved(capture(answers))
    assert json.loads(raw)["reviews"] == [
        review(world.early, minute=1), review(world.head, "bot", "NO_FINDINGS", 50)]
    assert trace(raw).review.answer == "exact"
    # Another reviewer's object does not hold the connector's findings.
    held["user"], answers[COMMENTS] = BOT, [summary, receipt]
    assert json.loads(saved(capture(answers)))["connector_comments_unused"] == 2


def test_an_unfinished_rerun_replaces_an_older_success(world, record, capture, trace):
    answers = api(world, record)
    answers[f"{API}/commits/{world.head}/check-runs unit / a"] = [
        run(21, world.head), run(22, world.head, None)]
    raw = capture(answers).out.read_bytes()
    assert json.loads(raw)["checks"] == [check(world.head, None, "unit / a", 2)]
    found = trace(raw, world.merge).checks
    assert found.answer == "missing"
    assert "head unfinished (latest of 2)" in found.evidence[0]


@pytest.mark.parametrize("app", [8, None])
def test_one_context_bound_to_two_applications_is_refused(world, record, capture, app):
    answers = api(world, record)
    answers[RULES][2] = requires(2, app)
    found = capture(answers)
    assert found.code == 1 and "required_check_ambiguous" in found.error
    assert not found.out.exists()


def test_capture_reads_every_page_or_refuses(world, record, capture, monkeypatch):
    answers = api(world, record)
    key = f"{API}/pulls/7/reviews"
    many = [{**answers[key][0], "id": number} for number in range(1, 201)]
    monkeypatch.setattr(change_trace, "PAGES", 2)
    answers[key] = many[:199]
    found = capture(answers)
    assert found.code == 0 and len(json.loads(found.out.read_bytes())["reviews"]) == 199
    found.out.unlink()
    for listed, reason in (
        (many, "github_page_limit: repos/owner/name/pulls/7/reviews fills 2 pages"),
        # A shift between two reads repeats the last item of page one on page two.
        ([*many[:100], {**many[99], "body": "edited"}, *many[101:150]], "repeats an item"),
        ({}, "is not a list"),
    ):
        answers[key] = listed
        found = capture(answers)
        assert found.code == 1 and reason in found.error and not found.out.exists()


def test_capture_does_not_take_the_test_merge_for_a_merge(world, record, capture):
    answers = api(world, record)
    answers[f"{API}/pulls/7"] |= {"merged": False, "merged_at": None}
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
        del answers[f"{API}/{path}"]
    else:
        answers[f"{API}/{path}"] |= change
    found = capture(answers)
    assert found.code == 1 and found.error.startswith(f"refused: {name}: ")
    assert PRIVATE not in found.error and not found.out.exists()


def test_capture_bounds_one_answer_and_refuses_foreign_runs(world, record, capture, monkeypatch):
    answers = api(world, record)
    answers[f"{API}/commits/{world.head}/check-runs unit / a"][0]["head_sha"] = world.early
    assert "github_response_unrecognized" in capture(answers).error
    monkeypatch.setattr(change_trace, "MAX_BYTES", 64)
    assert "github_output_exceeded" in capture(answers).error


@pytest.mark.parametrize(("html", "found"), [
    (f"Closes {issue(1)}, {issue(2)} and refs: {issue(3)}. unfixes {issue(4)}",
     {"1": "closes", "3": "refs"}),
    (f"Refs {issue(1)}, {issue(2)}<br>\nFixes {issue(2)}", {"1": "refs", "2": "closes"}),
    # GitHub leaves a number in any kind of code as plain text.
    (f"<pre><code>Closes #1\n</code></pre><code>Refs #3</code> Refs {issue(2)}", {"2": "refs"}),
    (f"Closes the {issue(1)}", {}),
    (f"Refs {issue(1, SITE + '2')} Refs {issue(3, kind='pull')}", {}),
])
def test_an_issue_link_is_one_that_github_rendered(html, found):
    assert change_trace.links(html, f"{SITE}/issues") == found


def test_the_documented_command_runs(world, record, tmp_path):
    """The command in the tracking guide, with its placeholders filled and nothing added."""

    guide = (ROOT / "docs/WORK_TRACKING.md").read_text(encoding="utf-8")
    (line,) = (line for line in guide.splitlines() if "scripts.change_trace trace" in line)
    path = tmp_path / "record.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    values = {"<file>": str(path), ".": str(world.repo), "<commit>": world.merge}
    command = [values.get(word, word) for word in line.split()]
    assert command[:3] == ["uv", "run", "python"] and "--main" not in command
    found = subprocess.run([sys.executable, "-B", *command[3:]], cwd=ROOT, timeout=60, text=True,
                           stdin=subprocess.DEVNULL, capture_output=True, check=False)
    assert (found.returncode, found.stderr) == (0, "")
    assert f"Merged?     yes: {world.merge[:12]} is on origin/main" in found.stdout
    for text in (" ".join(guide.split()), " ".join(str(change_trace.__doc__).split())):
        assert "required check names are kept as configured" in text.lower()
