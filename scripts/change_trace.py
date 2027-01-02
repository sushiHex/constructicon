"""Trace one change from its request to the installed revision.

``capture`` reads one pull request through ``gh`` GETs, before or after its merge. It says whether
the final revision was reviewed and which inline findings are open, and with ``--out`` it saves
the public facts. It is the only networked step and stores no login, address, body, path or URL.
Reviewers become ordinals, and required check names are kept as configured. ``trace`` reads that
record and local Git objects only. Neither approves, merges, installs or verifies a host.

Exit status: 0 every stage is exact or matching_tree, 2 a traced gap, 1 a refusal.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from threading import Timer
from typing import Annotated, Any, Literal
from urllib.parse import quote

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator
from scripts.ci.m8_host_artifacts import LOCK, PACKAGE_SOURCE, controller_closure

from constructicon.core.identity import parse_json_value
from constructicon.substrate.git.review_process import git

GH = ("gh",)
PER_PAGE, PAGES, MAX_BYTES = 100, 10, 16 << 20
LINK = re.compile(r"\b(?:(close[sd]?|fix(?:e[sd])?|resolve[sd]?)|refs?)\b:?\s+"
                  r"(\0\d+(?:,\s*\0\d+)*)", re.IGNORECASE)
# The Codex connector's account. GitHub puts this id on a comment, so no other account can post
# as it. The app id proves less: the app also posts for people. Anyone with write access can still
# edit the comment, and the REST answer does not say who did.
CONNECTOR = 199175422
SUMMARY = "<!-- codex-pull-request-review-summary -->"
RECEIPT = "<!-- codex-review-receipt:v1 -->"
STATE = re.compile(rf"{SUMMARY}\n<!-- codex-review-state:v1 (.*) -->$", re.MULTILINE)
# Best to worst. A known contradiction outranks an absence, so none is hidden by one.
VERDICT = {"exact": "yes", "matching_tree": "the same content under another commit",
           "stale": "an older revision", "missing": "not shown", "mismatch": "not this revision"}
RANK = {answer: rank for rank, answer in enumerate(VERDICT)}
BASIS = {"statement": "an operator said so; this script did not verify it",
         "measured": "a digest was checked elsewhere; this script did not verify it"}

Oid = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
Context = Annotated[str, Field(min_length=1, max_length=200)]
Count = Annotated[int, Field(ge=1)]


class Facts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Revision(Facts):
    commit: Oid
    tree: Oid


class Review(Facts):
    commit: Oid | None
    # NO_FINDINGS is the connector's clean review. It leaves a comment and no review object.
    state: Literal["APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED", "NO_FINDINGS"]
    # GitHub also wraps the pull request author's own thread replies in review objects.
    author_kind: Literal["bot", "human", "author"]
    reviewer: Count
    submitted_at: AwareDatetime


class Finding(Facts):
    """An inline comment that opened a thread. The pull request author's own are left out."""

    commit: Oid
    author_kind: Literal["bot", "human"]
    reviewer: Count
    submitted_at: AwareDatetime
    lines_changed: bool
    answered_at: AwareDatetime | None

    @property
    def answer(self) -> str:
        """Nobody reads the answer here, and changed lines do not prove a repair."""
        return "exact" if self.answered_at else "stale" if self.lines_changed else "missing"


class Reported(Facts):
    commit_sha: Oid | None
    has_any_findings: bool | None
    has_unresolved_findings: bool | None
    status: str | None


class Summary(Facts):
    """The state in the connector's one summary comment. Only its code review is evidence."""

    code_review: Reported
    security_review: Reported


class Check(Facts):
    name: Context
    commit: Oid
    # Null while the latest of the runs is unfinished.
    conclusion: Annotated[str, Field(pattern=r"^[a-z_]{1,40}$")] | None
    completed_at: AwareDatetime | None
    runs: Count


