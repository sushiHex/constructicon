from types import SimpleNamespace

import pytest
from examples.source_review_rehearsal import instruction_for as rehearsed_instruction

from constructicon.api import change_review_source as route
from constructicon.core.errors import ContractViolation
from constructicon.core.executor import ExecutorError, ExecutorFailure, ExecutorSuccess, Usage
from constructicon.substrate.executors.claude_provider import ClaudeOperatorHandle
from constructicon.substrate.git.contained import ContainedWorkspace

REQUEST = route.SourceReviewInput(
    review_commit="a" * 40, document_sha256="b" * 64, document_bytes=512,
)


def test_source_instruction_is_the_exact_rehearsed_instruction():
    assert route.instruction_for(REQUEST) == rehearsed_instruction(REQUEST)


@pytest.mark.parametrize("change", [
    {"review_commit": "c" * 40},
    {"document_sha256": "d" * 64},
    {"document_bytes": 513},
    {"document_bytes": "512"},
    {"path": "subject/private.py"},
])
async def test_another_instruction_or_unexpected_subject_data_cannot_touch_capabilities(change):
    def capability(alias):
        pytest.fail(f"unexpected lookup of {alias}")

    ctx = SimpleNamespace(
        run_id=route.source_run_id(route.instruction_for(REQUEST)), capability=capability,
    )
    with pytest.raises(ContractViolation):
        await route.review_node(ctx, {"request": {**REQUEST.model_dump(), **change}})


_REPLY = "  {non-JSON: source quotation} \u03bb\n"


@pytest.mark.parametrize(("base", "outcome", "problem"), [
    (REQUEST.review_commit, ExecutorSuccess(
        raw_reply=_REPLY, requested_model="review-model", usage=Usage(input_tokens=10),
    ), None),
    ("e" * 40, ExecutorSuccess(raw_reply=_REPLY), "exact workspace"),
    (REQUEST.review_commit, ExecutorFailure(
        raw_reply=_REPLY, error=ExecutorError(kind="timeout", detail="test timeout"),
    ), "did not complete"),
    (REQUEST.review_commit, ExecutorSuccess(
        raw_reply="\u03bb" * (route.REPLY_MAX_BYTES // 2) + "a",
    ), "bounded record"),
], ids=["opaque", "wrong-workspace", "salvaged-failure", "too-large"])
async def test_source_review_uses_the_exact_workspace_and_keeps_the_reply_opaque(
    base, outcome, problem,
):
    handle = object.__new__(ClaudeOperatorHandle)
    workspace = object.__new__(ContainedWorkspace)
    object.__setattr__(workspace, "base", base)
    sent = []

    async def execute(task, *, workspace, grants):
        sent.append((task, workspace, grants))
        return outcome

    handle.execute = execute
    handle.context = SimpleNamespace(binding=SimpleNamespace(revision="sha256:" + "0" * 64))
    instruction = route.instruction_for(REQUEST)
    caps = {route.EXECUTOR: handle, route.WORKSPACE: workspace}
    ctx = SimpleNamespace(
        run_id=route.source_run_id(instruction), capability=caps.__getitem__, grants=object(),
    )
    if problem is not None:
        with pytest.raises(ContractViolation, match=problem):
            await route.review_node(ctx, {"request": REQUEST.model_dump()})
        assert len(sent) == int(base == REQUEST.review_commit)
        return

    result = await route.review_node(ctx, {"request": REQUEST.model_dump()})
    [(task, sent_workspace, sent_grants)] = sent
    assert task.instruction == instruction
    assert task.context == () and task.response_schema is None
    assert sent_workspace is workspace and sent_grants is ctx.grants
    assert result["reply"]["reply"] == _REPLY
    assert result["reply"]["reply_bytes"] == len(_REPLY.encode("utf-8"))
    assert result["reply"]["served_model"] is None
    assert result["reply"]["usage"] == {"input_tokens": 10, "output_tokens": None}
