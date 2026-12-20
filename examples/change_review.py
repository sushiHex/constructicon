"""Compare Python source as data, retain a review request, and collect advice.

Run from the checkout with ``python -m examples.change_review --help``.
This trusted local entry never executes the submitted source. Its default
commands call no model; only the explicit ``model-advice`` opt-in reaches the
installed entry's owner-permitted Codex READ turn.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from threading import Timer
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from constructicon.api import Constructicon
from constructicon.api.control import ControlPlane
from constructicon.core.address import GitSha, RunId
from constructicon.core.channel import ChannelEndpoint
from constructicon.core.component import ComponentDef, PythonRef
from constructicon.core.control import (
    ADMIN_SCOPE,
    ADVISE_SCOPE,
    OPERATE_SCOPE,
    READ_SCOPE,
    AuthenticatedActor,
    ChannelMessageSummary,
    ControlRejected,
    DetailRef,
    RegistrationCommandResult,
    RunResultPreviewV3,
    RunSubmission,
)
from constructicon.core.envelope import GitRef
from constructicon.core.errors import ContractViolation
from constructicon.core.graph import Connection, Graph, GraphNode
from constructicon.core.identity import Digest, digest
from constructicon.core.ports import Port
from constructicon.core.run import RunStatus
from constructicon.runtime.context import NodeContext
from constructicon.runtime.registry import CapabilityDescriptor, source_digest_for
from constructicon.sdk.std import (
    ADVICE_REPLY,
    ADVICE_REQUEST,
    ADVISOR_CHANNEL,
    ADVISOR_COMPONENT,
    definitions,
)
from constructicon.sdk.types import DefinitionBundle
from constructicon.substrate.channels.mailbox import MailboxChannel
from constructicon.substrate.journal.sqlite import SqliteJournal

SOURCE_BYTES = 32_768
SYMBOL_LIMIT = 25
CHANNEL_ID = "example/change-review"
# This local entry is the trusted transport. Identity is fixed, never a flag.
OPERATOR = AuthenticatedActor(
    actor_id="static:change-review-operator",
    auth_method="static",
    scopes=frozenset({READ_SCOPE, OPERATE_SCOPE, ADMIN_SCOPE, ADVISE_SCOPE}),
)
DEMO_BEFORE = "def total(values):\n    return sum(values)\n"
DEMO_AFTER = (
    "def total(values):\n    return sum(values, start=0)\n\n"
    "def count(values):\n    return len(values)\n"
)
DEMO_ADVICE = "Scripted operator example: add empty-input tests for total and count."


class SourceChange(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    before: str = Field(max_length=SOURCE_BYTES)
    after: str = Field(max_length=SOURCE_BYTES)


class ChangeSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    scope: Literal["top-level public functions and classes; AST comparison only"]
    before_hash: Digest
    after_hash: Digest
    syntax_errors: dict[str, Annotated[str, Field(max_length=160)]] = Field(max_length=2)
    comparison_available: bool
    symbols: dict[str, Annotated[list[Annotated[str, Field(max_length=80)]],
                                Field(max_length=SYMBOL_LIMIT)]] = Field(max_length=3)
    counts: dict[str, Annotated[int, Field(ge=0)]] = Field(max_length=3)
    symbols_partial: bool
    tests_executed: Literal[False]


class ReviewInput(ChangeSummary):
    before_ref: GitRef
    after_ref: GitRef


CHANGE_SCHEMA = ReviewInput.model_json_schema()
CHANGE = Port(
    name="change", type_id="example/PythonChangeReview",
    schema_hash=str(digest("json-schema", 1, CHANGE_SCHEMA)), json_schema=CHANGE_SCHEMA,
)
# The graph forwards this same report shape; publish its real schema rather than
# inventing an opaque second nominal contract for the output.
ANALYSIS = CHANGE.model_copy(update={"name": "analysis"})


def compare_sources(before_source: str, after_source: str) -> ChangeSummary:
    """Trusted local preflight: source text never enters a graph envelope."""

    change = SourceChange(before=before_source, after=after_source)
    snapshots: list[dict[str, list[str]]] = []
    errors: dict[str, str] = {}
    for label, source in (("before", change.before), ("after", change.after)):
        if len(source.encode("utf-8")) > SOURCE_BYTES:
            raise ValueError(f"source_bytes_exceeded: {label} exceeds {SOURCE_BYTES} UTF-8 bytes")
        symbols: dict[str, list[str]] = {}
        try:
            tree = ast.parse(source)
            for node in tree.body:
                if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                        and not node.name.startswith("_")):
                    symbols.setdefault(node.name, []).append(ast.dump(node))
        except (SyntaxError, ValueError, RecursionError) as exc:
            # Do not echo a source line, a host filename, or unbounded diagnostics.
            if isinstance(exc, SyntaxError):
                errors[label] = f"line {exc.lineno}: SyntaxError"
            else:
                errors[label] = type(exc).__name__
        snapshots.append(symbols)
    before, after = snapshots
    changes = {} if errors else {
        "added": sorted(after.keys() - before.keys()),
        "removed": sorted(before.keys() - after.keys()),
        "changed": sorted(name for name in before.keys() & after.keys()
                          if before[name] != after[name]),
    }
    return ChangeSummary.model_validate({
        "scope": "top-level public functions and classes; AST comparison only",
        "before_hash": str(digest("example-python-source", 1, change.before)),
        "after_hash": str(digest("example-python-source", 1, change.after)),
        "syntax_errors": errors,
        "comparison_available": not errors,
        "symbols": {kind: [name[:80] for name in names[:SYMBOL_LIMIT]]
                    for kind, names in changes.items()},
        "counts": {kind: len(names) for kind, names in changes.items()},
        "symbols_partial": any(len(names) > SYMBOL_LIMIT or any(len(n) > 80 for n in names)
                               for names in changes.values()),
        "tests_executed": False,
    })


ADVICE_SCOPE = "top-level public definition parts and whole-module AST comparison only"
_DEFINITION_KINDS = {ast.FunctionDef: "function", ast.AsyncFunctionDef: "async_function",
                     ast.ClassDef: "class"}


def _public_definitions(tree: ast.Module) -> dict[str, list[ast.AST]]:
    groups: dict[str, list[ast.AST]] = {}
    for node in tree.body:
        if isinstance(node, tuple(_DEFINITION_KINDS)) and not node.name.startswith("_"):
            groups.setdefault(node.name, []).append(node)
    return groups


def _kind(group: list[ast.AST]) -> str:
    return _DEFINITION_KINDS[type(group[0])] if len(group) == 1 else "multiple"


def _dump(value: Any) -> str:
    if isinstance(value, list):
        return "[" + ",".join(_dump(item) for item in value) + "]"
    return ast.dump(value) if isinstance(value, ast.AST) else repr(value)


def _changed_parts(before: Any, after: Any) -> list[str]:
    """Which parts of one definition pair differ (ADR 0027, exact meaning)."""
    parts = set()
    if type(before) is not type(after):
        parts.add("kind")
    header = ("name", "body", "decorator_list")
    # Function <-> class headers have different fields: they are incomparable.
    if before._fields != after._fields or any(
            _dump(getattr(before, field, None)) != _dump(getattr(after, field, None))
            for field in before._fields if field not in header):
        parts.add("signature")
    if _dump(before.decorator_list) != _dump(after.decorator_list):
        parts.add("decorators")
    split = [(node.body[:1], node.body[1:]) if ast.get_docstring(node, clean=False) is not None
             else ([], node.body) for node in (before, after)]
    # The docstring is the leading string Expr node itself, prefix kind included.
    if _dump(split[0][0]) != _dump(split[1][0]):
        parts.add("docstring")
    if _dump(split[0][1]) != _dump(split[1][1]):
        parts.add("body")
    return sorted(parts)


def compare_advice_sources(before_source: str, after_source: str) -> dict[str, Any]:
    """The advice route's bounded summary: V1's base fields plus ADR 0027's facts.

    Local preflight only; the human-review summary and its port stay as they
    are. Kinds and changed parts align by position with the symbol lists and
    are null when those names are partial; the whole-module bit is null only
    when either source does not parse.
    """
    report = compare_sources(before_source, after_source).model_dump(
        mode="json", exclude={"tests_executed"})
    report["scope"] = ADVICE_SCOPE
    report.update(kinds=None, changed_parts=None, module_ast_changed=None)
    if not report["comparison_available"]:
        return report
    try:
        trees = ast.parse(before_source), ast.parse(after_source)
        report["module_ast_changed"] = ast.dump(trees[0]) != ast.dump(trees[1])
        if report["symbols_partial"]:
            return report
        before, after = (_public_definitions(tree) for tree in trees)
        symbols = report["symbols"]
        report["kinds"] = {
            "added": [_kind(after[name]) for name in symbols["added"]],
            "removed": [_kind(before[name]) for name in symbols["removed"]],
            "changed": [_kind(before[name]) if len(before[name]) > 1 else _kind(after[name])
                        for name in symbols["changed"]],
        }
        report["changed_parts"] = [
            None if len(before[name]) > 1 or len(after[name]) > 1
            else _changed_parts(before[name][0], after[name][0])
            for name in symbols["changed"]
        ]
    except RecursionError:
        # compare_sources parsed both; a structure too deep to compare is refused.
        raise ValueError("source_structure_unbounded: the module is too deep to compare") from None
    return report


async def prepare_review(ctx: NodeContext, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
    """Compose a bounded report and canonical advisor request, carrying GitRefs."""

    analysis = ReviewInput.model_validate(inputs["change"]).model_dump(mode="json")
    return {
        "analysis": analysis,
        "request": {"question": "What tests or follow-up does this change need?",
                    "analysis": analysis},
    }


def inspection() -> DefinitionBundle:
    inputs, outputs = (CHANGE,), (ANALYSIS, ADVICE_REQUEST)
    return DefinitionBundle(
        definition=ComponentDef(
            name="example/prepare-python-review", role="node",
            capability_requirements=(), inputs=inputs, outputs=outputs,
            body=PythonRef(
                package="examples", module=prepare_review.__module__,
                qualname=prepare_review.__qualname__,
                contract_hash=digest("component-contract", 1, {
                    "inputs": [port.model_dump(mode="json") for port in inputs],
                    "outputs": [port.model_dump(mode="json") for port in outputs],
                }),
                source_digest=source_digest_for(prepare_review),
            ),
        ),
        implementation=prepare_review,
    )


def review_graph(
    versions: Mapping[str, Digest], *, prepare: DefinitionBundle | None = None,
) -> Graph:
    """Exact retained versions; registration never needs to move stable pointers."""

    prepare = inspection() if prepare is None else prepare
    return Graph(
        name="python-change-review",
        nodes=(
            GraphNode(id="inspect", body=prepare.ref(version=str(versions[prepare.name]))),
            GraphNode(id="review", body=next(
                bundle for bundle in definitions() if bundle.name == ADVISOR_COMPONENT
            ).ref(version=str(versions[ADVISOR_COMPONENT]),
                  bind={ADVISOR_CHANNEL: CHANNEL_ID})),
        ),
        connections=(Connection(src="inspect", dst="review", map={"request": "inspect.request"}),),
        inputs=prepare.definition.inputs, outputs=(prepare.definition.outputs[0], ADVICE_REPLY),
    )


def assemble(db: Path) -> tuple[Constructicon, ControlPlane]:
    return assemble_local(SqliteJournal(db))


def assemble_local(journal: SqliteJournal) -> tuple[Constructicon, ControlPlane]:
    mailbox = MailboxChannel(journal, channel_id=CHANNEL_ID)
    system = Constructicon(
        journal=journal, capabilities={CHANNEL_ID: mailbox},
        catalog={CHANNEL_ID: CapabilityDescriptor(
            capability_id=CHANNEL_ID, kind="channel.mailbox", revision="1",
            channel_profile=mailbox.profile,
            endpoint=ChannelEndpoint(lane="change-review", interaction="advice",
                                     recipient_actor_id=OPERATOR.actor_id),
        )},
    )
    return system, ControlPlane(system=system, store=journal)


def checked(value: Any) -> Any:
    if isinstance(value, ControlRejected):
        raise RuntimeError(value.model_dump_json())
    return value


async def register(control: ControlPlane, *preparers: DefinitionBundle) -> dict[str, Digest]:
    bundles = (
        inspection(), next(b for b in definitions() if b.name == ADVISOR_COMPONENT), *preparers,
    )
    versions = {}
    for bundle in bundles:
        result = checked(await control.registry_register(
            OPERATOR, definition=bundle,
            idempotency_key=f"register:{bundle.name}:{bundle.definition.content_hash()}",
        ))
        assert isinstance(result, RegistrationCommandResult)
        versions[bundle.name] = result.version
    return versions


async def wait_for(control: ControlPlane, run_id: RunId, *, allow_parked: bool) -> None:
    deadline = asyncio.get_running_loop().time() + 15
    while True:
        summary = checked(control.runs_status(OPERATOR, run_id))
        if summary.status in {RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED}:
            return
        if allow_parked and summary.status is RunStatus.PARKED:
            return
        if asyncio.get_running_loop().time() >= deadline:
            raise RuntimeError(f"review_wait_timeout: run={run_id} status={summary.status.value}")
        await asyncio.sleep(0.01)


def request_for(control: ControlPlane, run_id: RunId) -> ChannelMessageSummary | None:
    cursor = None
    while True:
        page = checked(control.channels_inbox(OPERATOR, cursor=cursor, limit=100))
        for item in page.items:
            if item.run_id == run_id and item.kind == "request" and item.channel_id == CHANNEL_ID:
                return item
        cursor = page.page.next_cursor
        if cursor is None:
            return None


def git(
    repository: Path, *arguments: str, literal_paths: bool = True, max_stdout: int | None = None,
) -> bytes:
    """Fixed Git operations; no shell, hooks, or ambient Git environment/global config."""

    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_NO_REPLACE_OBJECTS": "1", "GIT_TERMINAL_PROMPT": "0",
                # Git's documented empty protocol allowlist overrides local
                # remote policy too; missing partial-clone blobs must not fetch.
                "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1",
                "GIT_AUTHOR_DATE": "2026-01-01T00:00:00 +0000",
                "GIT_COMMITTER_DATE": "2026-01-01T00:00:00 +0000"})
    command = [
        "git", "--no-pager", *(["--literal-pathspecs"] if literal_paths else []),
        "-C", str(repository), "-c", f"core.hooksPath={os.devnull}",
        "-c", "commit.gpgsign=false", *arguments,
    ]
    if max_stdout is not None:
        # A tree diff can produce arbitrary output. Read at most one byte past
        # the limit, and keep the deadline active during both read and wait.
        with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            assert process.stdout is not None
            expired: list[bool] = []

            def deadline() -> None:
                # Only a child still running at expiry timed out. Record it
                # before the kill: wait() can return as soon as that lands.
                if process.poll() is None:
                    expired.append(True)
                    process.kill()

            timer = Timer(15, deadline)
            timer.start()
            try:
                output = process.stdout.read(max_stdout + 1)
                if len(output) > max_stdout:
                    raise ValueError("review_git_output_exceeded: bounded Git output exceeded")
                code = process.wait()
                if expired:
                    # Whatever status the kill left, the output may be a prefix.
                    raise ValueError(f"review_git_timeout: {arguments[0]} timed out")
                if code:
                    raise ValueError(f"review_git_failed: {arguments[0]} exited {code}")
                return output
            finally:
                timer.cancel()
                timer.join()
                if process.poll() is None:
                    process.kill()
    try:
        result = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=15, check=False)
    except subprocess.TimeoutExpired:
        raise ValueError(f"review_git_timeout: {arguments[0]} timed out") from None
    if result.returncode:
        raise ValueError(f"review_git_failed: {arguments[0]} exited {result.returncode}")
    return result.stdout


def validate_review_commits(
    repository: Path, *commits: str, max_stdout: int | None = None,
) -> int:
    """Check exact commit IDs and return the repository's object ID width."""
    # Git 67ad42147a7acc2af6074753ebd03d904476118f: builtin/rev-parse.c:1104-1121
    # puts the storage algorithm name (hash.c:201,217) followed by LF.
    # builtin/cat-file.c:133-139 prints the object type followed by LF for -t.
    object_format = git(repository, "rev-parse", "--show-object-format=storage",
                        max_stdout=max_stdout)
    oid_width = {b"sha1\n": 40, b"sha256\n": 64}.get(object_format)
    if oid_width is None:
        raise ValueError("review_commit_invalid: unsupported Git object format")
    for commit in commits:
        if len(commit) != oid_width or re.fullmatch(r"[0-9a-f]+", commit) is None:
            raise ValueError("review_commit_invalid: supply a full lowercase commit SHA")
        if git(repository, "cat-file", "-t", commit, max_stdout=max_stdout) != b"commit\n":
            raise ValueError("review_commit_invalid: object is not a commit")
    return oid_width


