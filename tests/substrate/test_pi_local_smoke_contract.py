"""Offline checks for the local Pi smoke acceptance contract."""

import pytest

from constructicon.substrate.executors.pi_protocol import ReadCall
from tests.substrate.test_real_pi_durable_read import tool_evidence
from tests.substrate.test_real_pi_local_read import answer_matches, tool_text_matches


@pytest.mark.parametrize("answer", ["abc123", "  abc123\n", "```\nabc123\n```",
                                    "```text\r\nabc123\r\n```"])
def test_answer_accepts_only_value_or_one_fence(answer):
    assert answer_matches(answer, "abc123")


@pytest.mark.parametrize("answer", ["", "Here: abc123", "abc123 xyz",
                                    "```\nabc123\n```\nxyz",
                                    "```\nabc123\n```\n```\nxyz\n```",
                                    "```\nabc123\nxyz\n```", "`abc123`"])
def test_answer_rejects_prose_conflicts_and_partial_fences(answer):
    assert not answer_matches(answer, "abc123")


def test_tool_result_requires_exact_fixture_text():
    assert tool_text_matches([{"type": "text", "text": "abc123"}], "abc123")
    assert not tool_text_matches([{"type": "text", "text": "prefix abc123"}], "abc123")
    assert not tool_text_matches([{"type": "text", "text": "abc123"},
                                  {"type": "text", "text": "extra"}], "abc123")
    assert not tool_text_matches(None, "abc123")


@pytest.mark.parametrize(
    "arguments, texts, correlated, expected",
    [
        ({"path": "fixture.txt"}, ["abc123"], True, ("bare", True, True, True, True)),
        ({"path": "fixture.txt", "offset": 1}, ["abc123"], True,
         ("bare", False, True, True, False)),
        ({"path": "./fixture.txt"}, ["abc123"], True, ("dot_relative", False, True, True, False)),
        ({"path": "/workspace/fixture.txt"}, ["different"], True,
         ("workspace_absolute", False, True, False, False)),
        ({"path": "private-path"}, ["private-content"], True, ("other", False, True, False, False)),
        ({"path": "fixture.txt"}, ["abc", "123"], True, ("bare", True, False, False, False)),
        ({"path": "fixture.txt"}, ["abc123"], False, ("bare", True, True, True, False)),
        ({}, None, False, ("missing", False, None, None, False)),
    ],
)
def test_durable_receipt_distinguishes_read_evidence(arguments, texts, correlated, expected):
    content = None if texts is None else [{"type": "text", "text": text} for text in texts]
    result = {"isError": False, "content": content} if correlated else None
    call = ReadCall(arguments, started=True, ended=content is not None,
                    content=content, result=result)

    path, args, single_text, content_match, tool_match = expected
    assert tool_evidence(call, "abc123") == {
        "read_path_form": path,
        "read_arguments_match": args,
        "read_correlated_success_observed": correlated,
        "read_single_text_block": single_text,
        "read_content_matches": content_match,
        "tool_result_matches": tool_match,
    }
