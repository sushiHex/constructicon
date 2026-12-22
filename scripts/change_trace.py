"""Trace one merged change from its request to the installed revision.

``capture`` reads one pull request through ``gh`` GETs and saves its public facts. It is the
only networked step and stores no login, name, address, body or URL. ``trace`` reads that
record and local Git objects only. Neither approves, merges, installs or verifies a host.

Exit status: 0 every stage is exact or matching_tree, 2 a traced gap, 1 a refusal.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from threading import Timer
from typing import Annotated, Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from scripts.ci.m8_host_artifacts import LOCK, PACKAGE_SOURCE, controller_closure

from constructicon.core.identity import parse_json_value
from constructicon.substrate.git.review_process import git

GH = ("gh",)
PER_PAGE, PAGES, MAX_BYTES = 100, 10, 16 << 20
LINK = re.compile(r"\b(?:(close[sd]?|fix(?:e[sd])?|resolve[sd]?)|refs?)\b:?\s+(#\d+(?:,\s*#\d+)*)",
                  re.IGNORECASE)
# Best to worst. A known contradiction outranks an absence, so none is hidden by one.
VERDICT = {"exact": "yes", "matching_tree": "yes, as identical installable content",
           "stale": "no, an older revision", "missing": "not shown",
           "mismatch": "not this revision"}
RANK = {answer: rank for rank, answer in enumerate(VERDICT)}
BASIS = {"statement": "an operator said so; this script did not verify it",
         "measured": "a digest was checked elsewhere; this script did not verify it"}

Oid = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
When = Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")]
Word = Annotated[str, Field(pattern=r"^[A-Za-z_]{1,40}$")]
Context = Annotated[str, Field(min_length=1, max_length=200)]
Count = Annotated[int, Field(ge=1)]


class Facts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Link(Facts):
    issue: Count
    link: Literal["closes", "refs"]


class Revision(Facts):
    commit: Oid
    tree: Oid


class Review(Facts):
    commit: Oid | None
    state: Word
    # GitHub also wraps the pull request author's own thread replies in review objects.
    author_kind: Literal["bot", "human", "author"]
    submitted_at: When


class Check(Facts):
    name: Context
    commit: Oid
    conclusion: Word | None
    completed_at: When | None
    runs: Count


class Required(Facts):
    """The active ruleset is current state, not necessarily what applied at the merge."""

    checks: list[Context]
    approvals: Annotated[int, Field(ge=0)] | None


class Record(Facts):
    schema_version: Literal[1]
    pull_request: Count
    issues: list[Link]
    commits: Annotated[list[Revision], Field(min_length=1)]
    head: Revision
    merge: Revision | None
    merged_at: When | None
    reviews: list[Review]
    required_at_capture: Required
    checks: list[Check]

    @model_validator(mode="after")
    def consistent(self) -> Record:
        subjects = [(c.name, c.commit) for c in self.checks]
        allowed = {(name, revision.commit) for name in self.required_at_capture.checks
                   for revision in (self.head, self.merge) if revision}
        for holds, fault in (
            (self.commits[-1] == self.head, "head is not the last commit"),
            ((self.merge is None) == (self.merged_at is None), "merge and merged_at disagree"),
            (len(set(subjects)) == len(subjects), "a check repeats"),
            (allowed.issuperset(subjects), "a check is not required on the head or merge"),
            (all((c.conclusion is None) == (c.completed_at is None) for c in self.checks),
             "conclusion and completed_at disagree"),
        ):
            if not holds:
                raise ValueError(fault)
        return self


def parse(raw: bytes) -> Record:
    """The one reader: capture saves only what trace accepts."""
    if len(raw) > MAX_BYTES:
        raise ValueError("record_invalid: too large")
    try:
        text = raw.decode("utf-8")
        parse_json_value(text)  # Refuses a repeated key, which pydantic would collapse.
        return Record.model_validate_json(text)
    except ValidationError as error:
        first = error.errors(include_input=False, include_url=False)[0]
        where = ".".join(map(str, first["loc"])) or "record"
        raise ValueError(f"record_invalid: {where}: {first['msg']}") from None
    except (ValueError, RecursionError):
        raise ValueError("record_invalid: not one complete JSON value") from None


def github(path: str) -> Any:
    with subprocess.Popen([*GH, "api", "--method", "GET", path], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        assert child.stdout is not None
        timer = Timer(60, child.kill)
        timer.start()
        try:
            raw = child.stdout.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError(f"github_output_exceeded: {path}")
            if code := child.wait():
                raise ValueError(f"github_read_failed: {path} exited {code} (60 second limit)")
        finally:
            timer.cancel()
            child.kill()
    return json.loads(raw)


def pages(path: str, key: str | None = None) -> list[Any]:
    items: list[Any] = []
    for page in range(1, PAGES + 1):
        found = github(f"{path}{'&' if '?' in path else '?'}per_page={PER_PAGE}&page={page}")
        batch = found[key] if key else found
        items += batch
        if len(batch) < PER_PAGE:
            if key and found["total_count"] != len(items):
                raise ValueError(f"github_incomplete: {path}")
            return items
    raise ValueError(f"github_page_limit: {path} has over {PAGES} pages")


def links(body: str) -> list[dict[str, object]]:
    found: dict[int, str] = {}
    for closes, listed in LINK.findall(body):
        issues = [int(number) for number in re.findall(r"\d+", listed)]
        # GitHub closes only the issue beside a closing keyword.
        found |= {issues[0]: "closes"} if closes else {i: found.get(i, "refs") for i in issues}
    return [{"issue": issue, "link": link} for issue, link in found.items()]


def capture(repo: str, number: int) -> bytes:
    root = f"repos/{repo}"
    pull = github(f"{root}/pulls/{number}")
    commits = [{"commit": item["sha"], "tree": item["commit"]["tree"]["sha"]}
               for item in pages(f"{root}/pulls/{number}/commits")]
    # GitHub lists at most 250 commits, and a push can land between two reads.
    if len(commits) != pull["commits"] or commits[-1]["commit"] != pull["head"]["sha"]:
        raise ValueError("github_incomplete: the commit list does not end at the head")
    head, merge = commits[-1], None
    if pull["merged"]:  # Before a merge, merge_commit_sha names GitHub's test merge.
        sha = pull["merge_commit_sha"]
        merge = {"commit": sha, "tree": github(f"{root}/git/commits/{sha}")["tree"]["sha"]}
    reviews = [{
        "commit": item["commit_id"], "state": item["state"], "submitted_at": item["submitted_at"],
        "author_kind": "author" if item["user"]["id"] == pull["user"]["id"]
        else {"Bot": "bot", "User": "human"}[item["user"]["type"]],
    } for item in pages(f"{root}/pulls/{number}/reviews") if item["state"] != "PENDING"]
    required: dict[str, int | None] = {}
    approvals: int | None = None
    for rule in pages(f"{root}/rules/branches/{quote(pull['base']['ref'], safe='')}"):
        if rule["type"] == "required_status_checks":
            required |= {item["context"]: item.get("integration_id")
                         for item in rule["parameters"]["required_status_checks"]}
        elif rule["type"] == "pull_request":
            approvals = max(approvals or 0, rule["parameters"]["required_approving_review_count"])
    checks = []
    # Check runs only: a context reported as a legacy commit status stays missing.
    for commit in dict.fromkeys(subject["commit"] for subject in (head, merge) if subject):
        for name, app in required.items():
            runs = pages(f"{root}/commits/{commit}/check-runs?check_name={quote(name, safe='')}"
                         "&filter=all", "check_runs")
            if any((run["name"], run["head_sha"]) != (name, commit) for run in runs):
                raise ValueError("github_response_unrecognized: a check run was not asked for")
            # Another application can post a run under a required name.
            runs = [run for run in runs if app in (None, run["app"]["id"])]
            done = [run for run in runs if run["status"] == "completed"]
            latest = max(done, default=dict[str, Any](),
                         key=lambda run: (run["completed_at"], run["conclusion"] != "success"))
            if runs:
                checks.append({"name": name, "commit": commit, "runs": len(runs),
                               "conclusion": latest.get("conclusion"),
                               "completed_at": latest.get("completed_at")})
    raw = json.dumps({
        "schema_version": 1, "pull_request": number, "issues": links(pull["body"] or ""),
        "commits": commits, "head": head, "merge": merge,
        "merged_at": pull["merged_at"], "reviews": reviews,
        "required_at_capture": {"checks": list(required), "approvals": approvals},
        "checks": checks,
    }, indent=2).encode("ascii") + b"\n"
    parse(raw)
    return raw


def staged(stage: str, answer: str, detail: str, evidence: list[str] | None = None,
           ) -> dict[str, Any]:
    return {"stage": stage, "answer": answer, "detail": detail, "evidence": evidence or []}


class Trace:
    """``git`` here allows no transport and no lazy fetch, so an absent object stays absent."""

    def __init__(self, record: Record, repository: Path, main: str) -> None:
        self.record, self.repository, self.main = record, repository, main
        if self.git("rev-parse", "--is-shallow-repository") != b"false\n":
            raise ValueError("repository_shallow: ancestry cannot be read from a shallow clone")
        if self.tree(main) is None:
            raise ValueError("main_unresolved: --main names no local commit")
        recorded = [*record.commits, *([record.merge] if record.merge else [])]
        self.disputed = {r.commit for r in recorded
                         if self.tree(r.commit) not in (None, f"{r.tree}\n".encode())}

    def git(self, *arguments: str) -> bytes:
        return git(self.repository, *arguments, max_stdout=MAX_BYTES)

    def known(self, *arguments: str) -> bytes | None:
        """Git's answer, or None when it has none because an object is absent locally."""
        try:
            return self.git(*arguments)
        except ValueError:
            return None

    def tree(self, revision: str) -> bytes | None:
        return self.known("rev-parse", "--verify", "--quiet", "--end-of-options",
                          f"{revision}^{{commit}}^{{tree}}")

    def on_line(self, commit: str, tip: str) -> bool:
        line = self.git("rev-list", "--first-parent", "--end-of-options", tip, "--")
        return commit.encode("ascii") in line.split()

    def installable(self, commit: str) -> tuple[bytes, list[str]] | None:
        """What a commit puts in the controller tree, from the producer's own source.

        scripts/ci/m8_host_artifacts.py: controller_plan (1615-1637) joins only package_blobs
        (1523-1539, every blob under src/constructicon) with the wheels controller_selection
        (1588-1601) takes from uv.lock's runtime closure. The host picks one wheel for each
        package, so equal hashes for them all suffice. That script's own layout is not compared.
        """
        try:
            package = self.git("rev-parse", "--verify", "--quiet", f"{commit}:{PACKAGE_SOURCE}")
            closure = controller_closure(self.git("cat-file", "blob", f"{commit}:{LOCK}"))
            return package, sorted(wheel["hash"] for item in closure for wheel in item["wheels"])
        except (ValueError, KeyError, TypeError, AttributeError):
            return None

    def cover(self, commit: str | None) -> tuple[str, str]:
        """How evidence that names ``commit`` relates to the final head."""
        head = self.record.head
        if commit is None:
            return "missing", "it names no commit"
        if self.disputed & {commit, head.commit}:
            return "mismatch", "the record gives it another tree than local Git"
        if commit == head.commit:
            return "exact", "it names the final head"
        trees = self.tree(commit), self.tree(head.commit)
        if None not in trees and trees[0] == trees[1]:
            return "matching_tree", "another commit with the head's exact tree"
        if any(c.commit == commit and c.tree != head.tree for c in self.record.commits):
            listed = self.known("diff-tree", "-r", "-z", "--name-only", "--no-renames",
                                commit, head.commit)
            changed = "an unknown number of" if listed is None else listed.count(b"\0")
            return "stale", f"an earlier commit of this change; {changed} paths changed since"
        if None in trees:
            return "missing", "it cannot be compared because an object is absent locally"
        return "mismatch", "not a commit of this change, and its tree differs from the head"

    def best(self, stage: str, reviews: list[Review], empty: str) -> dict[str, Any]:
        judged = [(r, *self.cover(r.commit)) for r in
                  sorted(reviews, key=lambda r: r.submitted_at, reverse=True)]
        if not judged:
            return staged(stage, "missing", empty)
        chosen, answer, detail = min(judged, key=lambda item: RANK[item[1]])
        return staged(stage, answer, f"{str(chosen.commit)[:12]}: {detail}", [
            f"{r.author_kind} {r.state} at {r.commit}: {found}" for r, found, _ in judged])

    def request(self) -> dict[str, Any]:
        found = ", ".join(f"{link.link} #{link.issue}" for link in self.record.issues)
        return staged("request", "exact" if found else "missing",
                      f"the pull request text links {found or 'no issue'}")

    def review(self) -> dict[str, Any]:
        others = [r for r in self.record.reviews if r.author_kind != "author"]
        stage = self.best("review", others, "no review was recorded")
        if own := len(self.record.reviews) - len(others):
            stage["detail"] += f"; ignored {own} review object(s) by the pull request author"
        return stage

    def checks(self) -> dict[str, Any]:
        head, merge = self.record.head, self.record.merge
        runs = {(c.name, c.commit): c for c in self.record.checks if c.conclusion}
        trees = self.tree(head.commit), merge and self.tree(merge.commit)
        covered = ("the merge commit has no completed run and " + (
            "its tree could not be compared" if None in trees
            else "is covered only by the head's identical tree" if trees[0] == trees[1]
            else "its tree differs from the head")) if merge else "not merged"
        answers, evidence = [], []
        for name in self.record.required_at_capture.checks:
            run, own = runs.get((name, head.commit)), merge and runs.get((name, merge.commit))
            answer = "exact" if run else "missing"
            if any(done and done.conclusion != "success" for done in (run, own)):
                answer = "mismatch"  # Failing on the merge commit is failing too.
            answers.append(answer)
            evidence.append(f"{name}: {answer}: " + (
                f"{run.conclusion} on the head (runs: {run.runs})" if run
                else "no completed run on the head") + "; " + (
                f"the merge commit was checked itself: {own.conclusion}" if own else covered))
        return staged(
            "checks", max(answers, key=RANK.__getitem__, default="missing"),
            f"{answers.count('exact')} of {len(answers)} required contexts hold; the list is the "
            "active ruleset at capture, not at the merge", evidence)

    def approval(self) -> dict[str, Any]:
        human = [r for r in self.record.reviews if r.author_kind == "human"]
        approvals = [r for r in human if r.state == "APPROVED"]
        needed = self.record.required_at_capture.approvals
        stage = self.best("approval", approvals, "no approving human review; the ruleset at "
                          f"capture required {'an unstated number' if needed is None else needed}")
        if approvals and any(r.state == "CHANGES_REQUESTED" and r.submitted_at
                             > max(a.submitted_at for a in approvals) for r in human):
            stage |= {"answer": "mismatch", "detail": "changes were requested after the approval"}
        return stage

    def merge(self) -> dict[str, Any]:
        head, merge = self.record.head, self.record.merge
        if merge is None:
            return staged("merge", "missing", "the pull request was not merged when captured")
        short, tree, final = merge.commit[:12], self.tree(merge.commit), self.tree(head.commit)
        answer, detail = next(case[1:] for case in (
            (self.disputed, "mismatch", "the record gives another tree than local Git for "
             + ", ".join(sorted(commit[:12] for commit in self.disputed))),
            (tree is None, "missing", f"{short} is absent locally"),
            (tree is not None and not self.on_line(merge.commit, self.main), "mismatch",
             f"{short} is not on the first-parent line of local {self.main}"),
            (final is None, "missing", "the head is absent locally, so its tree is not compared"),
            (tree != final, "mismatch", f"the tree of {short} differs from the final head"),
            (True, "exact", f"{short} is on {self.main} with the head's exact tree"),
        ) if case[0])
        return staged("merge", answer, detail, [
            f"merge {merge.commit} tree {merge.tree} at {self.record.merged_at}",
            f"head {head.commit} tree {head.tree}"])

    def installation(self, installed: str | None, basis: str | None) -> dict[str, Any]:
        merge = self.record.merge.commit if self.record.merge else None
        if installed is None or basis is None:
            return staged("installation", "missing", "no installed revision was supplied")
        evidence = [f"installed {installed}", f"basis {basis}: {BASIS[basis]}"]
        if merge is None or self.tree(merge) is None or self.tree(installed) is None:
            return staged("installation", "missing", "the merge or installed commit is absent, so "
                          "nothing was compared", evidence)
        older = self.on_line(installed, merge)
        newer = not self.git("rev-list", "--max-count=1", merge, f"^{installed}", "--")
        place = "the installed commit is " + (
            "older" if older else "newer and its history includes this merge" if newer
            else "neither older on this line of main nor a descendant")
        ours, theirs = self.installable(merge), self.installable(installed)
        answer, detail = next(case[1:] for case in (
            (installed == merge, "exact", "it is the merge commit"),
            (ours is None or theirs is None, "missing", "installable content is unreadable"),
            (ours == theirs, "matching_tree", f"the same installable content; {place}"),
            (True, "stale" if older else "mismatch", f"different installable content; {place}"),
        ) if case[0])
        return staged("installation", answer, f"{installed[:12]}: {detail}", evidence)