def committed_blob_size(repository: Path, commit: str, path: str) -> int | None:
    """Return None only when the verified commit has no entry at this path."""
    validate_review_commits(repository, commit)
    return _committed_blob_size(repository, commit, path)


def _committed_blob_size(repository: Path, commit: str, path: str) -> int | None:
    """Measure one path at an already validated commit."""
    if (not path or len(path) > 200 or path.startswith("/") or ":" in path
            or "\\" in path or any(part in {"", ".", ".."} for part in path.split("/"))):
        raise ValueError("review_path_invalid: supply a repository-relative POSIX file path")
    entry = git(repository, "ls-tree", "--full-tree", "-z", commit, "--", path)
    if not entry:
        return None
    if entry.split(b" ", 1)[0] not in {b"100644", b"100755"}:
        raise ValueError("review_source_invalid: select an ordinary committed file")
    selector = f"{commit}:{path}"
    if git(repository, "cat-file", "-t", selector).strip() != b"blob":
        raise ValueError("review_source_invalid: selected object is not a file blob")
    return int(git(repository, "cat-file", "-s", selector))


def oversized_blob_detail(path: str, side: str, commit: str, size: int) -> str:
    return (
        f"{json.dumps(path, ensure_ascii=True)} at {side} revision "
        f"{commit} is {size} bytes (maximum {SOURCE_BYTES} bytes per file)"
    )


