"""Offline checks for the local Pi smoke acceptance contract."""

import json
import subprocess
import sys
from dataclasses import replace

import pytest

from constructicon.substrate.executors.linux import ProcessResult
from constructicon.substrate.executors.pi_local import _SERVER
from constructicon.substrate.executors.pi_protocol import ReadCall
from tests.substrate import test_real_pi_durable_read as durable_smoke
from tests.substrate.test_pi_protocol import CLEAN, decoded
from tests.substrate.test_real_pi_durable_read import (
    loader_evidence,
    peer_startup_evidence,
    record_worker_result,
    tool_evidence,
)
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


@pytest.mark.parametrize(
    "setup, code, expected",
    [
        ("""
def fail_launch(*args, **kwargs):
    raise FileNotFoundError(2, 'private binary')
subprocess.Popen = fail_launch
""", 70, ("server_launch_failed", 2, None)),
        ("""
class Exited:
    def poll(self):
        print('private server output', file=sys.stderr)
        return 0
subprocess.Popen = lambda *args, **kwargs: Exited()
""", 71, ("server_exited_before_ready", None, 0)),
        ("""
class Exited:
    def poll(self):
        return -9
subprocess.Popen = lambda *args, **kwargs: Exited()
""", 71, ("server_exited_before_ready", None, -9)),
        ("""
class Running:
    def poll(self):
        return None
    def terminate(self):
        print('private shutdown log', file=sys.stderr)
    def wait(self, timeout):
        assert timeout == 5
        return -15
subprocess.Popen = lambda *args, **kwargs: Running()
clock = iter((0, 180))
time.monotonic = lambda: next(clock)
""", 72, ("server_readiness_deadline", None, None)),
        ("""
class Running:
    def __init__(self):
        self.killed = False
    def poll(self):
        return None
    def terminate(self):
        pass
    def kill(self):
        print('private forced shutdown log', file=sys.stderr)
        self.killed = True
    def wait(self, timeout):
        assert timeout == 5
        if not self.killed:
            raise subprocess.TimeoutExpired('private command', timeout)
        return -9
subprocess.Popen = lambda *args, **kwargs: Running()
clock = iter((0, 180))
time.monotonic = lambda: next(clock)
""", 72, ("server_readiness_deadline", None, None)),
    ],
)
def test_peer_startup_wrapper_retains_bounded_failure_evidence(setup, code, expected):
    prefix = "import subprocess, sys, time\n" + setup
    exited = subprocess.run(
        (sys.executable, "-I", "-c", prefix + _SERVER),
        capture_output=True, timeout=5, check=False,
    )
    assert exited.returncode == code and exited.stdout == b""
    observed = ProcessResult(
        exited.returncode, exited.stdout, exited.stderr.replace(b"\r\n", b"\n"),
        elapsed_s=0, payload_returncode=code,
    )
    failure, errno, child_code = expected
    assert peer_startup_evidence(observed) == {
        "peer_startup_failure": failure, "peer_launch_errno": errno,
        "peer_child_returncode": child_code,
        "peer_abort_diagnostic": None,
    }


@pytest.mark.parametrize(
    "override",
    [
        {"payload_returncode": None},
        {"payload_returncode": 70},
        {"timed_out": True},
        {"stdout": b"unexpected readiness"},
        {"bound_exceeded": "stdout"},
        {"stderr": b"\npi-local-startup:71:-9\nextra"},
        {"stderr": b"\npi-local-startup:71:-999\n"},
        {"stderr": b"\npi-local-startup:70:2\n"},
        {"stderr": b"\npi-local-startup:71:private text\n"},
    ],
)
def test_peer_startup_evidence_requires_owned_exit_and_exact_terminal_marker(override):
    result = ProcessResult(
        71, b"", b"private logs\npi-local-startup:71:-9\n", elapsed_s=0, payload_returncode=71,
    )
    assert peer_startup_evidence(replace(result, **override)) == {
        "peer_startup_failure": None, "peer_launch_errno": None, "peer_child_returncode": None,
        "peer_abort_diagnostic": None,
    }


def test_peer_startup_pins_http_pool_separately_from_inference():
    setup = """
import subprocess
def start(argv, **kwargs):
    assert argv.count('--threads') == argv.count('--threads-http') == 1
    assert argv[argv.index('--threads') + 1] == '2'
    assert argv[argv.index('--threads-http') + 1] == '2'
    raise FileNotFoundError(2, 'test stopped before binary launch')
subprocess.Popen = start
"""
    result = subprocess.run(
        (sys.executable, "-I", "-c", setup + _SERVER),
        capture_output=True, timeout=5, check=False,
    )
    assert result.returncode == 70


@pytest.mark.parametrize(
    ("child_status", "extra", "expected"),
    [
        (-6, b"", "system_error_resource_unavailable"),
        (-9, b"", None),
        (-6, b"private suffix\n", None),
    ],
)
def test_peer_abort_keeps_only_observed_resource_signature(child_status, extra, expected):
    stderr = (
        b"/private/server-path\n"
        b"terminate called after throwing an instance of 'std::system_error'\n"
        b"  what():  Resource temporarily unavailable\n" + extra
        + f"\npi-local-startup:71:{child_status}\n".encode("ascii")
    )
    result = ProcessResult(71, b"", stderr, elapsed_s=0, payload_returncode=71)
    assert peer_startup_evidence(result) == {
        "peer_startup_failure": "server_exited_before_ready",
        "peer_launch_errno": None,
        "peer_child_returncode": child_status,
        "peer_abort_diagnostic": expected,
    }