class Record(Facts):
    schema_version: Literal[1]
    pull_request: Count
    issues: dict[Annotated[str, Field(pattern=r"^[1-9][0-9]*$")], Literal["closes", "refs"]]
    commits: Annotated[list[Revision], Field(min_length=1)]
    head: Revision
    merge: Revision | None
    merged_at: AwareDatetime | None
    reviews: list[Review]
    # Connector comments that gave no review. Beside a usable summary, receipts are left out.
    # Null in a record made before the comments were read.
    connector_comments_unused: Annotated[int, Field(ge=0)] | None = None
    # Null in a record made before they were read.
    findings: list[Finding] | None = None
    # The active ruleset is current state, not necessarily what applied at the merge.
    required_checks_at_capture: list[Context]
    required_approvals_at_capture: Annotated[int, Field(ge=0)]
    checks: list[Check]

    @model_validator(mode="after")
    def consistent(self) -> Record:
        subjects = [(c.name, c.commit) for c in self.checks]
        allowed = {(name, revision.commit) for name in self.required_checks_at_capture
                   for revision in (self.head, self.merge) if revision}
        for holds, fault in (
            (self.commits[-1] == self.head, "head is not the last commit"),
            ((self.merge is None) == (self.merged_at is None), "merge and merged_at disagree"),
            (len(allowed.intersection(subjects)) == len(subjects),
             "a check repeats or is not required on the head or merge"),
            (all((c.conclusion is None) == (c.completed_at is None) for c in self.checks),
             "conclusion and completed_at disagree"),
            (("human", "NO_FINDINGS") not in {(r.author_kind, r.state) for r in self.reviews},
             "a human review has the connector's state"),
            (self.connector_comments_unused is not None
             or all(r.state != "NO_FINDINGS" for r in self.reviews),
             "a clean connector review is recorded but the connector comments were not read"),
        ):
            if not holds:
                raise ValueError(fault)
        return self

    def late(self, moment: AwareDatetime | None) -> bool:
        return bool(moment and self.merged_at and moment > self.merged_at)

    def counted(self) -> list[Review]:
        return [r for r in self.reviews if r.author_kind != "author" and r.state != "DISMISSED"]


def parse(raw: bytes) -> Record:
    """The one reader: capture saves only what trace accepts."""
    try:
        text = raw.decode("utf-8") if len(raw) <= MAX_BYTES else ""
        parse_json_value(text)  # Refuses a repeated key, which pydantic would collapse.
        return Record.model_validate_json(text)
    except ValidationError as error:
        first = error.errors(include_input=False, include_url=False)[0]
        where = ".".join(map(str, first["loc"])) or "record"
        raise ValueError(f"record_invalid: {where}: {first['msg']}") from None
    except (ValueError, RecursionError):
        raise ValueError("record_invalid: not one complete JSON value of bounded size") from None