def _read_committed_blob(repository: Path, commit: str, path: str) -> tuple[GitRef, str]:
    source = git(repository, "cat-file", "blob", f"{commit}:{path}").decode("utf-8-sig")
    reference = GitRef(repository=str(repository.resolve()), commit=GitSha(commit), paths=(path,))
    return reference, source


def committed_source(repository: Path, commit: str, path: str, *, side: str = "selected") -> tuple[GitRef, str]:
    size = committed_blob_size(repository, commit, path)
    if size is None:
        raise ValueError("review_source_invalid: select an ordinary committed file")
    if size > SOURCE_BYTES:
        raise ValueError("source_bytes_exceeded: " + oversized_blob_detail(path, side, commit, size))
    return _read_committed_blob(repository, commit, path)


def demo_commits(state: Path) -> tuple[Path, str, str]:
    """Materialize only the fixed tutorial repository; repeated calls reuse its commits."""

    repository = state / "sample"
    if not repository.exists():
        repository.mkdir(parents=True)
        git(repository, "init", "--quiet")
        for text, message in ((DEMO_BEFORE, "before"), (DEMO_AFTER, "after")):
            (repository / "calc.py").write_text(text, encoding="utf-8", newline="\n")
            git(repository, "add", "--", "calc.py")
            git(repository, "-c", "user.name=Example", "-c", "user.email=example@example.invalid",
                "commit", "--quiet", "-m", message)
    before = git(repository, "rev-parse", "HEAD^").decode("ascii").strip()
    after = git(repository, "rev-parse", "HEAD").decode("ascii").strip()
    return repository, before, after


