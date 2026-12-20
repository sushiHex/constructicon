"""Sealed evidence for local advice on an added committed Python file."""

from __future__ import annotations

import ast
import warnings
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from constructicon.core.address import GitSha
from constructicon.core.component import ComponentDef, PythonRef
from constructicon.core.envelope import GitRef
from constructicon.core.identity import digest
from constructicon.core.ports import Port
from constructicon.runtime.context import NodeContext
from constructicon.runtime.registry import source_digest_for
from constructicon.sdk.std import ADVICE_REQUEST
from constructicon.sdk.types import DefinitionBundle
from examples.change_review import (
    SOURCE_BYTES,
    SYMBOL_LIMIT,
    _committed_blob_size,
    _public_definitions,
    git,
    oversized_blob_detail,
    validate_review_commits,
)
from examples.change_review_patch import BlobOid

ADDED_COMPONENT = "example/prepare-added-python-review"
ADDED_SCOPE = "added Python file; after-only top-level public functions and classes"


class AddedReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    scope: Literal[ADDED_SCOPE]
    before_status: Literal["absent"]
    before_ref: GitRef
    after_ref: GitRef
    after_blob: BlobOid
    after_bytes: Annotated[int, Field(ge=0, le=SOURCE_BYTES)]
    symbol_count: Annotated[int, Field(ge=0, le=SOURCE_BYTES)] | None
    symbols: Annotated[list[Annotated[str, Field(max_length=80)]],
                       Field(max_length=SYMBOL_LIMIT)] | None
    symbols_partial: bool | None
    syntax_error: Annotated[str, Field(max_length=160)] | None
    tests_executed: Literal[False]


def read_added(
    repository: Path, before_commit: str, after_commit: str, path: str,
) -> AddedReviewInput:
    """Measure only the new blob after verifying exact absence at the baseline."""
    validate_review_commits(repository, before_commit, after_commit, max_stdout=128)
    before_size = _committed_blob_size(repository, before_commit, path)
    if not path.endswith(".py") or before_size is not None:
        raise ValueError("batch_added_subject_invalid: requires a Python path absent at baseline")
    size = _committed_blob_size(repository, after_commit, path)
    if size is None:
        raise ValueError("batch_added_subject_invalid: selected path is absent after the change")
    if size > SOURCE_BYTES:
        detail = oversized_blob_detail(path, "after", after_commit, size)
        raise ValueError(f"source_bytes_exceeded: {detail}")
    # Git v2.53.0 builtin/rev-parse.c emits the full object ID and LF for --verify.
    # builtin/cat-file.c:217-241 streams only raw bytes for a selected blob.
    oid = git(repository, "rev-parse", "--verify", f"{after_commit}:{path}",
              max_stdout=65).decode("ascii").strip()
    raw = git(repository, "cat-file", "blob", oid, max_stdout=SOURCE_BYTES)
    if len(raw) != size:
        raise ValueError("batch_added_blob_invalid: blob byte count contradicts Git metadata")
    if b"\0" in raw:
        raise ValueError("batch_added_encoding_invalid: added Python source contains NUL")
    try:
        source = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("batch_added_encoding_invalid: added source must be UTF-8") from None
    names = None
    error = None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            warnings.simplefilter("ignore", SyntaxWarning)
            names = sorted(_public_definitions(ast.parse(source)))
    except SyntaxError as exc:
        error = f"line {exc.lineno}: SyntaxError"
    except (ValueError, RecursionError) as exc:
        error = type(exc).__name__
    locator = str(repository.resolve())
    return AddedReviewInput(
        scope=ADDED_SCOPE, before_status="absent",
        before_ref=GitRef(repository=locator, commit=GitSha(before_commit), paths=(path,)),
        after_ref=GitRef(repository=locator, commit=GitSha(after_commit), paths=(path,)),
        after_blob=GitSha(oid), after_bytes=size,
        symbol_count=len(names) if names is not None else None,
        symbols=[name[:80] for name in names[:SYMBOL_LIMIT]] if names is not None else None,
        symbols_partial=(len(names) > SYMBOL_LIMIT or any(len(name) > 80 for name in names)
                         if names is not None else None),
        syntax_error=error, tests_executed=False,
    )


def added_request(change: AddedReviewInput) -> dict[str, Any]:
    return {
        "question": "What tests or follow-up does this added Python file need?",
        "analysis": change.model_dump(mode="json"),
    }


async def prepare_added_review(ctx: NodeContext, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
    request = added_request(AddedReviewInput.model_validate(inputs["change"]))
    return {"analysis": request["analysis"], "request": request}


def added_inspection() -> DefinitionBundle:
    schema = AddedReviewInput.model_json_schema()
    change = Port(name="change", type_id="example/AddedPythonReview",
                  schema_hash=str(digest("json-schema", 1, schema)), json_schema=schema)
    inputs, outputs = (change,), (change.model_copy(update={"name": "analysis"}), ADVICE_REQUEST)
    return DefinitionBundle(
        definition=ComponentDef(
            name=ADDED_COMPONENT, role="node",
            capability_requirements=(), inputs=inputs, outputs=outputs,
            body=PythonRef(
                package="examples", module=prepare_added_review.__module__,
                qualname=prepare_added_review.__qualname__,
                contract_hash=digest("component-contract", 1, {
                    "inputs": [port.model_dump(mode="json") for port in inputs],
                    "outputs": [port.model_dump(mode="json") for port in outputs],
                }),
                source_digest=source_digest_for(prepare_added_review),
            ),
        ),
        implementation=prepare_added_review,
    )