def report(trace: Trace, installed: str | None, basis: str | None) -> dict[str, Any]:
    stages = [trace.request(), trace.review(), trace.checks(), trace.approval(), trace.merge(),
              trace.installation(installed, basis)]
    return {
        "schema_version": 1, "pull_request": trace.record.pull_request,
        "merged": VERDICT[stages[4]["answer"]] if trace.record.merge else "no",
        "installed": VERDICT[stages[5]["answer"]], "installed_basis": basis,
        "first_gap": next((s["stage"] for s in stages if RANK[s["answer"]] > 1), None),
        "stages": stages,
    }


def plain(text: str) -> str:
    """Record strings are untrusted: only printable ASCII reaches a terminal."""
    return "".join(char if " " <= char <= "~" else char.encode("unicode_escape").decode("ascii")
                   for char in text)


def render(result: dict[str, Any]) -> str:
    stages = {stage["stage"]: stage for stage in result["stages"]}
    gap, basis = stages.get(result["first_gap"]), result["installed_basis"]
    lines = [
        f"Pull request #{result['pull_request']}",
        f"Merged?     {result['merged']}: {stages['merge']['detail']}",
        f"Installed?  {result['installed']}: {stages['installation']['detail']}",
        *([f"            basis {basis}: {BASIS[basis]}"] if basis else []),
        "First gap:  " + (f"{gap['stage']} is {gap['answer']}: {gap['detail']}" if gap else "none"),
        "",
    ]
    for name, stage in stages.items():
        lines.append(f"{name:<13} {stage['answer']:<14} {stage['detail']}")
        lines += [f"{'':<13} - {item}" for item in stage["evidence"]]
    return "\n".join(map(plain, lines))