@pytest.mark.parametrize(
    ("changes", "passed"),
    [
        ({}, True),
        ({"stderr": b""}, False),
        ({"stderr": b"version: 0.8.0-dev (build 12069, commit e6192de0b)"}, False),
        ({"returncode": 127}, False),
        ({"payload_returncode": None}, False),
        ({"timed_out": True}, False),
        ({"bound_exceeded": "stdout"}, False),
    ],
)
def test_loader_probe_requires_pinned_build_and_owned_success(changes, passed):
    result = ProcessResult(
        0, b"", b"version: 0.8.0-dev (build 12069, commit e6192de0a)\n"
        b"built with GNU 11.4.0 for Linux x86_64\n", elapsed_s=0, payload_returncode=0,
    )
    assert loader_evidence(replace(result, **changes))["passed"] is passed


@pytest.mark.parametrize(
    ("name", "reason", "expected_name", "expected_error"),
    [
        (b"libllama-server-impl.so", b"cannot open shared object file: No such file or directory",
         "libllama-server-impl.so", "missing_shared_object"),
        (b"/runner/private/secret.so", b"private diagnostic", None, "shared_object_load_failed"),
        (b"libstdc++.so.6", b"x" * 129, None, None),
    ],
)
def test_loader_receipt_keeps_only_fixed_diagnostics(name, reason, expected_name, expected_error):
    result = ProcessResult(
        127, b"", b"/opt/pi-local/llama-server: error while loading shared libraries: "
        + name + b": " + reason + b"\n", elapsed_s=0, payload_returncode=127,
    )
    assert loader_evidence(result) == {
        "returncode": 127, "payload_returncode": 127, "timed_out": False, "bound_exceeded": False,
        "pinned_version_observed": False, "passed": False,
        "loader_error": expected_error, "loader_soname": expected_name,
    }


@pytest.mark.parametrize(
    ("turn_counts", "expected"),
    [
        pytest.param(None, (None, None, None, None), id="early-failure"),
        pytest.param((None, None), (None, None, None, None), id="missing-rpc-usage"),
        pytest.param((None, (6, 4, 0)), (None, None, None, None), id="partly-missing-rpc-usage"),
        pytest.param(((0, 0, 0), (0, 0, 0)), (0, 0, 2, 2), id="rpc-zero"),
        pytest.param(((3, 2, 0), (3, 2, 0)), (6, 4, 2, 0), id="rpc-positive"),
        pytest.param(((0, 0, 0), (6, 4, 0)), (6, 4, 2, 1), id="rpc-zero-plus-positive"),
        pytest.param(((6, 4, 0), (0, 0, 0)), (6, 4, 2, 1), id="rpc-positive-plus-zero"),
        pytest.param(((0, 0, 5), (0, 0, 5)), (0, 0, 2, 0), id="rpc-cache-only"),
    ],
)
async def test_durable_receipt_labels_rpc_usage(tmp_path, monkeypatch, turn_counts, expected):
    def usage_events(events):
        (final_event,) = (event for event in events if event["type"] == "agent_end")
        assistants = (msg for msg in final_event["messages"] if msg["role"] == "assistant")
        # The fixture shares completed assistant messages across protocol events.
        for message, counts in zip(assistants, turn_counts, strict=True):
            if counts is None:
                del message["usage"]
            else:
                input_tokens, output_tokens, cache_read = counts
                message["usage"] = {
                    "input": input_tokens, "output": output_tokens,
                    "cacheRead": cache_read, "cacheWrite": 0, "totalTokens": sum(counts),
                }
        return events

    async def replay(_launcher, _workspace, _monkeypatch, report):
        if turn_counts is None:
            raise RuntimeError("worker never started")
        decoder = decoded(transform=usage_events)
        assert decoder.outcome(CLEAN).status == "success"
        record_worker_result(report, decoder, CLEAN)

    monkeypatch.setenv("PI_DURABLE_EVIDENCE_DIRECTORY", str(tmp_path))
    monkeypatch.setattr(durable_smoke, "durable_read", replay)
    if turn_counts is None:
        with pytest.raises(RuntimeError, match="worker never started"):
            await durable_smoke.test_one_durable_local_read(None, tmp_path, monkeypatch)
    else:
        await durable_smoke.test_one_durable_local_read(None, tmp_path, monkeypatch)
    receipt = json.loads((tmp_path / "read.json").read_bytes())
    assert receipt["failure_type"] == ("RuntimeError" if turn_counts is None else None)
    assert receipt["worker_joined"] is (None if turn_counts is None else True)
    assert receipt["input_tokens"] is receipt["output_tokens"] is None
    assert receipt["pi_rpc_usage"] == {
        "input_tokens": expected[0],
        "output_tokens": expected[1],
        "assistant_turns": expected[2],
        "all_zero_turns": expected[3],
        "upstream_completeness": "unknown",
    }
