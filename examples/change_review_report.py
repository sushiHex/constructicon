"""Open a pinned change, submit its selection, or refresh one local snapshot."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import sys
import warnings
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from constructicon.core.address import RunId
from constructicon.core.identity import Digest, canonical_json, parse_json_value
from constructicon.core.run import RunStatus
from examples import change_review_assessment as assessment
from examples import change_review_batch as batch
from examples import change_review_crew as crew
from examples.change_review_added import ADDED_SCOPE
from examples.change_review_inventory import MAX_INVENTORY_PATHS, inspect_patch, inventory

Data = dict[str, Any]
Commit = Annotated[str, Field(pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")]
Action = Literal[
    "split_change", "restore_inventory", "review_failure", "resume_original", "answer_request",
    "inspect_pinned_files", "edit_selection", "choose_selection", "check_open_claims",
    "record_decision", "follow_decision", "no_python_changes", "refresh_observation",
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Adviser(_Model):
    role: Literal["review", "first", "second"]
    request_id: Digest | None
    answered: bool
    status: Literal[
        "pending", "awaiting_advice", "parked", "reply_recorded", "failed",
        "not_completed", "succeeded", "unknown",
    ]


class Track(_Model):
    file_id: Annotated[str, Field(pattern=r"^file_[0-9a-f]{64}$")]
    change: Literal["two_sided", "added", "deleted", "unknown"]
    evidence: Literal["whole", "after_only", "partial_patch", "unknown"]
    coverage: Literal["selected", "unselected", "excluded", "uncertain"]
    limited: bool
    inspected: bool
    advisers: Annotated[list[Adviser], Field(max_length=2)]


class Report(_Model):
    schema_version: Literal[1]
    generated_at: datetime
    before_commit: Commit | None
    after_commit: Commit | None
    scope: Literal["known", "missing", "mismatch", "unavailable", "too_many_paths"]
    changed: Annotated[int, Field(ge=0, le=MAX_INVENTORY_PATHS)] | None
    selected: Annotated[int, Field(ge=0, le=batch.MAX_FILES)]
    outside: Annotated[int, Field(ge=0, le=MAX_INVENTORY_PATHS)] | None
    run_id: Annotated[str, Field(pattern=r"^run-[0-9a-f]{32}$")] | None
    status: RunStatus | Literal["no_run"]
    through_event_seq: int | None
    partial: bool
    usage: Literal["legacy_unmeasured", "unmeasured", "supported_observations", "unknown"]
    tracks: Annotated[list[Track], Field(max_length=MAX_INVENTORY_PATHS)]
    assessment: assessment.AssessmentView
    next_action: Action
    tests_executed: Literal[False] = False
    private_details_withheld: Literal[True] = True


def _load(path: Path, limit: int = batch.MAX_RESPONSE_BYTES) -> Any:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("document_too_large")
    return parse_json_value(data.decode("utf-8-sig"))


def _new(path: Path, value: Any) -> None:
    data = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
    if len(data) > batch.MAX_RESPONSE_BYTES:
        raise ValueError("document_too_large")
    with path.open("xb") as stream:
        stream.write(data)


def _sha(value: Data) -> str:
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def _candidate(row: Data) -> tuple[str, str]:
    reasons = {row[side]["reason"] for side in ("before", "after")}
    if (row["change"] == "deleted" or ":" in row["path"] or "\\" in row["path"]
            or reasons & {"invalid_utf8", "unsupported_mode"}):
        return "excluded", "unknown"
    if "source_bytes_exceeded" in reasons:
        if row["change"] == "two_sided":
            return "uncertain", "partial_patch"
        return "excluded", "unknown"
    return "unselected", "after_only" if row["change"] == "added" else "whole"


def _open(args: argparse.Namespace) -> tuple[Data | None, str]:
    repository = args.repository.resolve()
    scope = "known"
    try:
        listing = inventory(repository, args.before_commit, args.after_commit)
    except ValueError as exc:
        if not str(exc).startswith("inventory_path_count_exceeded:"):
            raise
        scope = "too_many_paths"
        listing = dict(before_commit=args.before_commit, after_commit=args.after_commit,
                       files=[], refused=scope)
    snapshot = {"repository": str(repository), "inventory": listing}
    selection = []
    if len(listing["files"]) <= batch.MAX_FILES:
        selection = [r["path"] for r in listing["files"] if _candidate(r)[0] == "unselected"]
    args.state.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (args.state / "selection.json").exists():
        raise ValueError("selection_exists")
    _new(args.state / "inventory.json", {"snapshot": snapshot, "sha256": _sha(snapshot)})
    _new(args.state / "selection.json", selection)
    return snapshot, scope


def _snapshot(state: Path) -> tuple[Data | None, str]:
    try:
        envelope = _load(state / "inventory.json")
        snapshot = envelope["snapshot"]
        if envelope["sha256"] != _sha(snapshot):
            return None, "mismatch"
        listing = snapshot["inventory"]
        paths = [r["path"] for r in listing["files"]]
        if (not snapshot["repository"] or len(paths) > MAX_INVENTORY_PATHS
                or paths != sorted(set(paths)) or any(not p.endswith(".py") for p in paths)):
            return None, "mismatch"
        if listing.get("refused") == "too_many_paths":
            return snapshot, "too_many_paths"
        if listing["schema_version"] != 1:
            return None, "unavailable"
        for row in listing["files"]:
            _candidate(row)
        return snapshot, "known"
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError, TypeError, KeyError, RecursionError, AttributeError):
        return None, "unavailable"


def _matches(snapshot: Data, row: Data) -> bool:
    listing = snapshot["inventory"]
    path = row["path"]
    return (
        row["file_id"] == batch.file_identity(snapshot["repository"], path)
        and any(item["path"] == path for item in listing["files"])
        and all(
            row[side + "_ref"]["repository"] == snapshot["repository"]
            and row[side + "_ref"]["commit"] == listing[side + "_commit"]
            and row[side + "_ref"]["paths"] == [path]
            for side in ("before", "after")
        )
    )


def next_step(status: str, *, live: bool = False, partial: bool = False,
              answered: bool = False, waiting: bool = False) -> Action | None:
    """What a run needs next. A live worker needs nothing except an outstanding answer."""
    if status in {"failed", "cancelled"}:
        return "review_failure"
    if not live and (status in {"running", "pending"} or answered):
        return "resume_original"
    if partial:
        return "refresh_observation"
    return "answer_request" if waiting else None


def _action(scope: str, status: str, tracks: list[Track], partial: bool,
            view: assessment.AssessmentView) -> Action:
    advisers = [a for track in tracks for a in track.advisers]
    step = next_step(
        status, partial=partial,
        answered=any(a.status == "reply_recorded" for a in advisers),
        waiting=any(a.request_id and not a.answered for a in advisers),
    )
    if step is not None:
        return step
    if scope == "too_many_paths":
        return "split_change"
    if scope != "known":
        return "restore_inventory"
    if not tracks:
        return "no_python_changes"
    if status == "no_run" and any(t.coverage == "unselected" for t in tracks):
        return "choose_selection" if len(tracks) > batch.MAX_FILES else "edit_selection"
    if any(t.coverage != "selected" or t.limited for t in tracks):
        return "inspect_pinned_files"
    if view.decision is None:
        return "record_decision"
    return "check_open_claims" if view.decision.claim_counts.open else "follow_decision"


def project(snapshot: Data | None, scope: str, run: Data | None, decision: Data | None,
            ) -> tuple[Report, Data | None]:
    """Project exactly one observation. Never infer a run from an editable selection."""
    files = run["files"] if run else []
    selected = {row["path"]: row for row in files}
    pins = snapshot["inventory"] if snapshot else {}
    if scope != "known":
        snapshot = None
    if snapshot and (len(selected) != len(files) or not all(_matches(snapshot, r) for r in files)):
        snapshot, scope = None, "mismatch"
    listing = snapshot["inventory"] if snapshot else {}
    tracks = []
    requests = []
    for row in listing.get("files", files):
        path = row["path"]
        item = selected.get(path)
        advisers = []
        if item is None:
            coverage, evidence = _candidate(row)
            identity = batch.file_identity(snapshot["repository"], path)
        else:
            coverage = "selected"
            identity = item["file_id"]
            evidence = ("partial_patch" if item.get("evidence_partial") else
                        "after_only" if item.get("evidence_scope") == ADDED_SCOPE else "whole")
            for branch in run.get("branches", [item]):
                request = branch["request"]
                reply = branch["reply"]
                if request:
                    requests.append({
                        "message_id": request["message_id"],
                        "reply_digest": (reply["detail"]["digest"] if reply
                                         else branch.get("reply_digest")),
                    })
                advisers.append(Adviser(
                    role=branch.get("role", "review"), status=branch["status"],
                    request_id=request["message_id"] if request else None,
                    answered=branch.get("reply_recorded", reply is not None),
                ))
        facts = item["analysis"] if item else None
        limited = bool(item and (
            not facts or evidence == "partial_patch" or facts.get("symbols_partial")
            or facts.get("syntax_error") or facts.get("syntax_errors")
        ))
        tracks.append(Track(
            file_id=identity, change=row.get("change", "unknown"), evidence=evidence,
            coverage=coverage, advisers=advisers, limited=limited,
            inspected=item is not None and item["analysis_provenance"] == "completed_output",
        ))
    result = run["result"] if run else {}
    status = result.get("status", "no_run")
    run_id = run["run_id"] if run else None
    through = run["through_event_seq"] if run else None
    meter = result.get("metering", {})
    roles = [a for track in tracks for a in track.advisers]
    all_replied = (
        bool(roles) and len({r["message_id"] for r in requests}) == len(roles)
        and all(r["reply_digest"] for r in requests)
        and all(a.status == "succeeded" for a in roles)
    )
    partial = bool(run and (
        run["partial"] or run["mapping_status"] != "complete"
        or meter.get("through_event_seq") != through
        or (status == "succeeded" and not all_replied)
        or (status == "parked" and any(a.request_id is None for a in roles))
    ))
    complete = snapshot is not None and not partial and status in {"succeeded", "no_run"}
    binding = None
    if snapshot:
        binding = dict(
            repository=snapshot["repository"], before_commit=listing["before_commit"],
            after_commit=listing["after_commit"], inventory_sha256=_sha(snapshot),
            run_id=run_id, requests=sorted(requests, key=lambda r: r["message_id"]),
            complete=complete,
        )
    view = assessment.AssessmentView.model_validate(
        assessment.assess(binding or {}, decision, complete=complete)
    )
    def commit(side: str) -> str | None:
        return files[0][side + "_ref"]["commit"] if files else pins.get(side + "_commit")

    return Report(
        schema_version=1, generated_at=datetime.now(UTC), before_commit=commit("before"),
        after_commit=commit("after"), scope=scope, changed=len(tracks) if snapshot else None,
        selected=len(files), outside=len(tracks) - len(files) if snapshot else None,
        run_id=run_id, status=status, through_event_seq=through, partial=partial,
        usage=meter.get("coverage", "unknown"), tracks=tracks, assessment=view,
        next_action=_action(scope, status, tracks, partial, view),
    ), binding


async def _observe(args: argparse.Namespace, snapshot: Data | None) -> Data | None:
    if args.command == "submit":
        if not snapshot:
            raise ValueError("inventory_required")
        listing = snapshot["inventory"]
        args.repository = Path(snapshot["repository"])
        args.before_commit = listing["before_commit"]
        args.after_commit = listing["after_commit"]
        selection = _load(args.state / "selection.json")
        if not isinstance(selection, list) or not selection:
            raise ValueError("selection_invalid")
        if len(selection) > batch.MAX_FILES:
            raise ValueError("selection_path_count_exceeded")
        paths = {r["path"] for r in listing["files"]}
        if (any(not isinstance(p, str) or p not in paths for p in selection)
                or len(selection) != len(set(selection))):
            raise ValueError("selection_invalid")
        args.path = selection
        args.allow_added = True
        if not args.crew:
            return await batch.execute(args)
        if (len(args.path) != 1 or args.allow_local_patch or not any(
            r["path"] == args.path[0] and _candidate(r)[1] == "whole" for r in listing["files"]
        )):
            raise ValueError("crew_requires_one_whole_file")
        change = crew.prepare_crew(
            args.repository, args.before_commit, args.after_commit, args.path[0]
        )
    elif not getattr(args, "run_id", None):
        return None
    elif not (args.state / "review.db").is_file():
        raise ValueError("review_store_missing")
    system, control, journal = batch.assemble_batch(args.state / "review.db")
    try:
        if args.command == "submit":
            return await crew.submit(system, control, change, key=args.key)
        if args.command == "crew-reply":
            return await crew.reply(
                system, control, RunId(args.run_id), request_id=Digest(args.request_id),
                advice=args.advice, key=args.key,
            )
        run_id = RunId(args.run_id)
        with journal.observation():
            manifest = system.manifest_for_run(run_id)
            reader = crew if manifest and manifest.source_graph.name == crew.ROOT_NAME else batch
            return reader.observe(system, control, run_id)
    finally:
        await control.shutdown()


def _encoded(output: str) -> bytes:
    data = output.encode()
    if len(data) > batch.MAX_RESPONSE_BYTES:
        raise ValueError("report_too_large")
    return data


async def execute(args: argparse.Namespace) -> tuple[bytes, int]:
    if args.command == "schema":
        schema = assessment.schema() if args.kind == "assessment" else Report.model_json_schema()
        return (canonical_json(schema) + "\n").encode(), 0
    if args.private and args.format != "html":
        raise ValueError("private_html_only")
    snapshot, scope = _open(args) if args.command == "open" else _snapshot(args.state)
    if args.command == "inspect":
        from examples.change_review_html import render_patch

        if not args.private:
            raise ValueError("private_html_only")
        if not snapshot or scope != "known":
            raise ValueError("inventory_required")
        listing = snapshot["inventory"]
        patch = inspect_patch(Path(snapshot["repository"]), listing, args.path)
        return _encoded(render_patch(listing, args.path, patch)), 0
    decision = None
    if getattr(args, "assessment", None):
        decision = _load(args.assessment, assessment.MAX_ASSESSMENT_BYTES)
        assessment.validate(decision)
    run = await _observe(args, snapshot if scope == "known" else None)
    report, binding = project(snapshot, scope, run, decision)
    if getattr(args, "template", None):
        if not binding:
            raise ValueError("inventory_required")
        _new(args.template, assessment.template(binding))
    if args.format == "html":
        from examples.change_review_html import render

        names = {}
        if args.private and report.scope == "known":
            names = {batch.file_identity(snapshot["repository"], r["path"]): r["path"]
                     for r in snapshot["inventory"]["files"]}
        replies = {}
        if args.private and run:
            for row in run.get("branches", run["files"]):
                if row["advice"] and row["request"]:
                    replies[row["request"]["message_id"]] = row["advice"]["advice"]
        output = render(report, names, decision if args.private else None, replies)
    else:
        output = canonical_json(report) + "\n"
    data = _encoded(output)
    failed = report.status in {"failed", "cancelled"}
    return data, 1 if failed else 2 if report.partial or report.scope != "known" else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--format", choices=["html", "json"], default="json")
    parser.add_argument("--private", action="store_true", help="include notes and paths in HTML")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("schema").add_argument("kind", choices=["report", "assessment"])
    start = commands.add_parser("open", help="retain inventory and propose a selection")
    start.add_argument("--repository", type=Path, required=True)
    start.add_argument("--before-commit", required=True)
    start.add_argument("--after-commit", required=True)
    inspect = commands.add_parser("inspect", help="view a pinned diff with --format html --private")
    inspect.add_argument("--path", required=True)
    submit = commands.add_parser("submit", help="use every path in selection.json")
    submit.add_argument("--key", required=True)
    submit.add_argument("--allow-local-patch", action="store_true")
    submit.add_argument("--crew", action="store_true", help="select one two-sided whole file")
    status = commands.add_parser("status", help="read a single snapshot without recovery")
    target = status.add_mutually_exclusive_group(required=True)
    target.add_argument("--no-run", action="store_true")
    target.add_argument("--run-id")
    edit = status.add_mutually_exclusive_group()
    edit.add_argument("--template", type=Path, help="create a private assessment draft")
    edit.add_argument("--assessment", type=Path, help="reopen an edited assessment")
    reply = commands.add_parser("crew-reply")
    reply.set_defaults(crew=True)
    for field in ("run-id", "request-id", "advice", "key"):
        reply.add_argument("--" + field, required=True)
    args = parser.parse_args(argv)
    if args.command != "schema" and args.state is None:
        parser.error("--state required")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            data, code = asyncio.run(execute(args))
        sys.stdout.buffer.write(data)
        return code
    except Exception as error:
        # Never forward exception text, which can contain Git paths and private answers.
        reason = str(error).partition(":")[0]
        if "control.idempotency.conflict" in str(error):
            reason = "control.idempotency.conflict"
        elif not re.fullmatch(
            r"(?:batch|crew|review|inventory|selection|assessment|document|report|source|private)"
            r"_[a-z_]{1,60}(?:utf8)?", reason,
        ):
            reason = "file_exists" if isinstance(error, FileExistsError) else "report_error"
        print(json.dumps({"error": reason}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