def run(options: argparse.Namespace) -> int:
    if options.action == "capture":
        if re.fullmatch(r"[\w.-]+/[\w.-]+", options.repo, re.ASCII) is None or options.pr < 1:
            raise ValueError("arguments_invalid: --repo is OWNER/NAME and --pr is positive")
        try:
            raw = capture(options.repo, options.pr)
        except (KeyError, IndexError, TypeError, AttributeError, json.JSONDecodeError):
            raise ValueError("github_response_unrecognized: a needed fact is absent") from None
        with options.out.open("xb") as stream:
            stream.write(raw)
        print(f"captured pull request #{options.pr}: {len(raw)} bytes")
        return 0
    if (options.installed is None) != (options.basis is None) or (
            options.installed and re.fullmatch("[0-9a-f]{40}", options.installed) is None):
        raise ValueError("arguments_invalid: --installed is a full commit and needs --basis")
    with options.record.open("rb") as stream:
        record = parse(stream.read(MAX_BYTES + 1))
    result = report(Trace(record, options.repository, options.main),
                    options.installed, options.basis)
    print(json.dumps(result, indent=2) if options.format == "json" else render(result))
    return 0 if result["first_gap"] is None else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    action = actions.add_parser("capture", help="save one pull request's facts; uses gh")
    action.add_argument("--repo", required=True, metavar="OWNER/NAME")
    action.add_argument("--pr", required=True, type=int)
    action.add_argument("--out", required=True, type=Path)
    action = actions.add_parser("trace", help="read a record and local Git; no network")
    action.add_argument("--record", required=True, type=Path)
    action.add_argument("--repository", required=True, type=Path)
    action.add_argument("--installed", metavar="COMMIT")
    action.add_argument("--basis", choices=sorted(BASIS))
    action.add_argument("--main", default="origin/main", metavar="REF")
    action.add_argument("--format", choices=("text", "json"), default="text")
    try:
        return run(parser.parse_args(argv))
    except SystemExit as stop:
        return 1 if stop.code else 0  # argparse exits 2, which here means a traced gap.
    except FileExistsError:
        reason = "record_exists: --out is never overwritten"
    except OSError as error:
        reason = f"file_or_program_unavailable: {type(error).__name__}"
    except ValueError as error:
        reason = str(error)
    print("refused: " + plain(reason), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