def read_detail(control: ControlPlane, reference: DetailRef) -> Any:
    cursor = None
    parts = []
    while True:
        chunk = checked(control.details_read(OPERATOR, reference, cursor=cursor, max_bytes=16_000))
        parts.append(chunk.text)
        cursor = chunk.next_cursor
        if cursor is None:
            return json.loads("".join(parts))


async def model_advice(args: argparse.Namespace) -> dict[str, Any]:
    """The explicit opt-in: the installed entry's one owner-permitted Codex READ turn.

    Only the bounded summary crosses; source text, GitRefs and paths never do.
    Without the private host, an owner-minted READ permit and a live window this
    ends in a named refusal, never a fallback.
    """
    from constructicon.api import change_review_advice as advice

    _, before = committed_source(args.repository, args.before_commit, args.path, side="before")
    _, after = committed_source(args.repository, args.after_commit, args.path, side="after")
    summary = advice.ChangeSummaryV2.model_validate(compare_advice_sources(before, after))
    return await advice.dispatch(args, summary)


async def execute(args: argparse.Namespace) -> dict[str, Any]:
    change = None
    if args.command == "model-advice":
        return await model_advice(args)
    if args.command == "demo":
        repository, before_commit, after_commit = demo_commits(args.state)
        before_ref, before = committed_source(repository, before_commit, "calc.py", side="before")
        after_ref, after = committed_source(repository, after_commit, "calc.py", side="after")
        if before != DEMO_BEFORE or after != DEMO_AFTER:
            raise ValueError("review_demo_changed: use a fresh state directory for the example")
        change = ReviewInput(**compare_sources(before, after).model_dump(),
                             before_ref=before_ref, after_ref=after_ref)
    elif args.command == "submit":
        # Read immutable blobs and validate before opening or creating the durable store.
        before_ref, before = committed_source(args.repository, args.before_commit, args.path, side="before")
        after_ref, after = committed_source(args.repository, args.after_commit, args.path, side="after")
        change = ReviewInput(**compare_sources(before, after).model_dump(),
                             before_ref=before_ref, after_ref=after_ref)
    db = args.state / "review.db"
    if args.command in {"status", "reply"} and not db.is_file():
        raise ValueError("review_store_missing: submit a review first")
    args.state.mkdir(parents=True, exist_ok=True)
    _, control = assemble(db)
    response: dict[str, Any] = {}
    try:
        if args.command == "status":
            # Status is observational: it does not start recovery workers.
            run_id = RunId(args.run_id)
        elif change is not None:
            versions = await register(control)
            await control.startup()
            submission = checked(await control.runs_start(
                OPERATOR, proposal=review_graph(versions),
                inputs={"change": change.model_dump(mode="json")},
                idempotency_key=args.key,
            ))
            assert isinstance(submission, RunSubmission)
            run_id = submission.run_id
            response["submission"] = submission.model_dump(mode="json")
            await wait_for(control, run_id, allow_parked=True)
        else:
            run_id = RunId(args.run_id)
            await control.startup()
        request = request_for(control, run_id)
        response["request"] = request.model_dump(mode="json") if request else None
        response["request_payload"] = (
            read_detail(control, request.detail)["envelope"]["payload"] if request else None
        )
        if args.command in {"demo", "reply"} and request is not None:
            reply = checked(await control.channels_reply(
                OPERATOR, message_id=request.message_id,
                payload=DEMO_ADVICE if args.command == "demo" else args.advice,
                idempotency_key=f"{args.key}:advice" if args.command == "demo" else args.key,
            ))
            response["reply"] = reply.model_dump(mode="json")
            await wait_for(control, run_id, allow_parked=False)
        elif args.command == "reply":
            raise ValueError("review_request_missing: this run has no change-review request")
        result = checked(control.runs_result(OPERATOR, run_id))
        assert isinstance(result, RunResultPreviewV3)
        response["result"] = result.model_dump(mode="json")
        return response
    finally:
        await control.shutdown()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True, help="local durable state directory")
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="complete an explicitly scripted operator example")
    demo.add_argument("--key", required=True)
    submit = commands.add_parser("submit", help="compare committed Python blobs; park for advice")
    submit.add_argument("--repository", type=Path, required=True)
    submit.add_argument("--before-commit", required=True)
    submit.add_argument("--after-commit", required=True)
    submit.add_argument("--path", required=True)
    submit.add_argument("--key", required=True)
    reply = commands.add_parser("reply", help="answer as the fixed local operator")
    reply.add_argument("--run-id", required=True)
    reply.add_argument("--advice", required=True)
    reply.add_argument("--key", required=True)
    status = commands.add_parser("status", help="read a durable result without starting recovery")
    status.add_argument("--run-id", required=True)
    advise = commands.add_parser(
        "model-advice",
        help="opt in: one owner-permitted Codex READ turn on the private Linux host",
    )
    advise.add_argument("--repository", type=Path, required=True)
    advise.add_argument("--before-commit", required=True)
    advise.add_argument("--after-commit", required=True)
    advise.add_argument("--path", required=True)
    from constructicon.api.change_review_advice import add_arguments

    add_arguments(advise, state_flag="--host-state")
    try:
        args = parser.parse_args()
        response = asyncio.run(execute(args))
        print(json.dumps(response, indent=2))
        if args.command == "model-advice":
            return int("result" in response and response["result"]["status"] != "succeeded")
        return int(response["result"]["status"] not in {"succeeded", "parked"})
    except ContractViolation as exc:
        print(json.dumps({"error": str(exc), "refusal": [str(code) for code in exc.refusal]}),
              file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    # Reloadable PythonRefs must name the importable module, never __main__.
    from examples.change_review import main as entry

    raise SystemExit(entry())
