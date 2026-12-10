"""Sealed metadata for an oversized file's local-only Git patch."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from constructicon.core.address import GitSha
from constructicon.core.component import ComponentDef, PythonRef
from constructicon.core.envelope import GitRef
from constructicon.core.identity import digest
from constructicon.core.ports import Port
from constructicon.runtime.context import NodeContext
from constructicon.runtime.registry import source_digest_for
from constructicon.sdk.std import ADVICE_REQUEST
from constructicon.sdk.types import DefinitionBundle
from examples.change_review import SOURCE_BYTES, _committed_blob_size, git, validate_review_commits
from examples.change_review_inventory import MAX_PATCH_BYTES, bounded_patch, render_local_patch

PATCH_COMPONENT = "example/prepare-local-patch-review"
PATCH_SCOPE = "zero-context local Git patch only; full-source AST comparison unavailable"
BlobOid = Annotated[GitSha, Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]


class PatchReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    scope: Literal[PATCH_SCOPE]
    evidence_partial: Literal[True]
    tests_executed: Literal[False]
    before_ref: GitRef
    after_ref: GitRef
    before_blob: BlobOid
    after_blob: BlobOid
    before_bytes: Annotated[int, Field(ge=0)]
    after_bytes: Annotated[int, Field(ge=0)]
    patch_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    patch_bytes: Annotated[int, Field(gt=0, le=MAX_PATCH_BYTES)]

    @model_validator(mode="after")
    def validate_patch_subject(self) -> PatchReviewInput:
        if max(self.before_bytes, self.after_bytes) <= SOURCE_BYTES:
            raise ValueError("patch review requires at least one oversized blob")
        if self.before_blob == self.after_blob:
            raise ValueError("patch review requires different blobs")
        return self


def read_patch(
    repository: Path, before_commit: str, after_commit: str, path: str,
) -> tuple[PatchReviewInput, bytes]:
    """Validate both regular committed blobs and measure the same local patch for either read."""
    validate_review_commits(repository, before_commit, after_commit)
    before_bytes = _committed_blob_size(repository, before_commit, path)
    after_bytes = _committed_blob_size(repository, after_commit, path)
    if (
        not path.endswith(".py") or before_bytes is None or after_bytes is None
        or max(before_bytes, after_bytes) <= SOURCE_BYTES
    ):
        raise ValueError("batch_patch_subject_invalid: requires two committed Python files "
                         "and at least one oversized blob")
    patch = bounded_patch(repository, before_commit, after_commit, path, retained=True)
    locator = str(repository.resolve())
    return PatchReviewInput(
        scope=PATCH_SCOPE, evidence_partial=True, tests_executed=False,
        before_ref=GitRef(repository=locator, commit=GitSha(before_commit), paths=(path,)),
        after_ref=GitRef(repository=locator, commit=GitSha(after_commit), paths=(path,)),
        before_blob=GitSha(git(repository, "rev-parse", "--verify", f"{before_commit}:{path}",
                               max_stdout=65).decode("ascii").strip()),
        after_blob=GitSha(git(repository, "rev-parse", "--verify", f"{after_commit}:{path}",
                              max_stdout=65).decode("ascii").strip()),
        before_bytes=before_bytes, after_bytes=after_bytes,
        patch_sha256=hashlib.sha256(patch).hexdigest(), patch_bytes=len(patch),
    ), patch


def render_retained_patch(change: PatchReviewInput) -> str:
    before, after = change.before_ref, change.after_ref
    observed, patch = read_patch(
        Path(before.repository), before.commit, after.commit, before.paths[0],
    )
    if observed != change:
        raise ValueError("batch_patch_mismatch: local patch does not reproduce the retained input")
    return render_local_patch(patch)


def patch_request(change: PatchReviewInput) -> dict[str, Any]:
    return {
        "question": "Inspect the retained local patch before advising on tests or follow-up.",
        "analysis": change.model_dump(mode="json"),
    }


async def prepare_patch_review(ctx: NodeContext, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
    request = patch_request(PatchReviewInput.model_validate(inputs["change"]))
    return {"analysis": request["analysis"], "request": request}


def patch_inspection() -> DefinitionBundle:
    schema = PatchReviewInput.model_json_schema()
    change = Port(name="change", type_id="example/LocalPatchReview",
                  schema_hash=str(digest("json-schema", 1, schema)), json_schema=schema)
    inputs, outputs = (change,), (change.model_copy(update={"name": "analysis"}), ADVICE_REQUEST)
    return DefinitionBundle(
        definition=ComponentDef(
            name=PATCH_COMPONENT, role="node",
            capability_requirements=(), inputs=inputs, outputs=outputs,
            body=PythonRef(
                package="examples", module=prepare_patch_review.__module__,
                qualname=prepare_patch_review.__qualname__,
                contract_hash=digest("component-contract", 1, {
                    "inputs": [port.model_dump(mode="json") for port in inputs],
                    "outputs": [port.model_dump(mode="json") for port in outputs],
                }),
                source_digest=source_digest_for(prepare_patch_review),
            ),
        ),
        implementation=prepare_patch_review,
    )