def github(path: str, *options: str) -> Any:
    with subprocess.Popen([*GH, "api", "--method", "GET", *options, path],
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as child:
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
    items: dict[object, Any] = {}
    for page in range(1, PAGES + 1):
        found = github(f"{path}{'&' if '?' in path else '?'}per_page={PER_PAGE}&page={page}")
        batch = found[key] if key else found
        if type(batch) is not list:
            raise ValueError(f"github_response_unrecognized: {path} is not a list")
        for item in batch:
            name = item.get("id") or item.get("sha") or json.dumps(item, sort_keys=True)
            if name in items:  # A list that shifts between two reads also hides an item.
                raise ValueError(f"github_incomplete: {path} repeats an item")
            items[name] = item
        if len(batch) < PER_PAGE:
            if key and found["total_count"] != len(items):
                raise ValueError(f"github_incomplete: {path}")
            return list(items.values())
    raise ValueError(f"github_page_limit: {path} fills {PAGES} pages, so more may follow")


def links(html: str, issues_url: str) -> dict[str, str]:
    """GitHub renders a link only for a real reference, never inside code or a comment."""
    marked = re.sub(rf'<a class="issue-link[^>]* href="{re.escape(issues_url)}/(\d+)"[^>]*>'
                    "[^<]*</a>", "\0\\1", html)
    found: dict[str, str] = {}
    for closes, listed in LINK.findall(re.sub("<[^>]*>", "", marked)):
        issues = re.findall(r"\d+", listed)
        # GitHub closes only the issue beside a closing keyword.
        found |= {issues[0]: "closes"} if closes else {i: found.get(i, "refs") for i in issues}
    return found


def finished(body: str) -> tuple[str | None, bool]:
    """The commit whose review a connector comment reports as finished, and whether it was clean."""
    stated = STATE.match(body)
    try:
        state = Summary.model_validate(parse_json_value(stated[1] if stated else ""))
    except (ValueError, RecursionError):
        return None, False
    code = state.code_review
    # Any security state, even an unfinished one, is something this script does not judge.
    if code.status != "completed" or code.commit_sha is None or (
            set(dict(state.security_review).values()) != {None}):
        return None, False
    return code.commit_sha, (code.has_any_findings, code.has_unresolved_findings) == (False, False)


def capture(repo: str, number: int) -> bytes:
    root = f"repos/{repo}"
    pull = github(f"{root}/pulls/{number}", "-H", "Accept: application/vnd.github.html+json")
    commits = [{"commit": item["sha"], "tree": item["commit"]["tree"]["sha"]}
               for item in pages(f"{root}/pulls/{number}/commits")]
    # GitHub lists at most 250 commits, and a push can land between two reads.
    if len(commits) != pull["commits"] or commits[-1]["commit"] != pull["head"]["sha"]:
        raise ValueError("github_incomplete: the commit list does not end at the head")
    head, merge = commits[-1], None
    if pull["merged"]:  # Before a merge, merge_commit_sha names GitHub's test merge.
        sha = pull["merge_commit_sha"]
        merge = {"commit": sha, "tree": github(f"{root}/git/commits/{sha}")["tree"]["sha"]}
    inline = pages(f"{root}/pulls/{number}/comments")
    openers = [item for item in inline if not item.get("in_reply_to_id")]
    # GitHub wraps a reply in a review of the newest commit, which the replier may not have read.
    replies = {item["pull_request_review_id"] for item in inline} - {
        item["pull_request_review_id"] for item in openers}
    posted = [(item["user"], item["commit_id"], item["state"], item["submitted_at"])
              for item in pages(f"{root}/pulls/{number}/reviews") if item["state"] != "PENDING"
              and (item["state"] != "COMMENTED" or item["body"] or item["id"] not in replies)]
    said = [(item.get("body") or "", item) for item in pages(f"{root}/issues/{number}/comments")
            if (item["user"] or {}).get("id") == CONNECTOR]  # GitHub allows a null user here.
    summaries = [(body, item) for body, item in said if body.startswith(SUMMARY)]
    usable = False
    if len(summaries) == 1:  # The connector keeps one summary, so two cannot both be its state.
        body, item = summaries[0]
        commit, clean = finished(body)
        if clean:  # The connector makes its last edit when the review ends.
            posted.append((item["user"], commit, "NO_FINDINGS", item["updated_at"]))
        # A review with findings normally has a review object of its own, which is already here.
        # When none is present, the comment is counted.
        usable = commit is not None and (CONNECTOR, commit) in {
            (user["id"], named) for user, named, *_ in posted}
    # A receipt only says that one review ended without findings, which a usable summary replaces.
    unused = sum(not (usable and body.startswith((SUMMARY, RECEIPT))) for body, _ in said)
    seen: dict[int, int] = {}

    def kind(user: dict[str, Any]) -> str:
        return "author" if user["id"] == pull["user"]["id"] else {
            "Bot": "bot", "User": "human"}[user["type"]]

    reviews = [{
        "commit": commit, "state": state, "submitted_at": submitted_at,
        "reviewer": seen.setdefault(user["id"], len(seen) + 1), "author_kind": kind(user),
    } for user, commit, state, submitted_at in posted]
    findings = [{
        "commit": item["original_commit_id"], "submitted_at": item["created_at"],
        "reviewer": seen.setdefault(item["user"]["id"], len(seen) + 1),
        "author_kind": kind(item["user"]),
        # GitHub drops the line once it is outdated. A comment on a whole file never had one.
        "lines_changed": item["subject_type"] == "line" and item["line"] is None,
        # Only the author or another person answers: a bot may reply to every thread.
        "answered_at": min((reply["created_at"] for reply in inline
                            if reply.get("in_reply_to_id") == item["id"]
                            and reply["user"]["id"] != item["user"]["id"]
                            and kind(reply["user"]) != "bot"), default=None),
    } for item in openers if kind(item["user"]) != "author"]
    required: dict[str, int | None] = {}
    approvals = 0
    for rule in pages(f"{root}/rules/branches/{quote(pull['base']['ref'], safe='')}"):
        if rule["type"] == "required_status_checks":
            for item in rule["parameters"]["required_status_checks"]:
                app = item.get("integration_id")
                if required.setdefault(item["context"], app) != app:
                    raise ValueError("required_check_ambiguous: one context, two applications")
        elif rule["type"] == "pull_request":
            approvals = max(approvals, rule["parameters"]["required_approving_review_count"])
    checks = []
    # Check runs only: a context reported as a legacy commit status stays missing.
    for commit in dict.fromkeys(subject["commit"] for subject in (head, merge) if subject):
        for name, app in required.items():
            runs = pages(f"{root}/commits/{commit}/check-runs?check_name={quote(name, safe='')}"
                         "&filter=all", "check_runs")
            if any((run["name"], run["head_sha"]) != (name, commit) for run in runs):
                raise ValueError("github_response_unrecognized: a check run was not asked for")
            # Another application can post a run under a required name.
            if runs := [run for run in runs if app in (None, run["app"]["id"])]:
                # An unfinished rerun is the latest too, so no older success stands.
                latest = max(runs, key=lambda run: run["id"])
                checks.append({"name": name, "commit": commit, "runs": len(runs),
                               **{key: latest[key] for key in ("conclusion", "completed_at")}})
    return json.dumps({
        "schema_version": 1, "pull_request": number,
        "issues": links(pull["body_html"] or "", pull["base"]["repo"]["html_url"] + "/issues"),
        "commits": commits, "head": head, "merge": merge, "merged_at": pull["merged_at"],
        "reviews": reviews, "connector_comments_unused": unused, "findings": findings,
        "required_checks_at_capture": list(required),
        "required_approvals_at_capture": approvals, "checks": checks,
    }, indent=2).encode("ascii") + b"\n"


def reviewed(record: Record) -> str:
    """Whether a review from before the merge read the final content, or the nearest miss."""
    after = {c.commit: 0 if c.tree == record.head.tree else count
             for count, c in enumerate(reversed(record.commits))}
    # A commit that a force push removed has every present commit after it.
    judged = [(after.get(str(r.commit), len(after)), record.late(r.submitted_at), r.commit)
              for r in sorted(record.counted(), key=lambda r: r.submitted_at, reverse=True)]
    if not judged:
        return "no review was recorded"
    unread, late, commit = min(judged, key=lambda item: (item[0] > 0, item[1], item[0]))
    answer = "only after the merge" if late else VERDICT["stale" if unread else "exact"]
    return f"{answer}: {str(commit)[:12]}" + (
        f"; the last {unread} of {len(after)} commits had no review" if unread
        else " has the final content")


def findings(record: Record) -> str:
    """How many inline findings a merge takes along, whether or not they are right."""
    known = record.findings
    if not known:
        return "no inline finding" if known == [] else "captured before inline findings were read"
    answers = Counter(f.answer for f in known)
    return f"{answers['missing']} of {len(known)} open (not answered, lines unchanged)" + "".join(
        f"; {count} {what}" for count, what in (
            (answers["stale"], "not answered, but the lines changed since"),
            (answers["exact"], "answered"),
            (sum(record.late(f.submitted_at) for f in known), "came after the merge"),
            (sum(record.late(f.answered_at) for f in known), "answered after the merge"),
        ) if count)


def staged(stage: str, answer: str, detail: str, *evidence: str) -> dict[str, Any]:
    return {"stage": stage, "answer": answer, "detail": detail, "evidence": list(evidence)}


class Trace:
    """``git`` here allows no transport and no lazy fetch, so an absent object stays absent."""

    def __init__(self, record: Record, repository: Path, main: str) -> None:
        self.record, self.repository, self.main = record, repository, main
        if self.git("rev-parse", "--is-shallow-repository") != b"false\n":
            raise ValueError("repository_shallow: ancestry cannot be read from a shallow clone")
        if self.tree(main) is None:
            raise ValueError("main_unresolved: --main names no local commit")
        self.disputed = {r.commit for r in (*record.commits, record.merge) if r
                         and self.tree(r.commit) not in (None, f"{r.tree}\n".encode())}
        self.final = self.tree(record.head.commit)
        self.merged = self.tree(record.merge.commit) if record.merge else None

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

    def changed(self, before: str, after: str) -> list[bytes] | None:
        listed = self.known("diff-tree", "-r", "-z", "--name-only", "--no-renames", before, after)
        return None if listed is None else listed.split(b"\0")[:-1]

    def installable(self, commit: str) -> tuple[bytes, list[tuple[str, str, str]]] | None:
        """The controller's inputs at a commit, as scripts/ci/m8_host_artifacts.py reads them.

        controller_plan (1615-1637) joins only package_blobs (1523-1539, every blob under
        src/constructicon) with the wheels controller_selection (1588-1601) takes from uv.lock's
        runtime closure. The host that picks one wheel for each package is unknown here, so a
        changed pin for any platform counts as different. That script's layout is not compared.
        """
        try:
            package = self.git("rev-parse", "--verify", "--quiet", f"{commit}:{PACKAGE_SOURCE}")
            closure = controller_closure(self.git("cat-file", "blob", f"{commit}:{LOCK}"))
            return package, sorted((item["name"], wheel["url"].rsplit("/", 1)[-1], wheel["hash"])
                                   for item in closure for wheel in item["wheels"])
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
        tree = self.tree(commit)
        if tree is not None and tree == self.final:
            return "matching_tree", "another commit with the head's exact tree"
        if any(c.commit == commit and c.tree != head.tree for c in self.record.commits):
            paths = self.changed(commit, head.commit)
            count = "an unknown number of" if paths is None else len(paths)
            return "stale", f"an earlier commit of this change; {count} paths changed since"
        if None in (tree, self.final):
            return "missing", "it cannot be compared because an object is absent locally"
        return "mismatch", "not a commit of this change, and its tree differs from the head"

    def late(self, item: Review | Finding) -> str:
        return ", submitted after the merge" if self.record.late(item.submitted_at) else ""

    def best(self, stage: str, reviews: list[Review], empty: str) -> dict[str, Any]:
        judged = [(r, self.late(r), *self.cover(r.commit)) for r in
                  sorted(reviews, key=lambda r: r.submitted_at, reverse=True)]
        if not judged:
            return staged(stage, "missing", empty)
        chosen, late, answer, detail = min(judged, key=lambda item: (RANK[item[2]], item[1]))
        return staged(stage, answer, f"{str(chosen.commit)[:12]}: {detail}{late}", *(
            f"{r.author_kind} {r.state} at {r.commit}{when}: {found}"
            for r, when, found, _ in judged))

    def request(self) -> dict[str, Any]:
        found = ", ".join(f"{link} #{issue}" for issue, link in self.record.issues.items())
        return staged("request", "exact" if found else "missing",
                      f"the pull request text links {found or 'no issue'}")

    def review(self) -> dict[str, Any]:
        counted = self.record.counted()
        stage = self.best("review", counted, "no review was recorded")
        if ignored := [r for r in self.record.reviews if r not in counted]:
            stage["detail"] += f"; ignored {len(ignored)}, dismissed or by the pull request author"
            stage["evidence"] += [f"{r.author_kind} {r.state} at {r.commit}: ignored"
                                  for r in ignored]
        unused = self.record.connector_comments_unused
        if unused is None:
            stage["detail"] += "; captured before clean connector reviews were read"
        elif unused:
            stage["detail"] += f"; connector comments without a usable result: {unused}"
        if self.record.findings is None:
            stage["detail"] += f"; {findings(self.record)}"
        return stage

    def findings(self) -> list[dict[str, Any]]:
        """The worst finding decides. There is no stage when the record does not hold them."""
        known = self.record.findings
        return [] if known is None else [staged(
            "findings", max((f.answer for f in known), key=RANK.__getitem__, default="exact"),
            findings(self.record), *(
                f"{f.author_kind} finding at {f.commit}{self.late(f)}: {f.answer}"
                + (", answered after the merge" if self.record.late(f.answered_at) else "")
                for f in known))]

    def checks(self) -> dict[str, Any]:
        """Judge each required context for the revision that merged."""
        runs = {(c.name, c.commit): c for c in self.record.checks}
        same = None if None in (self.final, self.merged) else self.final == self.merged
        # What a success on the head alone says about the merge commit.
        carried, why = ("exact", "the pull request was not merged") if not self.record.merge else {
            None: ("missing", "the head and merge trees cannot be compared"),
            True: ("matching_tree", "the merge commit has the head's identical tree"),
            False: ("stale", "the tree of the merge commit differs from the head")}[same]
        answers, evidence = [], []
        for name in self.record.required_checks_at_capture:
            found = [(where, runs.get((name, revision.commit))) for where, revision in (
                ("head", self.record.head), ("merge commit", self.record.merge)) if revision]
            done = {where: run.conclusion for where, run in found if run and run.conclusion}
            answer = ("mismatch" if set(done.values()) - {"success"} else "missing" if not done
                      else "exact" if "merge commit" in done else carried)
            answers.append(answer)
            evidence.append(f"{name}: {answer}: " + "; ".join(
                f"{where} {run.conclusion or 'unfinished'} (latest of {run.runs})" if run
                else f"{where} no run" for where, run in found))
        good = sum(RANK[answer] < 2 for answer in answers)
        return staged("checks", max(answers, key=RANK.__getitem__, default="missing"),
                      f"{good} of {len(answers)} required contexts hold; {why}; the list is the "
                      "active ruleset at capture, not at the merge", *evidence)

    def approval(self) -> dict[str, Any]:
        """Each human reviewer's latest decision, never the merge itself."""
        latest = {r.reviewer: r for r in sorted(self.record.reviews, key=lambda r: r.submitted_at)
                  if r.author_kind == "human" and r.state != "COMMENTED"}
        standing = [r for r in latest.values() if r.state != "DISMISSED"]
        stage = self.best("approval", standing, "no approving human review; the ruleset at "
                          f"capture required {self.record.required_approvals_at_capture}")
        if objections := [self.late(r) for r in standing if r.state == "CHANGES_REQUESTED"]:
            stage |= {"answer": "mismatch",
                      "detail": f"a reviewer's latest decision requests changes{min(objections)}"}
        return stage

    def merge(self) -> dict[str, Any]:
        head, merge = self.record.head, self.record.merge
        if merge is None:
            return staged("merge", "missing", "the pull request was not merged when captured")
        short, main = merge.commit[:12], self.main.removeprefix("refs/remotes/")
        answer, detail = next(case[1:] for case in (
            (self.disputed, "mismatch", "the record gives another tree than local Git for "
             + ", ".join(sorted(commit[:12] for commit in self.disputed))),
            (self.merged is None, "missing", f"{short} is absent locally"),
            (not self.on_line(merge.commit, self.main), "mismatch",
             f"{short} is not on the first-parent line of local {main}"),
            (self.final is None, "missing", "the head is absent locally, so its tree is unknown"),
            (self.merged != self.final, "mismatch", f"the tree of {short} differs from the head"),
            (True, "exact", f"{short} is on {main} with the head's exact tree"),
        ) if case[0])
        return staged("merge", answer, detail,
                      f"merge {merge.commit} tree {merge.tree} at {self.record.merged_at}",
                      f"head {head.commit} tree {head.tree}")

    def installation(self, installed: str | None, basis: str | None) -> dict[str, Any]:
        merge = self.record.merge.commit if self.record.merge else None
        if installed is None or basis is None:
            return staged("installation", "missing", "no installed revision was supplied")
        evidence = f"installed {installed}", f"basis {basis}: {BASIS[basis]}"
        if merge is None or self.merged is None or self.tree(installed) is None:
            return staged("installation", "missing", "a commit to compare is absent", *evidence)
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
        # After a rebase merge the first parent is part of the change, so it hides the rest.
        rebased = self.tree(f"{merge}^1") in {f"{c.tree}\n".encode() for c in
                                              self.record.commits[:-1]}
        paths = None if rebased else self.changed(f"{merge}^1", merge)
        outside = sum(path != LOCK.encode() and not path.startswith(f"{PACKAGE_SOURCE}/".encode())
                      for path in paths or ())
        if paths is None:
            detail += "; which paths this change touched is unknown"
        elif outside == len(paths):
            detail += "; this change contains nothing the controller installs"
        if paths and outside:
            detail += (f"; {outside} of {len(paths)} changed paths are outside the controller, and "
                       "the installed revision does not show whether they were delivered")
        return staged("installation", answer, f"{installed[:12]}: {detail}", *evidence)


def report(trace: Trace, installed: str | None, basis: str | None) -> dict[str, Any]:
    stages = [trace.request(), trace.review(), *trace.findings(), trace.checks(),
              trace.approval(), trace.merge(), trace.installation(installed, basis)]
    verdict = {stage["stage"]: VERDICT[stage["answer"]] for stage in stages}
    return {
        "schema_version": 1, "pull_request": trace.record.pull_request,
        "reviewed": reviewed(trace.record), "findings": findings(trace.record),
        "merged": verdict["merge"] if trace.record.merge else "no",
        "controller": verdict["installation"], "installed_basis": basis,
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
        f"Reviewed?   {result['reviewed']}",
        f"Findings?   {result['findings']}",
        f"Merged?     {result['merged']}: {stages['merge']['detail']}",
        f"Controller? {result['controller']}: {stages['installation']['detail']}",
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
        record = parse(raw)
        if options.out:
            with options.out.open("xb") as stream:
                stream.write(raw)
        print(f"Pull request #{record.pull_request} at {record.head.commit[:12]}, "
              f"{'merged' if record.merge else 'not merged'}\n"
              f"Reviewed?   {reviewed(record)}\nFindings?   {findings(record)}")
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
    action = actions.add_parser("capture", help="read one pull request's facts; uses gh")
    action.add_argument("--repo", required=True, metavar="OWNER/NAME")
    action.add_argument("--pr", required=True, type=int)
    action.add_argument("--out", type=Path, metavar="NEW-FILE", help="save them for trace")
    action = actions.add_parser("trace", help="read a record and local Git; no network")
    action.add_argument("--record", required=True, type=Path)
    action.add_argument("--repository", required=True, type=Path)
    action.add_argument("--installed", metavar="COMMIT")
    action.add_argument("--basis", choices=sorted(BASIS))
    # In full, because Git would let a tag named origin/main win.
    action.add_argument("--main", default="refs/remotes/origin/main", metavar="REF")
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
