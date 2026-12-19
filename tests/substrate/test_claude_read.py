"""Credential-free persistent READ peers; no vendor code is run or imported."""

from __future__ import annotations

import asyncio
import json
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from constructicon.core.executor import ExecutorFailure, ExecutorSuccess, TaskSpec, Usage
from constructicon.core.identity import digest
from constructicon.substrate.executors import claude_read
from constructicon.substrate.executors.claude_native import (
    ClaudeNativeRecipe,
    ClaudeNativeStoreMount,
    ClaudeNativeVendor,
)
from constructicon.substrate.executors.claude_protocol import ClaudeAuthMode
from constructicon.substrate.executors.linux import (
    DEFAULT_PROCESS_LIMITS,
    ProcessExchangeError,
    ProcessResult,
)
from constructicon.substrate.executors.operator_store import BindingCheck
from tests.substrate._claude_wire import commands_changed, hooks_body, settings_body

SESSION = "00000000-0000-4000-8000-000000000001"
NATIVE_UUID = "00000000-0000-4000-8000-000000000002"


def assert_refusal(outcome, code):
    context = claude_read.parse_refusal_detail(outcome.error.detail)
    assert context is not None
    assert context.code.value == code
    assert claude_read.known_refusal_detail(outcome.error.detail) == outcome.error.detail
    assert len(outcome.error.detail.encode("utf-8")) <= 256
    return context


def wire(value):
    return json.dumps(value, separators=(",", ":")).encode() + b"\n"


def ui_invalidate(**changes):
    return {"type": "system", "subtype": "ui_invalidate", "event": "ui.render",
            "uuid": "opaque", "session_id": "", **changes}


def lifecycle(peer, status="completed", **changes):
    return {"type": "command_lifecycle", "command_uuid": peer.users[0]["uuid"],
            "state": status, "uuid": NATIVE_UUID, "session_id": SESSION, **changes}


def thinking_tokens(peer, **changes):
    # Pinned 2.1.296 bF schema + ir/J producer + headless Rk/turn UUID stamp:
    # both estimates are integers, with no minimum; the turn stamp is optional.
    return {"type": "system", "subtype": "thinking_tokens", "estimated_tokens": 37,
            "estimated_tokens_delta": 5, "uuid": NATIVE_UUID, "session_id": SESSION,
            "user_message_uuid": peer.users[0]["uuid"], **changes}


def api_retry(**changes):
    # Pinned U0 schema (B@208318800), api_error projection (B@224423176),
    # ordinary Rk forwarder (B@233288149), not schema-only speculation.
    return {"type": "system", "subtype": "api_retry", "attempt": 1,
            "max_retries": 2, "retry_delay_ms": 1, "error_status": None,
            "error": "server_error", "uuid": NATIVE_UUID, "session_id": SESSION,
            **changes}


def heartbeat(**changes):
    # Pinned gsr/yWo/nte: 30s timer, original native parent ID and a fresh
    # heartbeat ID, projected independently of includePartialMessages.
    return {"type": "tool_progress", "tool_use_id": "tool-use-id-heartbeat-0",
            "tool_name": "mcp__constructicon_read__read_file",
            "parent_tool_use_id": "tool-use-id", "elapsed_time_seconds": 31,
            "heartbeat": True, "session_id": SESSION, "uuid": NATIVE_UUID, **changes}


def classifier_sideband(kind="post_turn_summary", **changes):
    # Pinned 2.1.296 so/ro schemas B@208312584/B@208312897 and Qi producers
    # B@224148252/B@215553208. These display strings carry no turn authority.
    fields = ({"summarizes_uuid": "", "status_category": "completed",
               "status_detail": "private-summary", "needs_action": "private-action"}
              if kind == "post_turn_summary" else {"detail": "private-progress"})
    return {"type": "system", "subtype": kind, "uuid": NATIVE_UUID,
            "session_id": SESSION, **fields, **changes}


class Peer:
    def __init__(self, *, plan="Claude Pro", callback=True, fragment=8192,
                 defect=None):
        self.plan, self.callback, self.fragment, self.defect = plan, callback, fragment, defect
        self.output = bytearray()
        self.ready = asyncio.Event()
        self.writes = []
        self.closed = False
        self.users = []
        self.handshake = []
        self.post = False
        self.callback_replies = 0
        self.registration = False
        self.reply_text = "file text"
        self.read_path = "README.md"
        self.result_text = "task output"
        self.stdout_read_bytes = 0

    @property
    def stdout_bytes_received(self):
        return self.stdout_read_bytes + len(self.output)

    @property
    def stdout_eof_received(self):
        return self.closed

    def emit(self, value):
        if self.defect == "terminal-session" and value.get("type") == "result":
            value["session_id"] = NATIVE_UUID
        if self.defect == "terminal-uuid" and value.get("type") == "result":
            value["user_message_uuid"] = NATIVE_UUID
        if self.defect == "terminal-error" and value.get("type") == "result":
            value["is_error"] = True
        if self.defect == "terminal-large" and value.get("type") == "result":
            value["result"] = "x" * (claude_read.TEXT_BYTES + 1)
        if self.defect == "post-mode" and self.post and value.get("type") == "control_response":
            body = value["response"]["response"]
            if "account" in body:
                body["account"]["apiProvider"] = "private-other-provider"
        if self.defect == "post-callback" and self.post and value.get("type") == "control_response":
            self.defect = None
            self.mcp("tools/call", identifier="late")
        if self.defect == "wrong-server" and value.get("type") == "control_request":
            value["request"]["server_name"] = "wrong"
        self.output.extend(wire(value))
        self.ready.set()

    def success(self, request_id, body, *, initialize=False):
        response = {"subtype": "success", "request_id": request_id, "response": body}
        if initialize:
            response.update(pending_permission_requests=[], pending_user_dialog_requests=[])
        self.emit({"type": "control_response", "response": response})

    def mcp(self, method, *, identifier=7, arguments=None):
        message = {"jsonrpc": "2.0", "method": method}
        if identifier is not None:
            message["id"] = identifier
        if method == "initialize":
            message["params"] = {"protocolVersion": "2025-11-25", "capabilities": {},
                                 "clientInfo": {"name": "claude-code", "version": "2.1.296"}}
        if method == "tools/call":
            message["params"] = {"name": "read_file",
                                 "arguments": arguments or {"path": self.read_path}}
        self.emit({"type": "control_request", "request_id": "outer-" + method,
                   "request": {"subtype": "mcp_message", "server_name": "constructicon_read",
                               "message": message}})

    def terminal(self):
        self.post = True
        self.emit({"type": "result", "subtype": "success", "is_error": False,
                   "session_id": SESSION, "user_message_uuid": self.users[0]["uuid"],
                   "result": self.result_text, "uuid": NATIVE_UUID,
                   "duration_ms": 1, "duration_api_ms": 1, "num_turns": 1,
                   "stop_reason": "end_turn", "total_cost_usd": 0,
                   "usage": {"input_tokens": 1, "output_tokens": 1},
                   "modelUsage": {"model": {"inputTokens": 1, "outputTokens": 1,
                       "cacheReadInputTokens": 0, "cacheCreationInputTokens": 0,
                       "webSearchRequests": 0, "costUSD": 0, "contextWindow": 200000,
                       "maxOutputTokens": 1000, "canonicalModel": "model",
                       "provider": "firstParty", "costBasis": "list"}},
                   "permission_denials": [], "queued_turn_count": 0,
                   "result_index": 0, "user_message_uuids": [self.users[0]["uuid"]],
                   "safety_stops": 0,
                   "subagent_stats": {"spawned": 0, "requested": {"background": 0,
                                     "foreground": 0, "unset": 0}, "started_in_background": 0,
                                     "max_depth": 0, "spawned_by_subagents": 0, "completed": 0,
                                     "failed": 0, "killed": {"parent": 0, "user": 0, "system": 0},
                                     "refused": {"depth_limit": 0, "concurrency_limit": 0,
                                                 "budget": 0}, "by_type": {}}})

    async def write(self, data):
        self.writes.append(data)
        value = json.loads(data)
        if value["type"] == "user":
            self.users.append(value)
            if self.defect == "user-write":
                raise OSError("private uncertain write")
            self.emit({"type": "system", "subtype": "init", "session_id": SESSION,
                       "model": "model", "tools": ["mcp__constructicon_read__read_file"],
                       "mcp_servers": [{"name": "constructicon_read", "status": "connected"}],
                       "uuid": NATIVE_UUID})
            content = [{"type": "text", "text": "task output"}]
            if self.callback:
                content = [{"type": "tool_use", "id": "tool-use-id",
                            "name": "mcp__constructicon_read__read_file",
                            "input": {"path": self.read_path}}]
            self.emit({"type": "assistant", "session_id": SESSION, "uuid": NATIVE_UUID,
                       "parent_tool_use_id": None,
                       "message": {"role": "assistant", "content": content}})
            if self.callback:
                self.mcp("tools/call", identifier=19)
                if self.defect == "co-buffered-terminal":
                    self.terminal()
            else:
                self.terminal()
            return
        if value["type"] == "control_response":
            response = value["response"]
            message = response["response"]["mcp_response"]
            if response["request_id"] == "outer-initialize":
                assert message["id"] == 7
                self.handshake.append("initialize")
                self.mcp("notifications/initialized", identifier=None)
            elif response["request_id"] == "outer-notifications/initialized":
                assert message["id"] == 0
                self.handshake.append("initialized")
                self.mcp("tools/list", identifier="list-id")
            elif response["request_id"] == "outer-tools/list":
                assert message["id"] == "list-id"
                assert message["result"]["tools"] == [claude_read.READ_TOOL]
                self.handshake.append("list")
            else:
                assert response["request_id"] == "outer-tools/call"
                assert message["id"] == 19
                assert message["result"] == {
                    "content": [{"type": "text", "text": self.reply_text}], "isError": False,
                }
                self.callback_replies += 1
                if self.defect == "callback-write":
                    raise OSError("private response drain")
                if self.defect == "duplicate-callback":
                    self.mcp("tools/call", identifier=19)
                    return
                self.terminal()
            return
        request, identifier = value["request"], value["request_id"]
        subtype = request["subtype"]
        if subtype == "initialize":
            self.registration = "sdkMcpServers" in request
            self.success(identifier, {"account": {"apiProvider": "firstParty",
                                                  "subscriptionType": self.plan,
                                                  "email": "private-account"},
                                      "claude_code_version": "2.1.296", "session_state": "idle"},
                         initialize=True)
            if self.registration:
                self.mcp("initialize")
            if self.registration or self.post:
                self.emit({"type": "system", "subtype": "background_tasks_changed", "tasks": [],
                           "uuid": NATIVE_UUID, "session_id": SESSION})
        elif subtype == "get_settings":
            self.success(identifier, settings_body(model="model", effort="high"))
        elif subtype == "get_hooks_listing":
            self.success(identifier, hooks_body())
        else:
            raise AssertionError(subtype)

    async def read(self, maximum=8192):
        while not self.output and not self.closed:
            self.ready.clear()
            await self.ready.wait()
        size = min(len(self.output), maximum, self.fragment)
        data = bytes(self.output[:size])
        del self.output[:size]
        self.stdout_read_bytes += len(data)
        return data

    async def close_stdin(self):
        self.closed = True
        self.ready.set()


class Launcher:
    claude_recipe = ClaudeNativeRecipe.STREAM_JSON
    limits = replace(DEFAULT_PROCESS_LIMITS, record_bytes=claude_read.RECORD_BYTES)

    def __init__(self, peer=None, *, result=None):
        self.peer = peer or Peer()
        self.result = result or ProcessResult(0, b"private stdout", b"private stderr", .1,
                                             payload_returncode=0)
        self.joined = False
        self.spawned = False
        self.conversation = None

    async def exchange(self, command, **kwargs):
        self.conversation = kwargs["conversation"]
        assert kwargs["workspace"] is None and kwargs["posture"].value == "read"
        try:
            if kwargs.get("native_store") is not None:
                await asyncio.sleep(0)  # The launcher's prerequisite probe may yield.
                checked = kwargs["native_store"].before_spawn()
                if not isinstance(checked, BindingCheck):
                    raise OSError("pre-spawn binding absent")
            self.spawned = True
            await self.conversation(self.peer)
            return self.result
        finally:
            self.joined = True


async def run(launcher, *, worker=None, plan=ClaudeAuthMode.SUBSCRIPTION, timeout=5):
    calls = []

    async def read_file(path, remaining):
        calls.append((path, remaining))
        return "file text"

    outcome = await claude_read.run_read_transaction(
        launcher, ("fixed-nonvendor-peer",), TaskSpec(instruction="read the file"),
        mode=plan, model="model", effort="high", worker=worker or read_file,
        guard_fds=(), timeout_s=timeout,
    )
    return outcome, calls


async def test_normal_init_sdk_server_source_metadata_preserves_one_read():
    class SdkSourcePeer(Peer):
        def emit(self, value):
            if value.get("type") == "system" and value.get("subtype") == "init":
                value["mcp_servers"][0]["source"] = "sdk"
            super().emit(value)

    launcher = Launcher(SdkSourcePeer())
    outcome, calls = await run(launcher)
    assert [json.loads(raw)["request"]["sdkMcpServers"] for raw in launcher.peer.writes
            if "sdkMcpServers" in json.loads(raw).get("request", {})] == [[claude_read.SERVER]]
    assert launcher.peer.handshake == ["initialize", "initialized", "list"]
    assert len(launcher.peer.users) == 1 and launcher.joined
    assert isinstance(outcome, ExecutorSuccess), {
        "outcome": outcome.status, "worker_calls": len(calls),
        "callback_replies": launcher.peer.callback_replies,
    }
    assert len(calls) == launcher.peer.callback_replies == 1


@pytest.mark.parametrize("fragment", [1, 8192])
async def test_classifier_sidebands_preserve_complete_read_and_delayed_idle_clear(fragment):
    emitted = []

    class ClassifierPeer(Peer):
        def emit(self, value):
            # A queued classifier emission can precede any receive, including
            # the first authoritative background snapshot and post-result checks.
            for kind in ("task_summary", "post_turn_summary"):
                session = SESSION if self.registration or self.users else "private-display-session"
                frame = classifier_sideband(kind, session_id=session)
                emitted.append(kind)
                super().emit(frame)
            super().emit(value)

        async def close_stdin(self):
            await asyncio.sleep(0)
            super().emit(classifier_sideband())
            super().emit(classifier_sideband("task_summary", detail=None))
            emitted.append("idle-clear")
            await super().close_stdin()

    launcher = Launcher(ClassifierPeer(fragment=fragment))
    worker_done = False

    async def worker(path, remaining):
        nonlocal worker_done
        for _ in range(claude_read.UI_RECORDS + 1):
            launcher.peer.emit(classifier_sideband("task_summary"))
        await asyncio.sleep(0)
        worker_done = True
        return "file text"

    outcome, _ = await run(launcher, worker=worker)
    assert isinstance(outcome, ExecutorSuccess), outcome
    assert worker_done and launcher.joined and launcher.peer.closed
    assert launcher.peer.callback_replies == 1 and len(launcher.peer.users) == 1
    assert emitted.count("task_summary") > claude_read.UI_RECORDS and "idle-clear" in emitted
    assert launcher.conversation._ui_records == 0
    assert outcome.raw_reply == "task output"
    assert outcome.usage == Usage(input_tokens=1, output_tokens=1)
    assert outcome.rate_limit is None and "private-" not in outcome.model_dump_json()
    assert b"private-" not in b"".join(launcher.peer.writes)


@pytest.mark.parametrize("kind", ["post_turn_summary", "task_summary"])
@pytest.mark.parametrize("damage", ["extra", "negative-extra", "missing", "type", "uuid",
                                    "session", "null"])
async def test_classifier_sideband_shape_and_session_refuse(kind, damage):
    class Damaged(Peer):
        def terminal(self):
            frame = classifier_sideband(kind)
            field = "status_detail" if kind == "post_turn_summary" else "detail"
            if damage == "extra":
                frame["unexpected"] = "private-field"
            elif damage == "negative-extra":
                frame["prevent_continuation"] = True
            elif damage == "missing":
                del frame[field]
            elif damage == "type":
                frame[field] = {"private-field": "value"}
            elif damage == "uuid":
                frame["uuid"] = "opaque"
            elif damage == "session":
                frame["session_id"] = NATIVE_UUID
            else:
                # detail null is lawful; every other field stays a scalar string.
                frame["needs_action" if kind == "post_turn_summary" else "session_id"] = None
            super().emit(frame)
            super().terminal()

    launcher = Launcher(Damaged())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure) and launcher.joined and len(calls) == 1
    context = assert_refusal(outcome, "system-other")
    assert context.family.value == "system-" + kind.replace("_", "-")
    assert context.phase is claude_read.ClaudeReadReceivePhase.BODY_AFTER_CALLBACK
    assert context.terminal_result_accepted is False
    assert context.predicate.value == ("correlation" if damage == "session" else "shape")
    assert "private-" not in outcome.model_dump_json()


@pytest.mark.parametrize("field", ["summarizes_uuid", "status_category", "status_detail",
                                   "needs_action"])
async def test_post_turn_summary_display_fields_are_exact_strings(field):
    class Damaged(Peer):
        def terminal(self):
            super().emit(classifier_sideband(**{field: None}))
            super().terminal()

    outcome, _ = await run(Launcher(Damaged()))
    assert isinstance(outcome, ExecutorFailure)
    assert assert_refusal(outcome, "system-other").predicate.value == "shape"


@pytest.mark.parametrize("kind", ["post_turn_summary", "task_summary"])
@pytest.mark.parametrize("over_bound", [False, True])
async def test_classifier_summary_retains_existing_complete_record_ceiling(kind, over_bound):
    class Bounded(Peer):
        def terminal(self):
            field = "status_detail" if kind == "post_turn_summary" else "detail"
            # This lawful display field is larger than task output's TEXT_BYTES;
            # only the enclosing RECORD_BYTES bound applies to these observations.
            size = claude_read.RECORD_BYTES if over_bound else claude_read.RECORD_BYTES - 400
            super().emit(classifier_sideband(kind, **{field: "x" * size}))
            super().terminal()

    launcher = Launcher(Bounded())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure if over_bound else ExecutorSuccess)
    assert len(calls) == launcher.peer.callback_replies == 1 and launcher.joined
    assert outcome.raw_reply == (None if over_bound else "task output")


@pytest.mark.parametrize("limit", ["cumulative", "deadline"])
async def test_classifier_observations_do_not_renew_or_escape_stream_bounds(limit):
    class Limited(Peer):
        def terminal(self):
            for _ in range(40 if limit == "cumulative" else 1):
                size = claude_read.TEXT_BYTES if limit == "cumulative" else 512
                super().emit(classifier_sideband("task_summary", detail="x" * size))
            if limit == "cumulative":
                super().terminal()
            # Summary alone never settles the turn; silence spends the deadline.

    launcher = Launcher(Limited())
    if limit == "cumulative":
        launcher.limits = replace(launcher.limits, stdout_bytes=claude_read.task_output_bytes(
            ClaudeNativeRecipe.STREAM_JSON))
    outcome, calls = await run(launcher, timeout=.05 if limit == "deadline" else 5)
    assert isinstance(outcome, ExecutorFailure) and launcher.joined
    assert len(calls) == launcher.peer.callback_replies == 1
    assert outcome.raw_reply is None and not launcher.conversation._terminal_result_accepted
    if limit == "deadline":
        assert outcome.error.kind == "timeout"
    else:
        assert assert_refusal(outcome, "stream-bound")


@pytest.mark.parametrize("kind", ["post_turn_summary", "task_summary"])
@pytest.mark.parametrize("missing", ["startup", "terminal"])
async def test_classifier_summary_cannot_replace_required_evidence(kind, missing):
    class Missing(Peer):
        def emit(self, value):
            if ((missing == "startup" and value.get("subtype") == "background_tasks_changed")
                    or (missing == "terminal" and value.get("type") == "result")):
                super().emit(classifier_sideband(kind))
                self.closed = True
                self.ready.set()
                return
            super().emit(value)

    launcher = Launcher(Missing())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure) and launcher.joined
    assert launcher.peer.callback_replies == (0 if missing == "startup" else 1)
    assert len(calls) == (0 if missing == "startup" else 1)
    assert not launcher.conversation._terminal_result_accepted


@pytest.mark.parametrize("ending", ["terminal", "negative", "eof", "cancel"])
async def test_classifier_summary_before_worker_obstruction_cannot_release_reply(ending):
    launcher = Launcher()
    worker_joined = False

    async def worker(path, remaining):
        nonlocal worker_joined
        try:
            launcher.peer.emit(classifier_sideband())
            launcher.peer.emit(classifier_sideband("task_summary", detail=None))
            if ending == "terminal":
                launcher.peer.terminal()
            elif ending == "negative":
                launcher.peer.emit(lifecycle(launcher.peer, "cancelled"))
            elif ending == "cancel":
                asyncio.current_task().cancel()
            else:
                launcher.peer.closed = True
                launcher.peer.ready.set()
                await asyncio.Event().wait()  # Let the reader affirm EOF after the summaries.
            # Reader and worker may both finish at this await; read must win.
            await asyncio.sleep(0)
            return "file text"
        finally:
            worker_joined = True

    if ending == "cancel":
        with pytest.raises(asyncio.CancelledError):
            await run(launcher, worker=worker)
        assert worker_joined and launcher.joined and launcher.peer.callback_replies == 0
        return
    outcome, _ = await run(launcher, worker=worker)
    assert isinstance(outcome, ExecutorFailure) and worker_joined and launcher.joined
    assert launcher.peer.callback_replies == 0
    assert not launcher.conversation._terminal_result_accepted
    context = claude_read.parse_refusal_detail(outcome.error.detail)
    assert context is not None
    assert context.code.value == {"terminal": "barrier-result", "negative": "command-terminated",
                                  "eof": "stream-end"}[ending]


async def test_thinking_progress_is_private_inert_across_body_worker_control_and_tail():
    class ThinkingPeer(Peer):
        def emit(self, value):
            if self.users:
                progress = thinking_tokens(self)
                # The source permits an absent correlation stamp as well.
                if value.get("type") == "assistant":
                    del progress["user_message_uuid"]
                super().emit(progress)
            super().emit(value)

        async def close_stdin(self):
            self.emit(thinking_tokens(self))
            await super().close_stdin()

    launcher = Launcher(ThinkingPeer())
    worker_done = False

    async def worker(path, remaining):
        nonlocal worker_done
        for _ in range(claude_read.UI_RECORDS + 1):
            launcher.peer.emit(thinking_tokens(launcher.peer))
        await asyncio.sleep(0)
        worker_done = True
        return "file text"

    outcome, _ = await run(launcher, worker=worker)
    assert isinstance(outcome, ExecutorSuccess), outcome
    assert worker_done and launcher.joined and launcher.peer.closed
    assert launcher.peer.callback_replies == 1 and len(launcher.peer.users) == 1
    assert outcome.usage == Usage(input_tokens=1, output_tokens=1)
    assert outcome.raw_reply == "task output" and outcome.rate_limit is None
    assert launcher.conversation._ui_records == 0
    assert "thinking_tokens" not in outcome.model_dump_json()
    assert b"thinking_tokens" not in b"".join(launcher.peer.writes)


@pytest.mark.parametrize("changes", [
    {"estimated_tokens": True}, {"estimated_tokens_delta": False},
    {"estimated_tokens": 1.0}, {"estimated_tokens_delta": None},
    {"session_id": NATIVE_UUID}, {"user_message_uuid": NATIVE_UUID},
    {"uuid": "private-canary"}, {"private-canary": "private-canary"},
])
async def test_thinking_progress_exact_shape_and_correlation_refuse(changes):
    class InvalidPeer(Peer):
        def emit(self, value):
            if value.get("type") == "system" and value.get("subtype") == "init":
                super().emit(thinking_tokens(self, **changes))
            super().emit(value)

    launcher = Launcher(InvalidPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure) and calls == []
    assert outcome.usage is None and launcher.peer.callback_replies == 0 and launcher.joined
    assert_refusal(outcome, "thinking-tokens")
    assert "private-canary" not in outcome.model_dump_json()


@pytest.mark.parametrize("obstruction", ["callback", "result", "partial", "eof", "completed"])
async def test_thinking_progress_cannot_hide_worker_obstructions(obstruction):
    launcher = Launcher()
    worker_joined = False

    async def worker(path, remaining):
        nonlocal worker_joined
        launcher.peer.emit(thinking_tokens(launcher.peer))
        if obstruction == "callback":
            launcher.peer.mcp("tools/call", identifier=23)
        elif obstruction == "result":
            launcher.peer.terminal()
        elif obstruction == "partial":
            launcher.peer.output.extend(b'{"type":')
            launcher.peer.closed = True
            launcher.peer.ready.set()
        elif obstruction == "eof":
            launcher.peer.closed = True
            launcher.peer.ready.set()
        else:
            launcher.peer.emit(lifecycle(launcher.peer))
        try:
            if obstruction == "eof":
                await asyncio.Event().wait()  # Let the next read affirm EOF after progress.
            await asyncio.sleep(0)
            return "file text"
        finally:
            worker_joined = True

    outcome, _ = await asyncio.wait_for(run(launcher, worker=worker), 1)
    assert isinstance(outcome, ExecutorFailure)
    assert worker_joined and launcher.joined and launcher.peer.callback_replies == 0
    assert outcome.usage is None


def test_thinking_progress_requires_dispatch_and_never_mutates_metadata():
    transaction = claude_read.ClaudeReadTransaction(
        TaskSpec(instruction="read"), mode=ClaudeAuthMode.SUBSCRIPTION,
        model="model", effort="high",
        worker=None, input_limit=1000, output_limit=1000, deadline=100,
    )
    transaction._startup_session = SESSION
    record = {"type": "system", "subtype": "thinking_tokens", "estimated_tokens": -1,
              "estimated_tokens_delta": -1, "uuid": NATIVE_UUID, "session_id": SESSION}
    before = dict(record)
    with pytest.raises(claude_read._Refused):
        transaction._thinking_tokens(record)
    transaction._state = "dispatched"
    assert transaction._thinking_tokens(record)
    assert record == before and transaction._usage is None
    assert transaction._calls == 0 and transaction._command_completed is False
    assert transaction._ui_records == 0 and transaction._session is None


@pytest.mark.parametrize("kind", [
    "thinking-complete", "thinking-split", "assistant-before", "assistant-delayed",
])
async def test_source_backed_records_during_pending_worker_preserve_turn(kind):
    class PendingWorkerPeer(Peer):
        def __init__(self):
            super().__init__()
            self.worker_release = asyncio.Event()
            self.armed = False
            self.frame_delivered = False
            self.remainder = b''
            self.initial_assistant = None
            self.worker_started = False
            self.worker_joined = False
            self.worker_returned = False

        def text_row(self):
            assert self.initial_assistant is not None
            # Pinned native block_stop assembler B@218457799 produces
            # one closed block per assistant row; nte B@223470500 projects it.
            row = {**self.initial_assistant,
                'uuid': '00000000-0000-4000-8000-000000000003',
                'timestamp': '2026-10-28T00:00:00.002Z',
                'message': {**self.initial_assistant['message'],
                    'content': [{'type': 'text', 'text': 'Reading the requested file.'}]}}
            # Headless wrapper stamps only the first top-level assistant row.
            row.pop('user_message_uuid', None)
            return row

        def emit(self, value):
            if value.get('type') == 'assistant':
                value['message'].update(id='msg_fixed_source_fixture', type='message',
                    model='model', stop_reason=None, stop_sequence=None,
                    usage={'input_tokens': 1, 'output_tokens': 1})
                value['timestamp'] = '2026-10-28T00:00:00.001Z'
                value['request_id'] = 'req_fixed_source_fixture'
                value['user_message_uuid'] = self.users[0]['uuid']
                self.initial_assistant = value
                super().emit(value)
                if kind == 'assistant-before':
                    super().emit(self.text_row())
                return
            super().emit(value)

        def send_during_worker(self):
            assert self.worker_started and not self.worker_returned
            assert not self.output  # No pre-callback terminal or other native frame.
            # The original tool-use assistant always precedes dispatch. The
            # second row is a later text block from the SAME API message.
            frame = self.text_row() if kind == 'assistant-delayed' else thinking_tokens(self)
            raw = wire(frame)
            self.armed = True
            if kind == 'thinking-split':
                self.remainder = raw[17:]
                raw = raw[:17]
            self.output.extend(raw)
            self.ready.set()

        async def read(self, maximum=8192):
            if self.armed and self.frame_delivered:
                if self.remainder:
                    self.output.extend(self.remainder)
                    self.remainder = b''
                    self.ready.set()
                self.worker_release.set()
            raw = await super().read(maximum)
            if self.armed:
                self.frame_delivered = True
            return raw

    peer = PendingWorkerPeer()
    launcher = Launcher(peer)
    async def worker(path, remaining):
        assert path == 'README.md'
        peer.worker_started = True
        peer.send_during_worker()
        try:
            # The worker remains suspended across a native read, as the real
            # worker does across closure/thread/process/drain/release awaits.
            await peer.worker_release.wait()
            peer.worker_returned = True
            return 'file text'
        finally:
            peer.worker_joined = True

    outcome, _ = await asyncio.wait_for(run(launcher, worker=worker), 1)
    assert peer.worker_started and peer.worker_joined and launcher.joined
    assert isinstance(outcome, ExecutorSuccess), outcome
    assert peer.worker_returned and peer.callback_replies == 1
    assert outcome.usage == Usage(input_tokens=1, output_tokens=1)
    assert outcome.raw_reply == "task output"


@pytest.mark.parametrize("changes", [
    {"session_id": NATIVE_UUID}, {"user_message_uuid": NATIVE_UUID},
    {"parent_tool_use_id": "nested"}, {"message": {"role": "user"}},
    {"error": "private-canary"},
])
async def test_assistant_during_worker_reuses_body_message_validation(changes):
    peer = Peer()
    launcher = Launcher(peer)
    joined = False

    async def worker(path, remaining):
        nonlocal joined
        peer.emit({"type": "assistant", "session_id": SESSION, "uuid": NATIVE_UUID,
                   "parent_tool_use_id": None, "message": {"role": "assistant",
                   "content": [{"type": "text", "text": "Reading."}]}, **changes})
        try:
            await asyncio.sleep(0)
            return "file text"
        finally:
            joined = True

    outcome, _ = await asyncio.wait_for(run(launcher, worker=worker), 1)
    assert isinstance(outcome, ExecutorFailure)
    assert_refusal(outcome, "message")
    assert peer.callback_replies == 0 and joined and launcher.joined
    assert "private-canary" not in outcome.model_dump_json()


async def test_native_heartbeat_is_private_inert_during_worker_and_before_result():
    class HeartbeatPeer(Peer):
        def terminal(self):
            self.emit(heartbeat())
            super().terminal()

    peer = HeartbeatPeer()
    launcher = Launcher(peer)
    emitted = heartbeat()
    original = dict(emitted)

    async def worker(path, remaining):
        peer.emit(emitted)
        await asyncio.sleep(0)
        return "file text"

    outcome, _ = await run(launcher, worker=worker)
    assert isinstance(outcome, ExecutorSuccess), outcome
    assert peer.callback_replies == 1 and launcher.joined and emitted == original
    assert outcome.usage == Usage(input_tokens=1, output_tokens=1)
    assert launcher.conversation._ui_records == 0
    assert "tool_progress" not in outcome.model_dump_json()
    assert b"tool_progress" not in b"".join(peer.writes)


@pytest.mark.parametrize("changes", [
    {"session_id": NATIVE_UUID}, {"tool_name": "other"}, {"parent_tool_use_id": None},
    {"elapsed_time_seconds": True}, {"elapsed_time_seconds": 1.0}, {"heartbeat": False},
    {"task_id": "unapproved-extension"},
])
async def test_heartbeat_closed_shape_and_correlation_refuse_during_worker(changes):
    peer = Peer()
    launcher = Launcher(peer)
    joined = False

    async def worker(path, remaining):
        nonlocal joined
        peer.emit(heartbeat(**changes))
        try:
            await asyncio.sleep(0)
            return "file text"
        finally:
            joined = True

    outcome, _ = await asyncio.wait_for(run(launcher, worker=worker), 1)
    assert isinstance(outcome, ExecutorFailure) and joined and launcher.joined
    assert peer.callback_replies == 0 and outcome.usage is None


@pytest.mark.parametrize("status", ["allowed", "allowed_warning", "rejected", "wrong-session"])
async def test_session_rate_events_during_worker_use_existing_validation(status):
    class RatePeer(Peer):
        def __init__(self):
            super().__init__()
            self.injected = self.delivered = False
            self.finish_worker = asyncio.Event()

        async def read(self, maximum=8192):
            if self.delivered:
                self.finish_worker.set()
            raw = await super().read(maximum)
            if self.injected:
                self.delivered = True
            return raw

    peer = RatePeer()
    launcher = Launcher(peer)
    joined = returned = False

    async def worker(path, remaining):
        nonlocal joined, returned
        # Pinned qS stdio subscription enqueues session-wide cqo rate frames
        # independently of whether an MCP callback is waiting for its result.
        peer.injected = True
        peer.emit({"type": "rate_limit_event", "uuid": NATIVE_UUID,
                   "session_id": NATIVE_UUID if status == "wrong-session" else SESSION,
                   "rate_limit_info": {"status": "allowed" if status == "wrong-session" else status,
                                       "isUsingOverage": False}})
        try:
            await peer.finish_worker.wait()
            returned = True
            return "file text"
        finally:
            joined = True

    outcome, _ = await asyncio.wait_for(run(launcher, worker=worker), 1)
    assert joined and launcher.joined
    if status in ("allowed", "allowed_warning"):
        assert isinstance(outcome, ExecutorSuccess), outcome
        assert returned and peer.callback_replies == 1
        assert outcome.usage == Usage(input_tokens=1, output_tokens=1)
    else:
        assert isinstance(outcome, ExecutorFailure) and not returned
        assert peer.callback_replies == 0 and outcome.usage is None
        code = "rate-limit" if status == "wrong-session" else "rate-limit-rejected"
        assert_refusal(outcome, f"{code}")
    if status == "wrong-session":
        assert outcome.rate_limit is None
    else:
        assert outcome.rate_limit is not None
        assert outcome.rate_limit.detail == {"status": status}
        assert outcome.rate_limit.is_using_overage is False


@pytest.mark.parametrize(("position", "status"), [
    ("control", "allowed"), ("snapshot", "allowed_warning"), ("quiet", "allowed"),
    ("tail", "allowed_warning"), ("tail", "rejected"),
])
async def test_session_rate_events_remain_classified_after_result(position, status):
    class PostResultRatePeer(Peer):
        inserted = False

        def rate(self):
            return {"type": "rate_limit_event", "uuid": NATIVE_UUID, "session_id": SESSION,
                    "rate_limit_info": {"status": status, "isUsingOverage": False}}

        def emit(self, value):
            if self.post and not self.inserted:
                match = ((position == "control" and value.get("type") == "control_response")
                         or (position in ("snapshot", "quiet")
                             and value.get("subtype") == "background_tasks_changed"))
                if match:
                    self.inserted = True
                    if position == "quiet":
                        super().emit(value)
                        super().emit(self.rate())
                        return
                    super().emit(self.rate())
            super().emit(value)

        async def close_stdin(self):
            if position == "tail":
                self.inserted = True
                self.emit(self.rate())
            await super().close_stdin()

    launcher = Launcher(PostResultRatePeer())
    outcome, calls = await run(launcher)
    assert launcher.peer.inserted and launcher.joined
    assert len(calls) == launcher.peer.callback_replies == 1
    assert isinstance(outcome, ExecutorFailure if status == "rejected" else ExecutorSuccess)
    if status == "rejected":
        assert_refusal(outcome, "rate-limit-rejected")
        assert outcome.raw_reply is None
    else:
        assert outcome.raw_reply == "task output"
    assert outcome.usage == Usage(input_tokens=1, output_tokens=1)
    assert outcome.rate_limit is not None and outcome.rate_limit.detail == {"status": status}
    assert outcome.rate_limit.is_using_overage is False


async def test_session_rate_event_without_known_session_still_refuses_startup():
    class EarlyRatePeer(Peer):
        def emit(self, value):
            if value.get("type") == "control_response":
                super().emit({"type": "rate_limit_event", "uuid": NATIVE_UUID,
                              "session_id": SESSION, "rate_limit_info": {"status": "allowed"}})
            super().emit(value)

    launcher = Launcher(EarlyRatePeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure) and calls == [] and launcher.joined
    assert launcher.peer.users == [] and launcher.peer.callback_replies == 0
    assert outcome.rate_limit is None


class PartialBarrierPeer(Peer):
    """Hold a real pending native read after delivering a known frame prefix."""

    def __init__(self, *, before_worker=False):
        super().__init__()
        self.before_worker = before_worker
        self.prefix_sent = self.prefix_delivered = False
        self.read_blocked = asyncio.Event()
        self.release_read = asyncio.Event()
        self.read_joined = False
        self.suffix = b""

    def prefix(self):
        raw = wire(thinking_tokens(self))
        self.suffix = raw[17:]
        self.output.extend(raw[:17])
        self.prefix_sent = True
        self.ready.set()

    def mcp(self, method, **kwargs):
        super().mcp(method, **kwargs)
        if self.before_worker and method == "tools/call":
            self.prefix()

    async def read(self, maximum=8192):
        if self.prefix_delivered:
            self.read_blocked.set()
            try:
                await self.release_read.wait()
            finally:
                self.read_joined = True
        raw = await super().read(maximum)
        if self.prefix_sent:
            self.prefix_delivered = True
        return raw

    def finish(self, suffix=None):
        self.output.extend(self.suffix if suffix is None else suffix)
        self.ready.set()
        self.release_read.set()


@pytest.mark.parametrize("phase", ["before-worker", "active-worker", "finished-worker"])
async def test_observed_partial_frame_holds_worker_authority_and_private_result(phase):
    peer = PartialBarrierPeer(before_worker=phase == "before-worker")
    launcher = Launcher(peer)
    started = asyncio.Event()
    finish_worker = asyncio.Event()
    returned = asyncio.Event()
    joined = False

    async def worker(path, remaining):
        nonlocal joined
        started.set()
        if phase != "before-worker":
            peer.prefix()
        try:
            await finish_worker.wait()
            returned.set()
            return "file text"
        finally:
            joined = True

    running = asyncio.create_task(run(launcher, worker=worker))
    try:
        await asyncio.wait_for(peer.read_blocked.wait(), 1)
        if phase == "finished-worker":
            finish_worker.set()
            await asyncio.wait_for(returned.wait(), 1)
        assert started.is_set() is (phase != "before-worker")
        assert launcher.peer.callback_replies == 0 and not running.done()
        assert launcher.conversation._calls_completed == 0
        peer.finish()
        finish_worker.set()
        outcome, _ = await asyncio.wait_for(running, 1)
        assert isinstance(outcome, ExecutorSuccess), outcome
        assert started.is_set() and returned.is_set() and joined and peer.read_joined
        assert launcher.peer.callback_replies == 1 and launcher.joined
    finally:
        if not running.done():
            running.cancel()
        with suppress(asyncio.CancelledError):
            await running


@pytest.mark.parametrize("phase", ["before-worker", "active-worker", "finished-worker"])
@pytest.mark.parametrize("fault", [
    "cancel", "eof", "terminal", "malformed", "completed", "second-call", "user",
    "deadline", "record-bound", "stream-bound",
])
async def test_partial_barrier_refuses_damage_and_joins_reader_and_worker(phase, fault):
    peer = PartialBarrierPeer(before_worker=phase == "before-worker")
    launcher = Launcher(peer)
    finish_worker = asyncio.Event()
    returned = asyncio.Event()
    worker_joined = False
    started = False

    async def worker(path, remaining):
        nonlocal started, worker_joined
        started = True
        if phase != "before-worker":
            peer.prefix()
        try:
            await finish_worker.wait()
            returned.set()
            return "file text"
        finally:
            worker_joined = True

    running = asyncio.create_task(run(launcher, worker=worker))
    try:
        await asyncio.wait_for(peer.read_blocked.wait(), 1)
        if phase == "finished-worker":
            finish_worker.set()
            await asyncio.wait_for(returned.wait(), 1)
        assert not running.done() and peer.callback_replies == 0
        if fault == "cancel":
            running.cancel()
            with pytest.raises(asyncio.CancelledError):
                await running
        else:
            if fault == "eof":
                peer.closed = True
                peer.finish(b"")
            elif fault == "malformed":
                peer.finish(b"invalid\n")
            elif fault == "record-bound":
                peer.finish(b"x" * claude_read.RECORD_BYTES)
            elif fault == "stream-bound":
                launcher.conversation._output_limit = launcher.conversation._output_bytes + 1
                peer.finish()
            elif fault == "deadline":
                launcher.conversation._deadline = asyncio.get_running_loop().time()
                peer.finish()
            else:
                # A legal prefix never hides the complete forbidden frame after it.
                peer.finish()
                if fault == "terminal":
                    peer.terminal()
                elif fault == "completed":
                    peer.emit(lifecycle(peer))
                elif fault == "user":
                    peer.emit({"type": "user", "session_id": SESSION, "uuid": NATIVE_UUID,
                               "parent_tool_use_id": None, "message": {"role": "user",
                               "content": [{"type": "tool_result", "tool_use_id": "tool-use-id",
                                            "content": "unearned result"}]}})
                else:
                    peer.mcp("tools/call", identifier=23)
            outcome, _ = await asyncio.wait_for(running, 1)
            assert isinstance(outcome, ExecutorFailure)
        assert started is (phase != "before-worker")
        assert worker_joined is started and peer.read_joined and launcher.joined
        assert peer.callback_replies == 0
    finally:
        if not running.done():
            running.cancel()
        with suppress(asyncio.CancelledError):
            await running


@pytest.mark.parametrize("cleanup_error", [False, True])
async def test_next_retains_and_joins_native_reader_on_cancellation(cleanup_error):
    entered = asyncio.Event()
    released = asyncio.Event()
    reader = None

    class BlockedPeer(Peer):
        async def read(self, maximum=8192):
            nonlocal reader
            reader = asyncio.current_task()
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                released.set()
                if cleanup_error:
                    raise OSError("private read cleanup failure")

    launcher = Launcher(BlockedPeer())
    running = asyncio.create_task(run(launcher))
    await asyncio.wait_for(entered.wait(), 1)
    running.cancel()
    try:
        with pytest.raises(asyncio.CancelledError):
            await running
        assert released.is_set() and launcher.joined
        assert launcher.conversation._pending is None
    finally:
        # Also join a deliberately orphaned reader when this test kills the
        # ownership mutant; a failing assertion must not leave work behind.
        if reader is not None and not reader.done():
            reader.cancel()
            with suppress(asyncio.CancelledError, OSError):
                await reader


async def test_native_queued_started_lifecycle_preserves_one_exact_read():
    class LifecyclePeer(Peer):
        def emit(self, value):
            if value.get("type") == "system" and value.get("subtype") == "init":
                for state, identifier in (
                    ("queued", NATIVE_UUID),
                    ("started", "00000000-0000-4000-8000-000000000003"),
                ):
                    super().emit({
                        "type": "command_lifecycle", "command_uuid": self.users[0]["uuid"],
                        "state": state, "uuid": identifier, "session_id": SESSION,
                    })
            super().emit(value)

    launcher = Launcher(LifecyclePeer())
    outcome, calls = await run(launcher)
    assert launcher.joined and len(launcher.peer.users) == 1
    assert launcher.peer.handshake == ["initialize", "initialized", "list"]
    assert isinstance(outcome, ExecutorSuccess), {
        "outcome": outcome.status,
        "refusal": outcome.error.detail if isinstance(outcome, ExecutorFailure) else None,
        "worker_calls": len(calls), "callback_replies": launcher.peer.callback_replies,
    }
    assert [path for path, _remaining in calls] == ["README.md"]
    assert launcher.peer.callback_replies == 1


async def test_completed_after_callback_reply_survives_control_quiet_and_tail():
    class CompletionPeer(Peer):
        def emit(self, value):
            if self.callback_replies:
                super().emit(lifecycle(self))
                # Repetitions and informational events have no ordering authority.
                super().emit(lifecycle(self, "queued"))
            super().emit(value)

        async def close_stdin(self):
            self.emit(lifecycle(self))
            await super().close_stdin()

    launcher = Launcher(CompletionPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorSuccess)
    assert len(calls) == launcher.peer.callback_replies == 1 and launcher.joined


async def test_zero_call_completed_still_needs_a_correlated_result():
    class CompletionPeer(Peer):
        def terminal(self):
            self.emit(lifecycle(self))
            super().terminal()

    launcher = Launcher(CompletionPeer(callback=False))
    outcome, calls = await run(launcher)
    # Framing permits zero callbacks; the provider independently enforces its callback proof.
    assert isinstance(outcome, ExecutorSuccess) and calls == []
    assert launcher.peer.callback_replies == 0
    failed, _ = await run(Launcher(CompletionPeer(callback=False, defect="terminal-session")))
    assert isinstance(failed, ExecutorFailure)


@pytest.mark.parametrize("position", ["before-call", "co-buffered"])
async def test_completed_cannot_authorize_a_new_or_buffered_callback(position):
    class CompletionPeer(Peer):
        def mcp(self, method, **kwargs):
            if method == "tools/call" and position == "before-call":
                self.emit(lifecycle(self))
            super().mcp(method, **kwargs)
            if method == "tools/call" and position == "co-buffered":
                self.emit(lifecycle(self))

    launcher = Launcher(CompletionPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    assert_refusal(outcome, "command-lifecycle")
    assert calls == [] and launcher.peer.callback_replies == 0 and launcher.joined


async def test_quiet_barrier_refuses_completion_before_any_callback_response():
    async def worker(path, remaining):
        raise AssertionError("a quiet barrier has no worker authority")

    transaction = claude_read.ClaudeReadTransaction(
        TaskSpec(instruction="read the file"), mode=ClaudeAuthMode.SUBSCRIPTION,
        model="model", effort="high", worker=worker, input_limit=8192,
        output_limit=512 * 1024, deadline=asyncio.get_running_loop().time() + 5,
    )
    transaction._state = "dispatched"
    transaction._session = SESSION
    peer = Peer()
    peer.users = [{"uuid": transaction._user_uuid}]
    transaction._records = [wire(lifecycle(peer))]
    refused = None
    try:
        await transaction._quiet()
    except claude_read._Refused as error:
        refused = error.code
    assert refused is claude_read.ClaudeReadRefusalCode.LIFECYCLE
    assert transaction._command_completed and transaction._calls_completed == 0


@pytest.mark.parametrize("state", ["completed", "cancelled", "discarded", "refused"])
@pytest.mark.parametrize("simultaneous", [False, True])
async def test_terminal_lifecycle_during_worker_cancels_and_joins(state, simultaneous):
    launcher = Launcher()
    joined = False

    async def worker(path, remaining):
        nonlocal joined
        launcher.peer.emit(lifecycle(launcher.peer, state))
        try:
            if simultaneous:
                await asyncio.sleep(0)
                return "file text"
            await asyncio.Event().wait()
        finally:
            joined = True

    outcome, _ = await asyncio.wait_for(run(launcher, worker=worker), 1)
    assert isinstance(outcome, ExecutorFailure) and joined and launcher.joined
    code = (claude_read.ClaudeReadRefusalCode.LIFECYCLE if state == "completed"
            else claude_read.ClaudeReadRefusalCode.LIFECYCLE_TERMINATED)
    context = assert_refusal(outcome, code.value)
    assert context.predicate.value == ("guard" if state == "completed" else "explicit-negative")
    assert launcher.peer.callback_replies == 0


@pytest.mark.parametrize("state", ["cancelled", "discarded", "refused"])
async def test_negative_lifecycle_in_body_cannot_authorize_a_callback(state):
    class TerminatedPeer(Peer):
        def emit(self, value):
            if value.get("type") == "system" and value.get("subtype") == "init":
                super().emit(lifecycle(self, state))
            super().emit(value)

    launcher = Launcher(TerminatedPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    assert_refusal(outcome, "command-terminated")
    assert calls == [] and launcher.peer.callback_replies == 0 and launcher.joined


@pytest.mark.parametrize("changes", [
    {"command_uuid": NATIVE_UUID}, {"session_id": NATIVE_UUID}, {"uuid": "private-canary"},
    {"state": "private-canary"}, {"state": []}, {"private-canary": "private-canary"},
])
async def test_lifecycle_exact_shape_and_correlation_refuse_without_private_values(changes):
    class InvalidPeer(Peer):
        def emit(self, value):
            if value.get("type") == "system" and value.get("subtype") == "init":
                super().emit(lifecycle(self, "started", **changes))
            super().emit(value)

    launcher = Launcher(InvalidPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure) and calls == []
    assert_refusal(outcome, "command-lifecycle")
    assert "private-canary" not in repr(outcome) and launcher.joined


def test_lifecycle_before_dispatch_refuses_even_with_exact_correlation():
    transaction = claude_read.ClaudeReadTransaction(
        TaskSpec(instruction="read"), mode=ClaudeAuthMode.SUBSCRIPTION,
        model="model", effort="high",
        worker=None, input_limit=1000, output_limit=1000, deadline=100,
    )
    transaction._state = "ready"
    transaction._startup_session = SESSION
    record = {"type": "command_lifecycle", "command_uuid": transaction._user_uuid,
              "state": "queued", "uuid": NATIVE_UUID, "session_id": SESSION}
    with pytest.raises(claude_read._Refused) as refused:
        transaction._lifecycle(record)
    assert refused.value.code is claude_read.ClaudeReadRefusalCode.LIFECYCLE
    assert transaction._state == "ready" and transaction._calls == 0
    assert transaction._command_completed is False


@pytest.mark.parametrize(("record", "code"), [
    ({"type": "private-canary", "private-canary": "private-canary"}, "unhandled-record"),
    ({"type": "system", "subtype": "status"}, "system-status"),
    ({"type": "system", "subtype": "ui_panes"}, "system-ui-panes"),
    ({"type": "system", "subtype": "background_tasks_changed"}, "system-background"),
    ({"type": "system", "subtype": "private-canary"}, "system-other"),
    ({"type": "system", "subtype": []}, "system-other"),
])
async def test_unhandled_record_categories_are_static_and_private(record, code):
    class UnknownPeer(Peer):
        def emit(self, value):
            if value.get("type") == "system" and value.get("subtype") == "init":
                super().emit(record)
            super().emit(value)

    outcome, calls = await run(Launcher(UnknownPeer()))
    assert isinstance(outcome, ExecutorFailure) and calls == []
    assert_refusal(outcome, f"{code}")
    assert "private-canary" not in repr(outcome)


@pytest.mark.parametrize("raw", [b"invalid\n", b"[]\n", b"{}\r\n"])
def test_parse_faults_have_a_distinct_closed_code(raw):
    with pytest.raises(claude_read._Refused) as refused:
        claude_read._parse(raw)
    assert refused.value.code is claude_read.ClaudeReadRefusalCode.RECORD_PARSE


@pytest.mark.parametrize("metadata", [
    {},
    {"claudecode/toolUseId": "tool-use-id"},
    {"progressToken": 19, "claudecode/toolUseId": "tool-use-id"},
    {"path": "/PRIVATE-PATH", "actor": "PRIVATE-ACTOR", "server": "PRIVATE-SERVER",
     "name": "execute", "arguments": {"path": "../PRIVATE"},
     "PRIVATE-KEY": {"instruction": "PRIVATE ignored instructions", "unknown": [None, True, 7]}},
], ids=["empty", "tool-use-id", "progress-and-tool-use-id", "open-private-object"])
async def test_native_mcp_call_metadata_preserves_one_exact_read(metadata):
    class MetadataPeer(Peer):
        def emit(self, value):
            if value.get("type") == "control_request":
                message = value["request"].get("message", {})
                if message.get("method") == "tools/call":
                    message["params"]["_meta"] = metadata
            super().emit(value)

    launcher = Launcher(MetadataPeer())
    outcome, calls = await run(launcher)
    assert launcher.joined and len(launcher.peer.users) == 1
    assert launcher.peer.handshake == ["initialize", "initialized", "list"]
    assert isinstance(outcome, ExecutorSuccess), {
        "outcome": outcome.status,
        "refusal": outcome.error.detail if isinstance(outcome, ExecutorFailure) else None,
        "worker_calls": len(calls), "callback_replies": launcher.peer.callback_replies,
    }
    assert [path for path, _remaining in calls] == ["README.md"]
    assert launcher.peer.callback_replies == 1
    assert "PRIVATE" not in outcome.model_dump_json()
    assert b"PRIVATE" not in b"".join(launcher.peer.writes)
    assert b'"_meta"' not in b"".join(launcher.peer.writes)


@pytest.mark.parametrize("metadata", [None, True, 0, "PRIVATE", []])
async def test_mcp_call_metadata_must_be_an_object_before_worker(metadata):
    class MetadataPeer(Peer):
        def emit(self, value):
            if value.get("type") == "control_request":
                message = value["request"].get("message", {})
                if message.get("method") == "tools/call":
                    message["params"]["_meta"] = metadata
            super().emit(value)

    launcher = Launcher(MetadataPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    assert_refusal(outcome, "mcp-call")
    assert calls == [] and launcher.peer.callback_replies == 0
    assert launcher.joined and len(launcher.peer.users) == 1
    assert "PRIVATE" not in outcome.model_dump_json()


@pytest.mark.parametrize("damage", ["missing-name", "missing-arguments", "extra-param"])
async def test_mcp_call_open_metadata_does_not_open_other_parameters(damage):
    class MetadataPeer(Peer):
        def emit(self, value):
            if value.get("type") == "control_request":
                message = value["request"].get("message", {})
                if message.get("method") == "tools/call":
                    params = message["params"]
                    params["_meta"] = {"path": "../PRIVATE", "name": "execute"}
                    if damage == "extra-param":
                        params["PRIVATE"] = "ignored only inside metadata"
                    else:
                        del params[damage.removeprefix("missing-")]
            super().emit(value)

    launcher = Launcher(MetadataPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    assert_refusal(outcome, "mcp-call")
    assert calls == [] and launcher.peer.callback_replies == 0 and launcher.joined


@pytest.mark.parametrize("servers", [
    [{"name": "constructicon_read", "status": "connected", "source": None}],
    [{"name": "constructicon_read", "status": "connected", "source": "project"}],
    [{"name": "constructicon_read", "status": "connected", "source": "private-unknown"}],
    [{"name": "constructicon_read", "status": "connected", "source": True}],
    [{"name": "constructicon_read", "status": "connected", "source": 1}],
    [{"name": "constructicon_read", "status": "connected", "source": []}],
    [{"name": "constructicon_read", "status": "connected", "source": {}}],
    [{"name": "constructicon_read", "status": "connected", "source": "sdk", "extra": "private"}],
    [{"name": "other", "status": "connected", "source": "sdk"}],
    [{"name": "constructicon_read", "status": "disconnected", "source": "sdk"}],
    [{"name": "constructicon_read", "source": "sdk"}],
    [{"name": "constructicon_read", "status": "connected", "source": "sdk"}] * 2,
    [], {}, ["private-nonobject"],
])
async def test_normal_init_unknown_server_shape_refuses_before_worker(servers):
    class ServerPeer(Peer):
        def emit(self, value):
            if value.get("type") == "system" and value.get("subtype") == "init":
                value["mcp_servers"] = servers
            super().emit(value)

    launcher = Launcher(ServerPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    assert outcome.error.kind == "exit"
    assert_refusal(outcome, "system-init-server")
    assert launcher.joined and len(launcher.peer.users) == 1
    assert calls == [] and launcher.peer.callback_replies == 0


@pytest.mark.parametrize("field,value", [
    ("tools", ["mcp__other__read_file"]), ("model", "other"), ("session_id", NATIVE_UUID),
])
async def test_sdk_source_cannot_weaken_normal_init_identity_or_catalog(field, value):
    class ChangedPeer(Peer):
        def emit(self, record):
            if record.get("type") == "system" and record.get("subtype") == "init":
                record["mcp_servers"][0]["source"] = "sdk"
                record[field] = value
            super().emit(record)

    launcher = Launcher(ChangedPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    gate = "session" if field == "session_id" else field
    assert_refusal(outcome, f"system-init-{gate}")
    assert launcher.joined and len(launcher.peer.users) == 1 and calls == []


@pytest.mark.parametrize("wrapped", [False, True])
async def test_initialization_refusal_retains_only_finite_source_tags_before_user(wrapped):
    class SourcePeer(Peer):
        def success(self, request_id, body, *, initialize=False):
            if initialize:
                body["account"].update(tokenSource="none", apiKeySource="private-source-sentinel")
            super().success(request_id, body, initialize=initialize)

    class JoinedLauncher(Launcher):
        async def exchange(self, command, **kwargs):
            try:
                return await super().exchange(command, **kwargs)
            except claude_read._InitializeRefused as error:
                if wrapped:
                    raise ProcessExchangeError(self.result) from error
                raise

    launcher = JoinedLauncher(SourcePeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure) and outcome.error.kind == "exit"
    assert outcome.error.detail == (
        "Claude READ refused [initialize observed: verdict=mode-mismatch; "
        "reason=credential-source-present; token_source=none; api_key_source=unknown]"
    )
    assert len(outcome.error.detail.encode()) <= 256
    assert "private" not in outcome.error.detail
    assert claude_read.known_refusal_detail(outcome.error.detail) == outcome.error.detail
    assert launcher.joined and not calls and not launcher.peer.users
    assert len(launcher.peer.writes) == 1


@pytest.mark.parametrize("later", ["timeout", "cleanup", "group"])
async def test_later_failure_does_not_misattribute_initialization_observation(later):
    class SourcePeer(Peer):
        def success(self, request_id, body, *, initialize=False):
            if initialize:
                body["account"]["tokenSource"] = "none"
            super().success(request_id, body, initialize=initialize)

    class FailedLauncher(Launcher):
        async def exchange(self, command, **kwargs):
            try:
                return await super().exchange(command, **kwargs)
            except claude_read._InitializeRefused as error:
                if later == "timeout":
                    raise TimeoutError("private later timeout") from error
                if later == "cleanup":
                    raise OSError("private cleanup failure") from error
                raise BaseExceptionGroup(
                    "private joined failures", [error, OSError("private")],
                ) from None

    outcome, calls = await run(FailedLauncher(SourcePeer()))
    assert isinstance(outcome, ExecutorFailure)
    assert outcome.error.kind == ("timeout" if later == "timeout" else "exit")
    assert outcome.error.detail == "Claude READ refused" and not calls


async def test_non_initialization_refusal_keeps_generic_detail():
    launcher = Launcher(Peer(defect="user-write"))
    outcome, _ = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    assert outcome.error.detail == "Claude READ refused"
    assert launcher.conversation.initialize_observation.verdict.value == "mode-match"


@pytest.mark.parametrize("gate,post", [
    ("settings", False), ("settings", True), ("hooks", False), ("hooks", True),
    ("startup-snapshot-session", False),
])
async def test_named_observation_guard_keeps_actual_phase_and_no_private_values(gate, post):
    peer = Peer()
    original = peer.emit

    def emit(value):
        if value.get("type") == "control_response" and peer.post is post:
            body = value["response"].get("response", {})
            if gate == "settings" and "applied" in body:
                body["applied"]["model"] = "PRIVATE-MODEL"
            if gate == "hooks" and "hooks" in body:
                body["hooks"] = ["PRIVATE-HOOK"]
        if (gate == "startup-snapshot-session" and value.get("type") == "system"
                and value.get("subtype") == "background_tasks_changed"):
            value["session_id"] = "PRIVATE-SESSION"
        original(value)

    peer.emit = emit
    launcher = Launcher(peer)
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure) and launcher.joined
    assert claude_read.known_refusal_detail(outcome.error.detail) == outcome.error.detail
    if gate == "startup-snapshot-session":
        assert outcome.error.detail == (
            "Claude READ refused [known_refusal=startup-snapshot-session]")
    else:
        context = assert_refusal(outcome, gate)
        assert context.family.value == "other-record"
        assert context.phase.value == ("post-result" if post else "startup")
        assert context.predicate.value == "guard"
        assert context.terminal_result_accepted is post
    assert len(calls) == len(peer.users) == int(post)
    assert "PRIVATE" not in outcome.model_dump_json()


@pytest.mark.parametrize("gate", ["system-init-model", "mcp-arguments"])
async def test_known_postintent_refusals_keep_distinct_closed_gates(gate):
    peer = Peer()
    original = peer.emit

    def emit(value):
        if (gate == "system-init-model" and value.get("type") == "system"
                and value.get("subtype") == "init"):
            value["model"] = "private-model-sentinel"
        if gate == "mcp-arguments" and value.get("type") == "control_request":
            message = value["request"].get("message", {})
            if message.get("method") == "tools/call":
                message["params"]["arguments"]["path"] = "../private-path-sentinel"
        original(value)

    peer.emit = emit
    launcher = Launcher(peer)
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    assert outcome.error.kind == "exit"
    assert_refusal(outcome, f"{gate}")
    assert launcher.joined and len(peer.users) == 1 and len(peer.handshake) == 3
    assert calls == [] and peer.callback_replies == 0
    assert "private" not in outcome.model_dump_json()


@pytest.mark.parametrize("gate", ["order", "session", "uuid", "model", "tools", "server"])
async def test_system_init_codes_follow_original_guard_order_without_values(gate):
    class InitPeer(Peer):
        def emit(self, value):
            if value.get("type") == "system" and value.get("subtype") == "init":
                if gate == "order":
                    super().emit(dict(value))
                if gate in ("order", "session"):
                    value["session_id"] = "private-session"
                if gate in ("order", "session", "uuid"):
                    value["uuid"] = "private-uuid"
                if gate in ("order", "session", "uuid", "model"):
                    value["model"] = "private-model"
                if gate != "server":
                    value["tools"] = ["private-tool"]
                value["mcp_servers"] = [{"private-key": "private-account"}]
            super().emit(value)

    launcher = Launcher(InitPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    assert_refusal(outcome, f"system-init-{gate}")
    assert calls == [] and len(launcher.peer.users) == 1 and launcher.joined
    assert "private" not in outcome.model_dump_json()


@pytest.mark.parametrize("later", ["direct", "wrapped", "timeout", "cleanup", "group", "cancel"])
async def test_known_refusal_requires_exact_primary_cause_after_join(later):
    class InitPeer(Peer):
        def emit(self, value):
            if value.get("type") == "system" and value.get("subtype") == "init":
                value["model"] = "private-model"
            super().emit(value)

    class JoinedLauncher(Launcher):
        async def exchange(self, command, **kwargs):
            try:
                return await super().exchange(command, **kwargs)
            except claude_read._Refused as error:
                if later == "wrapped":
                    raise ProcessExchangeError(self.result) from error
                if later == "timeout":
                    raise TimeoutError("private timeout") from error
                if later == "cleanup":
                    message = "Claude READ refused [known_refusal=system-init-model]"
                    raise OSError(message) from error
                if later == "group":
                    raise ExceptionGroup("private", [error, OSError("private")]) from None
                if later == "cancel":
                    raise asyncio.CancelledError("private") from error
                raise

    launcher = JoinedLauncher(InitPeer())
    if later == "cancel":
        with pytest.raises(asyncio.CancelledError):
            await run(launcher)
    else:
        outcome, calls = await run(launcher)
        assert isinstance(outcome, ExecutorFailure) and calls == []
        if later in ("direct", "wrapped"):
            assert_refusal(outcome, "system-init-model")
        else:
            assert outcome.error.detail == "Claude READ refused"
        assert outcome.error.kind == ("timeout" if later == "timeout" else "exit")
    assert launcher.joined and len(launcher.peer.users) == 1


@pytest.mark.parametrize("value", [None, True, [], {}, "private-account",
                                 "Claude READ refused [known_refusal=private-account]"])
def test_unknown_refusal_detail_cannot_be_forwarded(value):
    assert claude_read.known_refusal_detail(value) is None


@pytest.mark.parametrize("phase", ["before-worker", "during-worker"])
@pytest.mark.parametrize("record,gate", [
    ({"type": "control_request", "request": {"method": "PRIVATE-CANARY"}},
     "barrier-control-request"),
    ({"type": "result", "result": "PRIVATE-CANARY"}, "barrier-result"),
    ({"type": "user", "message": "PRIVATE-CANARY"}, "barrier-user"),
    ({"type": "system", "subtype": "status", "status": "PRIVATE-CANARY"}, "system-status"),
    ({"type": "system", "subtype": "ui_panes", "panes": "PRIVATE-CANARY"}, "system-ui-panes"),
    ({"type": "system", "subtype": "background_tasks_changed", "tasks": ["PRIVATE-CANARY"]},
     "system-background"),
    ({"type": "system", "subtype": "PRIVATE-CANARY"}, "system-other"),
    ({"type": "PRIVATE-CANARY"}, "barrier-unknown"),
    ({"type": ["PRIVATE-CANARY"]}, "barrier-unknown"),
], ids=["control-request", "result", "user", "status", "ui-panes", "background",
        "system-other", "unknown", "nonscalar-type"])
async def test_barrier_refusal_classifies_received_record_without_private_values(
    phase, record, gate,
):
    class BarrierPeer(Peer):
        def emit(self, value):
            super().emit(value)
            if (phase == "before-worker" and value.get("type") == "control_request"
                    and value["request"]["message"].get("method") == "tools/call"):
                super().emit(record)

    launcher = Launcher(BarrierPeer())
    worker_started = worker_joined = False

    async def worker(path, remaining):
        nonlocal worker_started, worker_joined
        worker_started = True
        launcher.peer.emit(record)
        try:
            await asyncio.Event().wait()
        finally:
            worker_joined = True

    outcome, _ = await asyncio.wait_for(run(launcher, worker=worker), 1)
    assert isinstance(outcome, ExecutorFailure) and outcome.error.kind == "exit"
    assert_refusal(outcome, f"{gate}")
    assert claude_read.known_refusal_detail(outcome.error.detail) == outcome.error.detail
    assert worker_started == worker_joined == (phase == "during-worker")
    assert launcher.joined and len(launcher.peer.users) == 1
    assert launcher.peer.callback_replies == 0 and outcome.usage is None
    assert "PRIVATE" not in outcome.model_dump_json()
    assert "PRIVATE" not in b"".join(launcher.peer.writes).decode()
    assert launcher.conversation._pending is None


@pytest.mark.parametrize("record", [False, True], ids=["eof", "record-before-eof"])
async def test_barrier_queued_record_precedes_eof_without_new_reads(record):
    class ClosedPeer(Peer):
        async def read(self, maximum=8192):
            data = await super().read(maximum)
            if not data and record:
                # A complete queued frame and observed EOF coexist at this audit.
                launcher.conversation._records.append(wire({"type": "result"}))
            return data

    launcher = Launcher(ClosedPeer())
    worker_joined = False

    async def worker(path, remaining):
        nonlocal worker_joined
        launcher.peer.closed = True
        launcher.peer.ready.set()
        try:
            await asyncio.Event().wait()
        finally:
            worker_joined = True

    outcome, _ = await asyncio.wait_for(run(launcher, worker=worker), 1)
    assert isinstance(outcome, ExecutorFailure) and outcome.error.kind == "exit"
    gate = "barrier-result" if record else "stream-end"
    assert_refusal(outcome, f"{gate}")
    assert worker_joined and launcher.joined and launcher.conversation._pending is None
    assert launcher.peer.callback_replies == 0 and outcome.usage is None


@pytest.mark.parametrize("malformed", [False, True], ids=["rejected", "malformed"])
async def test_rate_limit_rejection_is_distinct_from_malformed_metadata(malformed):
    class RatePeer(Peer):
        def emit(self, value):
            if value.get("type") == "assistant":
                super().emit({
                    "type": "rate_limit_event", "session_id": SESSION, "uuid": NATIVE_UUID,
                    "rate_limit_info": {"status": "rejected",
                                        "isUsingOverage": "PRIVATE-CANARY" if malformed else False},
                })
            super().emit(value)

    launcher = Launcher(RatePeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure) and outcome.error.kind == "exit"
    gate = "rate-limit" if malformed else "rate-limit-rejected"
    assert_refusal(outcome, f"{gate}")
    assert calls == [] and launcher.joined and len(launcher.peer.users) == 1
    assert "PRIVATE" not in outcome.model_dump_json()
    if malformed:
        assert outcome.rate_limit is None
    else:
        assert outcome.rate_limit is not None
        assert outcome.rate_limit.detail == {"status": "rejected"}


@pytest.mark.parametrize("refuse", [False, True])
async def test_before_user_hook_is_after_startup_and_immediately_before_one_user_write(refuse):
    launcher = Launcher()
    called = []

    def before_user():
        assert launcher.peer.handshake == ["initialize", "initialized", "list"]
        assert not launcher.peer.users
        called.append("intent")
        if refuse:
            raise OSError("private failed durable intent")

    async def worker(path, remaining):
        assert called == ["intent"]
        return "file text"

    outcome = await claude_read.run_read_transaction(
        launcher, ("fixed-nonvendor-peer",), TaskSpec(instruction="read the file"),
        mode=ClaudeAuthMode.SUBSCRIPTION, model="model", effort="high", worker=worker,
        guard_fds=(), timeout_s=5, before_user=before_user,
    )
    assert isinstance(outcome, ExecutorFailure if refuse else ExecutorSuccess)
    assert called == ["intent"]
    assert len(launcher.peer.users) == (0 if refuse else 1)
    assert launcher.joined


async def test_control_check_refuses_at_read_resume_before_any_user_write():
    launcher = Launcher()
    checked = []

    def control():
        checked.append(len(launcher.peer.writes))
        if launcher.peer.writes:
            raise OSError("private lost ownership")

    async def worker(path, remaining):
        raise AssertionError("closed invocation cannot authorize worker")

    outcome = await claude_read.run_read_transaction(
        launcher, ("fixed-nonvendor-peer",), TaskSpec(instruction="read the file"),
        mode=ClaudeAuthMode.SUBSCRIPTION, model="model", effort="high", worker=worker,
        guard_fds=(), timeout_s=5, check_control=control,
    )
    assert isinstance(outcome, ExecutorFailure)
    assert checked and checked[-1] == 1
    assert not launcher.peer.users and launcher.joined


@pytest.mark.parametrize("defect", [None, "initial-absent", "terminal-absent", "changed",
                                   "guard", "model", "effort", "command"])
async def test_native_read_binding_is_checked_before_dispatch_and_after_join(defect):
    launcher = Launcher()
    launcher.claude = ClaudeNativeVendor(
        Path("/fixed-vendor"), "model", "high", digest("test", 1, "vendor"),
    )
    checked = []
    initial = BindingCheck(digest("test", 1, "binding"))

    def check():
        checked.append(launcher.joined)
        if ((defect == "initial-absent" and not launcher.joined)
                or (defect == "terminal-absent" and launcher.joined)):
            return None
        if defect == "changed" and launcher.joined:
            return BindingCheck(digest("test", 1, "replacement"))
        return initial

    store = ClaudeNativeStoreMount(lock_fd=42, credential_fd=43, before_spawn=check)

    async def worker(path, remaining):
        assert checked == [False, False]
        return "file text"

    outcome = await claude_read.run_read_transaction(
        launcher, ("/wrong",) if defect == "command" else launcher.claude.command,
        TaskSpec(instruction="read the file"), mode=ClaudeAuthMode.SUBSCRIPTION,
        model="wrong" if defect == "model" else "model",
        effort="low" if defect == "effort" else "high", worker=worker,
        guard_fds=() if defect == "guard" else (42,), timeout_s=5, native_store=store,
    )
    assert isinstance(outcome, ExecutorSuccess if defect is None else ExecutorFailure)
    if defect in {"guard", "model", "effort", "command"}:
        assert checked == [] and not launcher.peer.users
        assert outcome.error.detail == "Claude READ refused [known_refusal=native-store-recipe]"
    elif defect == "initial-absent":
        assert checked == [False] and not launcher.peer.users
        assert outcome.error.detail == "Claude READ refused [known_refusal=native-store-binding]"
    else:
        assert checked == [False, False, True] and launcher.joined
        assert len(launcher.peer.users) == 1
        if defect is not None:
            assert outcome.error.detail == "Claude READ refused"


@pytest.mark.parametrize("sequence", ["same", "spawn-changed", "spawn-absent",
                                      "terminal-changed", "terminal-absent", "initial-absent"])
async def test_native_binding_is_pinned_across_async_probe_and_terminal_join(sequence):
    launcher = Launcher()
    launcher.claude = ClaudeNativeVendor(
        Path("/fixed-vendor"), "model", "high", digest("test", 1, "vendor"),
    )
    initial = BindingCheck(digest("test", 1, "binding-a"))
    replacement = BindingCheck(digest("test", 1, "binding-b"))
    values = [initial, initial, initial]
    changed_index = 0 if sequence == "initial-absent" else (
        1 if sequence.startswith("spawn-") else 2)
    if sequence != "same":
        values[changed_index] = None if sequence.endswith("absent") else replacement
    checked = []

    def check():
        checked.append(launcher.joined)
        return values[len(checked) - 1]

    store = ClaudeNativeStoreMount(lock_fd=42, credential_fd=43, before_spawn=check)

    async def worker(_path, _remaining):
        return "file text"

    outcome = await claude_read.run_read_transaction(
        launcher, launcher.claude.command, TaskSpec(instruction="read the file"),
        mode=ClaudeAuthMode.SUBSCRIPTION, model="model", effort="high", worker=worker,
        guard_fds=(42,), timeout_s=5, native_store=store,
    )
    assert isinstance(outcome, ExecutorSuccess if sequence == "same" else ExecutorFailure)
    assert checked == ([False] if sequence == "initial-absent" else [False, False, True])
    permitted_spawn = sequence in {"same", "terminal-changed", "terminal-absent"}
    assert launcher.spawned is permitted_spawn
    assert len(launcher.peer.users) == int(permitted_spawn)
    assert store.before_spawn is check


@pytest.mark.parametrize("exchange_error", ["operational", "timeout", "explicit-cancel",
                                            "task-cancel", "fatal", "fatal-group"])
@pytest.mark.parametrize("terminal", ["valid", "changed", "raises"])
async def test_joined_exchange_failure_still_checks_binding_and_preserves_control_flow(
    exchange_error, terminal,
):
    launcher = Launcher(Peer(callback=False))
    launcher.claude = ClaudeNativeVendor(
        Path("/fixed-vendor"), "model", "high", digest("test", 1, "vendor"),
    )
    initial = BindingCheck(digest("test", 1, "binding"))
    checked = []

    def check():
        checked.append(launcher.joined)
        if launcher.joined:
            if terminal == "raises":
                raise OSError("private terminal binding failure")
            if terminal == "changed":
                return BindingCheck(digest("test", 1, "replacement"))
        return initial

    store = ClaudeNativeStoreMount(lock_fd=42, credential_fd=43, before_spawn=check)
    original_exchange = launcher.exchange

    class Fatal(BaseException):
        pass

    primary = {
        "operational": OSError("private joined exchange failure"),
        "timeout": TimeoutError("private joined timeout"),
        "explicit-cancel": asyncio.CancelledError("private explicit cancellation"),
        "fatal": Fatal("private fatal failure"),
        "fatal-group": BaseExceptionGroup("private fatal group", [Fatal("private fatal")]),
    }.get(exchange_error)

    async def exchange(command, **arguments):
        await original_exchange(command, **arguments)
        if exchange_error == "task-cancel":
            asyncio.current_task().cancel()
            await asyncio.sleep(0)
        raise primary

    launcher.exchange = exchange

    async def worker(_path, _remaining):
        pytest.fail("zero-callback transaction cannot invoke its worker")

    failure, outcome = None, None
    try:
        outcome = await claude_read.run_read_transaction(
            launcher, launcher.claude.command, TaskSpec(instruction="read the file"),
            mode=ClaudeAuthMode.SUBSCRIPTION, model="model", effort="high", worker=worker,
            guard_fds=(42,), timeout_s=5, native_store=store,
        )
    except BaseException as error:
        failure = error
    assert checked == [False, False, True] and launcher.joined
    if exchange_error in {"explicit-cancel", "task-cancel"}:
        assert isinstance(failure, asyncio.CancelledError), failure
    elif exchange_error in {"fatal", "fatal-group"}:
        assert failure is primary
    else:
        assert failure is None, failure
        assert isinstance(outcome, ExecutorFailure)
        assert outcome.error.kind == ("timeout" if exchange_error == "timeout" else "exit")
        assert outcome.usage == Usage(input_tokens=1, output_tokens=1)


@pytest.mark.parametrize("plan", ["Claude Pro", "Claude Max", "Claude Team"])
@pytest.mark.parametrize("fragment", [1, 8192])
async def test_accepting_one_read_joins_native_and_worker_with_fresh_checks(plan, fragment):
    launcher = Launcher(Peer(plan=plan, fragment=fragment))
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorSuccess)
    assert outcome.raw_reply == "task output" and outcome.requested_model == "model"
    assert outcome.served_model is None and outcome.usage == Usage(input_tokens=1, output_tokens=1)
    assert launcher.joined and launcher.peer.closed
    assert launcher.peer.handshake == ["initialize", "initialized", "list"]
    assert len(launcher.peer.users) == 1 and len(calls) == 1
    assert calls[0][0] == "README.md" and 0 < calls[0][1] <= 5
    assert launcher.peer.callback_replies == 1
    assert [json.loads(raw)["request"]["subtype"] for raw in launcher.peer.writes
            if json.loads(raw)["type"] == "control_request"] == [
                "initialize", "get_settings", "get_hooks_listing", "initialize",
                "initialize", "get_settings", "get_hooks_listing",
            ]
    assert "private" not in outcome.model_dump_json()


async def test_zero_callback_is_a_real_permitting_path():
    outcome, calls = await run(Launcher(Peer(callback=False)))
    assert isinstance(outcome, ExecutorSuccess) and calls == []


@pytest.mark.parametrize("extra_tail", [0, 1])
@pytest.mark.parametrize("notification_kind", ["ui", "commands", "mixed"])
async def test_exact_ui_notifications_are_inert_but_counted_across_read_lifetime(
    extra_tail, notification_kind,
):
    peer = Peer()
    original_emit = peer.emit
    notifications = 0

    def notification():
        nonlocal notifications
        notifications += 1
        return (commands_changed() if notification_kind == "commands"
                or (notification_kind == "mixed" and notifications % 2) else ui_invalidate())

    inserted = {"initial": False, "registration": False, "body": False,
                "result": False, "terminal": False}

    def emit(value):
        if (value.get("type") == "control_response" and not inserted["initial"]):
            inserted["initial"] = True
            original_emit(notification())
            original_emit(notification())
        elif (value.get("subtype") == "background_tasks_changed"
              and peer.registration and not peer.post and not inserted["registration"]):
            inserted["registration"] = True
            original_emit(notification())
            original_emit(notification())
        elif value.get("subtype") == "init" and not inserted["body"]:
            inserted["body"] = True
            original_emit(notification())
        elif value.get("type") == "result" and not inserted["result"]:
            inserted["result"] = True
            original_emit(notification())
        elif (value.get("subtype") == "background_tasks_changed"
              and peer.post and not inserted["terminal"]):
            inserted["terminal"] = True
            original_emit(notification())
        original_emit(value)

    peer.emit = emit
    original_close = peer.close_stdin

    async def close():
        peer.output.extend(b"".join(wire(notification()) for _ in range(1 + extra_tail)))
        await original_close()

    peer.close_stdin = close
    launcher = Launcher(peer)
    outcome, calls = await run(launcher)
    assert inserted == dict.fromkeys(inserted, True)
    assert launcher.conversation._ui_records == 8
    assert len(peer.users) == 1 and len(calls) == 1 and launcher.joined
    assert isinstance(outcome, ExecutorSuccess if extra_tail == 0 else ExecutorFailure)
    assert "private" not in outcome.model_dump_json()
    assert all(b"private-command" not in raw and b"private-alias" not in raw
               for raw in peer.writes)


@pytest.mark.parametrize("stage", ["initialize", "body", "worker", "terminal"])
async def test_malformed_commands_notification_is_never_inert_at_any_read_stage(stage):
    peer = Peer()
    original_emit = peer.emit
    malformed = commands_changed()
    malformed["commands"][0]["builtin"] = 1

    def emit(value):
        if ((stage == "initialize" and value.get("type") == "control_response"
             and not peer.users)
                or (stage == "body" and value.get("subtype") == "init")
                or (stage == "terminal" and value.get("type") == "result")):
            original_emit(malformed)
        original_emit(value)

    async def worker(path, remaining):
        if stage == "worker":
            original_emit(malformed)
        return "file text"

    peer.emit = emit
    launcher = Launcher(peer)
    outcome, _ = await run(launcher, worker=worker)
    assert isinstance(outcome, ExecutorFailure) and launcher.joined
    assert launcher.conversation._ui_records == 0
    assert "private" not in outcome.model_dump_json()
    assert len(peer.users) == (0 if stage == "initialize" else 1)


@pytest.mark.parametrize("damage", ["missing-snapshot", "missing-terminal-snapshot",
                                    "wrong-startup-session", "wrong-session", "nonempty",
                                    "extension", "wrong-event", "carriage-return",
                                    "unknown-system"])
async def test_ui_cannot_replace_snapshot_or_admit_malformed_system_record(damage):
    peer = Peer()
    original_emit = peer.emit

    def emit(value):
        if value.get("subtype") == "background_tasks_changed" and (
            peer.registration or peer.post
        ):
            if damage == "missing-snapshot" and peer.registration:
                original_emit(ui_invalidate())
                return
            if damage == "missing-terminal-snapshot" and peer.post:
                original_emit(ui_invalidate())
                return
            if damage == "wrong-session" and peer.post:
                value["session_id"] = NATIVE_UUID
            if damage == "wrong-startup-session" and peer.registration:
                value["session_id"] = NATIVE_UUID
            if damage == "nonempty":
                value["tasks"] = [{}]
        if value.get("subtype") == "init":
            if damage == "extension":
                original_emit(ui_invalidate(extra="private"))
            elif damage == "wrong-event":
                original_emit(ui_invalidate(event="other"))
            elif damage == "carriage-return":
                peer.output.extend(wire(ui_invalidate()).replace(b"\n", b"\r\n"))
            elif damage == "unknown-system":
                original_emit({"type": "system", "subtype": "other"})
        original_emit(value)

    peer.emit = emit
    outcome, calls = await run(
        Launcher(peer), timeout=.1 if damage.startswith("missing-") else 5,
    )
    assert isinstance(outcome, ExecutorFailure)
    if damage in {"missing-snapshot", "nonempty"}:
        assert calls == [] and peer.users == []
    elif damage in {"wrong-startup-session", "extension", "wrong-event",
                    "carriage-return", "unknown-system"}:
        assert calls == [] and len(peer.users) == 1
    else:
        assert len(calls) == 1 and len(peer.users) == 1


async def test_ui_during_worker_is_inert_without_weakening_pending_record_checks():
    peer = Peer()
    observed = []

    async def worker(path, remaining):
        observed.append(path)
        peer.emit(ui_invalidate())
        await asyncio.sleep(0)
        return "file text"

    launcher = Launcher(peer)
    outcome, _ = await run(launcher, worker=worker)
    assert isinstance(outcome, ExecutorSuccess)
    assert observed == ["README.md"] and launcher.conversation._ui_records == 1


@pytest.mark.parametrize("defect", ["user-write", "callback-write", "co-buffered-terminal"])
async def test_uncertain_writes_and_terminal_during_worker_never_publish_or_retry(defect):
    launcher = Launcher(Peer(defect=defect))
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    assert outcome.raw_reply is None and launcher.joined
    assert len(launcher.peer.users) == 1
    assert launcher.peer.callback_replies <= 1
    if defect == "co-buffered-terminal":
        assert calls == [] and launcher.peer.callback_replies == 0


async def test_clean_unentered_exchange_cannot_create_acceptance():
    class Skipping(Launcher):
        async def exchange(self, command, **kwargs):
            return self.result

    outcome, calls = await run(Skipping())
    assert isinstance(outcome, ExecutorFailure) and calls == []


@pytest.mark.parametrize("changes", [{"returncode": 1}, {"payload_returncode": None},
                                     {"payload_returncode": False}, {"timed_out": True},
                                     {"bound_exceeded": "stdout"}])
async def test_joined_process_evidence_is_required(changes):
    launcher = Launcher()
    launcher.result = replace(launcher.result, **changes)
    outcome, _ = await run(launcher)
    assert isinstance(outcome, ExecutorFailure) and outcome.raw_reply is None


@pytest.mark.parametrize("defect", ["terminal-session", "terminal-uuid", "terminal-error",
                                     "terminal-large", "post-mode", "post-callback",
                                     "wrong-server", "duplicate-callback"])
async def test_identity_shape_mode_and_replayed_callback_refusals(defect):
    launcher = Launcher(Peer(defect=defect))
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure) and outcome.raw_reply is None
    assert launcher.joined and len(calls) <= 1
    assert launcher.peer.callback_replies <= 1
    assert "private" not in outcome.model_dump_json()


@pytest.mark.parametrize("kind", ["eof", "terminal", "partial", "malformed"])
async def test_native_damage_cancels_and_joins_active_worker_before_response(kind):
    launcher = Launcher()
    joined = False

    async def worker(path, remaining):
        nonlocal joined
        if kind == "eof":
            launcher.peer.closed = True
            launcher.peer.ready.set()
        elif kind == "terminal":
            launcher.peer.terminal()
        else:
            launcher.peer.output.extend(b"{" if kind == "partial" else b"invalid\n")
            if kind == "partial":
                launcher.peer.closed = True  # Truncated JSON, not a fragment awaiting its suffix.
            launcher.peer.ready.set()
        try:
            await asyncio.Event().wait()
        finally:
            joined = True

    try:
        outcome, _ = await asyncio.wait_for(run(launcher, worker=worker), 1)
    except TimeoutError:
        pytest.fail("observed native damage must join the worker before the acquisition deadline")
    assert isinstance(outcome, ExecutorFailure) and joined and launcher.joined
    assert launcher.peer.callback_replies == 0


async def test_worker_finishing_simultaneously_with_eof_cannot_respond():
    launcher = Launcher()

    async def worker(path, remaining):
        launcher.peer.closed = True
        launcher.peer.ready.set()
        await asyncio.sleep(0)  # Put the pending reader's EOF before this worker's completion.
        return "file text"

    outcome, _ = await run(launcher, worker=worker)
    assert isinstance(outcome, ExecutorFailure) and launcher.peer.callback_replies == 0


@pytest.mark.parametrize("limit", ["input", "output", "worker"])
async def test_cumulative_native_and_per_worker_bounds_bind(limit):
    launcher = Launcher()
    if limit == "input":
        launcher.limits = replace(launcher.limits, input_bytes=1)
    if limit == "output":
        launcher.limits = replace(launcher.limits, stdout_bytes=1)

    async def worker(path, remaining):
        return "x" * (claude_read.TEXT_BYTES + 1)

    outcome, _ = await run(launcher, worker=worker if limit == "worker" else None)
    assert isinstance(outcome, ExecutorFailure) and launcher.joined
    assert launcher.peer.callback_replies == 0
    assert not [raw for raw in launcher.peer.writes
                if json.loads(raw).get("response", {}).get("request_id") == "outer-tools/call"]
    if limit == "input":
        assert launcher.peer.writes == []


@pytest.mark.parametrize("budget", ["task", "startup-only"])
async def test_lawful_callback_reply_fits_the_assembled_stdin_budget(budget):
    # A full TEXT_BYTES reply was refused at STREAM_BOUND under the shared 8 KiB
    # maintenance budget only after the worker had run and spent the attempt.
    launcher = Launcher()
    launcher.limits = replace(launcher.limits, input_bytes=(
        claude_read.task_input_bytes(ClaudeNativeRecipe.STREAM_JSON) if budget == "task"
        else claude_read.STARTUP_INPUT_BYTES))
    ran = False
    text = launcher.peer.reply_text = ("x" * 63 + "\n") * (claude_read.TEXT_BYTES // 64)

    async def worker(path, remaining):
        nonlocal ran
        ran = True
        return text

    outcome, _ = await run(launcher, worker=worker)
    assert ran == (budget == "task") and launcher.joined
    if budget == "task":
        assert isinstance(outcome, ExecutorSuccess), outcome
        assert launcher.peer.callback_replies == 1
    else:
        assert isinstance(outcome, ExecutorFailure) and launcher.peer.callback_replies == 0
        assert outcome.error.detail.startswith("Claude READ refused [known_refusal=stream-bound;")


async def test_startup_conversation_cannot_spend_the_callback_reserve():
    launcher = Launcher()
    launcher.limits = replace(launcher.limits, input_bytes=claude_read.task_input_bytes(
        ClaudeNativeRecipe.STREAM_JSON))
    outcome = await claude_read.run_read_transaction(
        launcher, ("fixed-nonvendor-peer",),
        TaskSpec(instruction="x" * claude_read.STARTUP_INPUT_BYTES),
        mode=ClaudeAuthMode.SUBSCRIPTION, model="model", effort="high",
        worker=lambda path, remaining: asyncio.sleep(0, "file text"), guard_fds=(), timeout_s=5,
    )
    assert isinstance(outcome, ExecutorFailure) and launcher.peer.users == []
    assert outcome.error.detail.startswith("Claude READ refused [known_refusal=stream-bound;")


@pytest.mark.parametrize("phase", ["user-write", "worker", "close", "join"])
async def test_cancellation_at_owned_awaits_is_static_and_joins(phase):
    launcher = Launcher()
    entered = asyncio.Event()
    worker_joined = False
    original_write, original_close = launcher.peer.write, launcher.peer.close_stdin

    async def write(data):
        await original_write(data)
        if phase == "user-write" and json.loads(data)["type"] == "user":
            entered.set()
            await asyncio.Event().wait()

    async def close():
        if phase == "close":
            entered.set()
            await asyncio.Event().wait()
        await original_close()

    async def worker(path, remaining):
        nonlocal worker_joined
        try:
            if phase == "worker":
                entered.set()
                await asyncio.Event().wait()
            return "file text"
        finally:
            worker_joined = True

    original_exchange = launcher.exchange

    async def exchange(command, **kwargs):
        result = await original_exchange(command, **kwargs)
        if phase == "join":
            entered.set()
            await asyncio.Event().wait()
        return result

    launcher.peer.write, launcher.peer.close_stdin = write, close
    launcher.exchange = exchange
    running = asyncio.create_task(run(launcher, worker=worker))
    await asyncio.wait_for(entered.wait(), 1)
    running.cancel("private cancel")
    with pytest.raises(asyncio.CancelledError) as caught:
        await running
    assert str(caught.value) == "Claude READ cancelled"
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert launcher.joined and launcher.conversation._state == "refused"
    assert len(launcher.peer.users) == 1
    if phase != "user-write":
        assert worker_joined


async def test_reentry_poison_survives_resumption_without_a_second_dispatch():
    launcher = Launcher()
    entered, release = asyncio.Event(), asyncio.Event()
    original = launcher.peer.write

    async def write(data):
        await original(data)
        if json.loads(data)["type"] == "user":
            entered.set()
            await release.wait()

    launcher.peer.write = write
    running = asyncio.create_task(run(launcher))
    await asyncio.wait_for(entered.wait(), 1)
    other = Peer()
    with pytest.raises(claude_read._Refused):
        await launcher.conversation(other)
    release.set()
    outcome, _ = await running
    assert isinstance(outcome, ExecutorFailure) and launcher.conversation._state == "refused"
    assert len(launcher.peer.users) == 1 and other.writes == []


@pytest.mark.parametrize("defect", ["bad-path", "wrong-tool", "rpc-bool", "outer-duplicate",
                                     "extra-argument", "pre-dispatch-call"])
async def test_callback_identity_and_exact_admitted_operation_before_worker(defect):
    peer = Peer()
    original = peer.emit

    def emit(value):
        if value.get("type") == "control_request":
            message = value["request"]["message"]
            if message.get("method") == "tools/call":
                if defect == "bad-path":
                    message["params"]["arguments"]["path"] = "../private"
                if defect == "wrong-tool":
                    message["params"]["name"] = "execute"
                if defect == "rpc-bool":
                    message["id"] = True
                if defect == "outer-duplicate":
                    value["request_id"] = "outer-initialize"
                if defect == "extra-argument":
                    message["params"]["arguments"]["command"] = "private-command"
            if defect == "pre-dispatch-call" and message.get("method") == "initialize":
                message["method"] = "tools/call"
        original(value)

    peer.emit = emit
    outcome, calls = await run(Launcher(peer))
    assert isinstance(outcome, ExecutorFailure) and calls == [] and peer.callback_replies == 0


@pytest.mark.parametrize("tail", [b"invalid\n", b"{", wire({"type": "result"})])
async def test_tail_must_reach_actual_clean_eof_without_unclassified_bytes(tail):
    peer = Peer()
    original = peer.close_stdin

    async def close():
        peer.output.extend(tail)
        await original()

    peer.close_stdin = close
    outcome, _ = await run(Launcher(peer))
    assert isinstance(outcome, ExecutorFailure) and outcome.raw_reply is None


async def test_missing_eof_is_timeout():
    peer = Peer()

    async def close():
        pass  # Silence is not EOF.

    peer.close_stdin = close
    launcher = Launcher(peer)
    outcome, calls = await run(launcher, timeout=.05)
    assert isinstance(outcome, ExecutorFailure) and outcome.error.kind == "timeout"
    assert launcher.joined and len(calls) == 1


async def test_worker_gets_remaining_absolute_deadline_without_renewal(monkeypatch):
    observed = []

    async def worker(path, remaining):
        observed.append(remaining)
        return "file text"

    transaction = claude_read.ClaudeReadTransaction(
        TaskSpec(instruction="read"), mode=ClaudeAuthMode.SUBSCRIPTION,
        model="model", effort="high",
        worker=worker, input_limit=1000, output_limit=1000, deadline=110,
    )
    transaction._io = Peer()
    transaction._state = "dispatched"
    pending = asyncio.create_task(asyncio.Event().wait())
    transaction._pending = pending
    monkeypatch.setattr(claude_read.asyncio, "get_running_loop",
                        lambda: SimpleNamespace(time=lambda: 108))
    try:
        assert await transaction._read_worker("README.md") == "file text"
        assert observed == [2]
    finally:
        pending.cancel()
        with suppress(asyncio.CancelledError):
            await pending


async def test_known_launcher_timeout_is_not_reported_as_an_exit():
    launcher = Launcher()
    launcher.result = replace(launcher.result, timed_out=True)
    outcome, _ = await run(launcher)
    assert isinstance(outcome, ExecutorFailure) and outcome.error.kind == "timeout"


async def test_public_output_is_bounded_task_text_not_private_control_metadata():
    peer = Peer(callback=False)
    original = peer.emit

    def emit(value):
        if value.get("type") == "result":
            value["result"] = "intentional private-account task output"
        original(value)

    peer.emit = emit
    outcome, _ = await run(Launcher(peer))
    assert isinstance(outcome, ExecutorSuccess)
    assert outcome.raw_reply == "intentional private-account task output"
    public = outcome.model_dump()
    assert public == {"status": "success", "raw_reply": outcome.raw_reply, "output": None,
                      "requested_model": "model", "served_model": None,
                      "usage": {"input_tokens": 1, "output_tokens": 1},
                      "rate_limit": None, "elapsed_s": outcome.elapsed_s}
    assert 0 <= outcome.elapsed_s <= 5
    assert len(outcome.raw_reply.encode()) <= claude_read.TEXT_BYTES


@pytest.mark.parametrize("timeout", [True, False, None, float("nan"), float("inf"), 0, 3600])
async def test_timeout_policy_is_exact_finite_and_below_policy_poll(timeout):
    with pytest.raises(ValueError, match="invalid Claude READ transaction parameters"):
        await run(Launcher(), timeout=timeout)


@pytest.mark.parametrize("overage", [None, False, True])
@pytest.mark.parametrize("terminal_error", [False, True])
@pytest.mark.parametrize("status", ["allowed", "allowed_warning", "rejected"])
async def test_emitted_overage_observation_is_preserved_on_success_and_refusal(
    overage, terminal_error, status,
):
    peer = Peer(callback=False, defect="terminal-error" if terminal_error else None)
    original = peer.emit

    def emit(value):
        if value.get("type") == "result":
            info = {"status": status}
            if overage is not None:
                info["isUsingOverage"] = overage
            original({"type": "rate_limit_event", "session_id": SESSION,
                      "uuid": NATIVE_UUID, "rate_limit_info": info})
        original(value)

    peer.emit = emit
    outcome, _ = await run(Launcher(peer))
    assert isinstance(outcome, ExecutorFailure if terminal_error or status == "rejected"
                      else ExecutorSuccess)
    assert outcome.rate_limit is not None
    assert outcome.rate_limit.is_using_overage is overage
    assert outcome.rate_limit.detail == {"status": status}


@pytest.mark.parametrize(("field", "value"), [
    ("duration_ms", {}), ("duration_api_ms", True), ("total_cost_usd", -1),
    ("num_turns", False), ("stop_reason", {}), ("usage", "malformed"),
    ("modelUsage", []), ("permission_denials", "malformed"),
    ("queued_turn_count", False), ("result_index", False),
    ("usage", {"input_tokens": False, "output_tokens": 1}),
    ("modelUsage", {"model": {"inputTokens": False}}),
])
async def test_terminal_metadata_is_exact_typed_and_never_coerced(field, value):
    peer = Peer(callback=False)
    original = peer.emit

    def emit(record):
        if record.get("type") == "result":
            record[field] = value
        original(record)

    peer.emit = emit
    outcome, _ = await run(Launcher(peer))
    assert isinstance(outcome, ExecutorFailure) and outcome.raw_reply is None


@pytest.mark.parametrize("field", ["duration_ms", "duration_api_ms", "num_turns", "stop_reason",
                                    "total_cost_usd", "usage", "modelUsage", "permission_denials"])
async def test_terminal_producer_metadata_cannot_be_omitted(field):
    peer = Peer(callback=False)
    original = peer.emit

    def emit(record):
        if record.get("type") == "result":
            del record[field]
        original(record)

    peer.emit = emit
    outcome, _ = await run(Launcher(peer))
    assert isinstance(outcome, ExecutorFailure)


async def test_host_instruction_is_literal_with_no_command_or_attachment_expansion():
    peer = Peer(callback=False)
    task = TaskSpec(instruction="/model other-model @private-file @server:resource")

    async def worker(path, remaining):
        pytest.fail("the literal zero-callback task grants no worker")

    outcome = await claude_read.run_read_transaction(
        Launcher(peer), ("fixed-nonvendor-peer",), task, mode=ClaudeAuthMode.SUBSCRIPTION,
        model="model", effort="high", worker=worker, guard_fds=(), timeout_s=5,
    )
    assert isinstance(outcome, ExecutorSuccess)
    assert len(peer.users) == 1
    assert peer.users[0] == {"type": "user", "uuid": peer.users[0]["uuid"],
                             "message": {"role": "user", "content": task.instruction},
                             "parent_tool_use_id": None, "client_composed": True}


@pytest.mark.parametrize("failure", [None, "post-mode", "process", "cleanup", "terminal-error"])
async def test_terminal_usage_and_measured_elapsed_survive_later_refusal(monkeypatch, failure):
    peer = Peer(callback=False, defect=failure)
    original_emit = peer.emit

    def emit(value):
        if value.get("type") == "result":
            value["usage"]["input_tokens"] = 17
            value["usage"]["output_tokens"] = 23
            value["modelUsage"]["model"]["inputTokens"] = 1700
            value["modelUsage"]["model"]["outputTokens"] = 2300
        original_emit(value)

    peer.emit = emit
    launcher = Launcher(peer)
    if failure == "process":
        launcher.result = replace(launcher.result, payload_returncode=1)
    original_exchange = launcher.exchange
    # Use an exactly representable interval on the same clock as asyncio.timeout_at.
    started_time = 256.0
    observed_time = started_time

    async def exchange(command, **arguments):
        nonlocal observed_time
        try:
            result = await original_exchange(command, **arguments)
            if failure == "cleanup":
                raise OSError("private joined teardown error")
            return result
        finally:
            observed_time = started_time + 3.25

    launcher.exchange = exchange
    with monkeypatch.context() as clock:
        clock.setattr(asyncio.get_running_loop(), "time", lambda: observed_time)
        outcome, _ = await run(launcher)
    assert isinstance(outcome, ExecutorSuccess if failure is None else ExecutorFailure)
    assert launcher.joined
    # Native terminal usage is main-loop per-turn evidence, not modelUsage totals.
    assert outcome.usage == Usage(input_tokens=17, output_tokens=23)
    assert outcome.elapsed_s == 3.25
    if failure is not None:
        assert outcome.raw_reply is None


@pytest.mark.parametrize("defect", ["user-write", "terminal-session", "terminal-uuid"])
async def test_missing_or_uncorrelated_terminal_does_not_invent_usage(defect):
    outcome, _ = await run(Launcher(Peer(callback=False, defect=defect)))
    assert isinstance(outcome, ExecutorFailure) and outcome.usage is None


@pytest.mark.parametrize(("field", "value"), [("subtype", "unknown"), ("is_error", "false")])
async def test_unrecognized_terminal_schema_does_not_publish_usage(field, value):
    peer = Peer(callback=False)
    original = peer.emit

    def emit(record):
        if record.get("type") == "result":
            record[field] = value
        original(record)

    peer.emit = emit
    outcome, _ = await run(Launcher(peer))
    assert isinstance(outcome, ExecutorFailure) and outcome.usage is None


@pytest.mark.parametrize("fragment", [1, 8192])
@pytest.mark.parametrize("no_response", [False, True])
async def test_source_api_retry_progress_reaches_one_callback_and_clean_ready(
    fragment, no_response,
):
    class RetryPeer(Peer):
        def emit(self, value):
            if value.get("type") in ("assistant", "result"):
                progress = api_retry()
                if no_response:
                    progress["no_response"] = {"waited_ms": 3, "retry_wait_ms": 5}
                super().emit(progress)
            if value.get("type") == "result":
                value["result"] = "ready"
            super().emit(value)

    launcher = Launcher(RetryPeer(fragment=fragment))
    remaining = []

    async def worker(path, budget):
        remaining.append(budget)
        launcher.peer.emit(api_retry(error_status=529, error="overloaded"))
        await asyncio.sleep(0)
        launcher.peer.emit(api_retry(attempt=99, max_retries=100, retry_delay_ms=0))
        return "file text"

    outcome, _ = await run(launcher, worker=worker)
    assert isinstance(outcome, ExecutorSuccess)
    assert outcome.raw_reply == "ready" and len(remaining) == 1 and 0 < remaining[0] <= 5
    assert len(launcher.peer.users) == launcher.peer.callback_replies == 1
    assert launcher.joined and launcher.peer.closed
    assert launcher.conversation._state == "drained" and launcher.conversation._pending is None
    assert launcher.conversation._ui_records == 0
    assert "api_retry" not in outcome.model_dump_json()
    assert b"api_retry" not in b"".join(launcher.peer.writes)


@pytest.mark.parametrize("changes", [
    {"attempt": True}, {"max_retries": 1.0}, {"retry_delay_ms": None},
    {"error_status": False}, {"error_status": "503"}, {"error": "PRIVATE-CANARY"},
    {"error": []}, {"no_response": True}, {"no_response": None},
    {"no_response": {}}, {"no_response": {"waited_ms": 1, "retry_wait_ms": True}},
    {"no_response": {"waited_ms": 1, "retry_wait_ms": 2, "PRIVATE-CANARY": 3}},
    {"uuid": "PRIVATE-CANARY"}, {"session_id": "PRIVATE-CANARY"},
    {"PRIVATE-CANARY": "PRIVATE-CANARY"},
])
async def test_api_retry_exact_shape_refuses_before_worker(changes):
    class InvalidPeer(Peer):
        def emit(self, value):
            if value.get("type") == "assistant":
                super().emit(api_retry(**changes))
            super().emit(value)

    launcher = Launcher(InvalidPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure) and calls == []
    context = assert_refusal(outcome, "api-retry")
    assert context.family.value == "system-api-retry" and context.predicate.value == "shape"
    assert context.phase.value == "body-before-callback"
    assert context.terminal_result_accepted is False
    assert "PRIVATE" not in outcome.model_dump_json()
    assert launcher.joined and launcher.conversation._pending is None


@pytest.mark.parametrize("omitted", ["attempt", "max_retries", "retry_delay_ms", "error_status",
                                     "error", "uuid", "session_id"])
async def test_api_retry_required_source_fields_cannot_be_omitted(omitted):
    class MissingPeer(Peer):
        def emit(self, value):
            if value.get("type") == "assistant":
                progress = api_retry()
                del progress[omitted]
                super().emit(progress)
            super().emit(value)

    outcome, calls = await run(Launcher(MissingPeer()))
    assert isinstance(outcome, ExecutorFailure) and calls == []
    assert assert_refusal(outcome, "api-retry").predicate.value == "shape"


async def test_api_retry_wrong_session_is_correlation_refusal_without_worker():
    class WrongSessionPeer(Peer):
        def emit(self, value):
            if value.get("type") == "assistant":
                super().emit(api_retry(session_id=NATIVE_UUID))
            super().emit(value)

    outcome, calls = await run(Launcher(WrongSessionPeer()))
    assert isinstance(outcome, ExecutorFailure) and calls == []
    assert assert_refusal(outcome, "api-retry").predicate.value == "correlation"


async def test_retry_progress_does_not_turn_terminal_error_into_success():
    class RetryPeer(Peer):
        def emit(self, value):
            if value.get("type") == "result":
                super().emit(api_retry(no_response={"waited_ms": 1, "retry_wait_ms": 2}))
            super().emit(value)

    launcher = Launcher(RetryPeer(defect="terminal-error"))
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    context = assert_refusal(outcome, "result")
    assert context.phase.value == "body-after-callback" and not context.terminal_result_accepted
    assert len(calls) == launcher.peer.callback_replies == 1
    assert launcher.joined and launcher.conversation._pending is None


@pytest.mark.parametrize("phase", ["startup", "body-before-callback", "body-after-callback",
                                   "callback-barrier", "post-result", "drain"])
@pytest.mark.parametrize("record,family,predicate", [
    ({"type": "system", "subtype": "PRIVATE-CANARY"}, "system-unknown-subtype",
     "unsupported-family"),
    ({"type": "system"}, "system-missing-subtype", "shape"),
    ({"type": "system", "subtype": ["PRIVATE-CANARY"]}, "system-invalid-subtype", "shape"),
    ({"type": "system", "subtype": "informational", "prevent_continuation": True,
      "content": "PRIVATE-CANARY"}, "system-informational", "unsupported-family"),
    ({"type": "system", "subtype": "model_refusal_no_fallback", "content": "PRIVATE-CANARY"},
     "system-model-refusal-no-fallback", "unsupported-family"),
    ({"type": "system", "subtype": "notification", "message": "PRIVATE-CANARY"},
     "system-notification", "unsupported-family"),
])
async def test_closed_system_context_binds_first_failure_across_receive_phases(
    phase, record, family, predicate,
):
    class ContextPeer(Peer):
        def emit(self, value):
            before = ((phase == "startup" and not self.users
                       and value.get("type") == "control_response")
                      or (phase == "body-before-callback" and value.get("type") == "assistant")
                      or (phase == "body-after-callback" and value.get("type") == "result")
                      or (phase == "post-result" and self.post
                          and value.get("type") == "control_response"))
            if before:
                super().emit(record)
            super().emit(value)

        async def close_stdin(self):
            if phase == "drain":
                super().emit(record)
            await super().close_stdin()

    launcher = Launcher(ContextPeer())
    worker_joined = False

    async def worker(path, remaining):
        nonlocal worker_joined
        if phase != "callback-barrier":
            return "file text"
        launcher.peer.emit(record)
        try:
            await asyncio.Event().wait()
        finally:
            worker_joined = True
            # Cleanup may observe later state. The primary refusal retains the
            # actual receive phase and result predicate captured before this await.
            launcher.conversation._terminal_result_accepted = True
            launcher.conversation._phase = claude_read.ClaudeReadReceivePhase.DRAIN

    outcome, _ = await asyncio.wait_for(run(launcher, worker=worker), 1)
    assert isinstance(outcome, ExecutorFailure) and outcome.raw_reply is None
    context = assert_refusal(outcome, "system-other")
    assert context.family.value == family and context.predicate.value == predicate
    assert context.phase.value == phase
    assert context.terminal_result_accepted == (phase in ("post-result", "drain"))
    assert worker_joined == (phase == "callback-barrier")
    assert launcher.joined and launcher.conversation._pending is None
    assert len(launcher.peer.users) <= 1 and launcher.peer.callback_replies <= 1
    assert "PRIVATE" not in outcome.model_dump_json()
    assert "PRIVATE" not in b"".join(launcher.peer.writes).decode()


@pytest.mark.parametrize("phase", ["startup", "post-result", "drain"])
async def test_source_api_retry_outside_active_turn_refuses_with_explicit_phase(phase):
    class WrongPhasePeer(Peer):
        def emit(self, value):
            if ((phase == "startup" and not self.users
                 and value.get("type") == "control_response")
                    or (phase == "post-result" and self.post
                        and value.get("type") == "control_response")):
                super().emit(api_retry())
            super().emit(value)

        async def close_stdin(self):
            if phase == "drain":
                super().emit(api_retry())
            await super().close_stdin()

    launcher = Launcher(WrongPhasePeer())
    outcome, _ = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    context = assert_refusal(outcome, "api-retry")
    assert context.phase.value == phase and context.predicate.value == "phase"
    assert context.terminal_result_accepted == (phase != "startup")
    assert launcher.joined and launcher.conversation._pending is None


def test_refusal_context_catalog_is_finite_exact_and_bounded():
    from itertools import product

    for code in claude_read.ClaudeReadRefusalCode:
        assert claude_read.known_refusal_detail(claude_read.refusal_detail(code)) is not None
    for code, family, phase, predicate in product(
        claude_read.ClaudeReadRefusalCode, claude_read.ClaudeReadRefusalFamily,
        claude_read.ClaudeReadReceivePhase, claude_read.ClaudeReadRefusalPredicate,
    ):
        context = claude_read.ClaudeReadRefusalContext(code, family, phase, predicate, False)
        detail = claude_read.refusal_detail(code, context=context)
        assert len(detail.encode("utf-8")) <= 256
        assert claude_read.parse_refusal_detail(detail) == context
    for detail in (
        "Claude READ refused [known_refusal=api-retry; family=PRIVATE; phase=startup; "
        "predicate=shape; terminal_result_accepted=false]",
        "Claude READ refused [known_refusal=api-retry; family=system-api-retry; phase=PRIVATE; "
        "predicate=shape; terminal_result_accepted=false]",
        "Claude READ refused [known_refusal=api-retry; family=system-api-retry; phase=startup; "
        "predicate=PRIVATE; terminal_result_accepted=false]",
        "Claude READ refused [known_refusal=api-retry; family=system-api-retry; phase=startup; "
        "predicate=shape; terminal_result_accepted=0]",
    ):
        assert claude_read.known_refusal_detail(detail) is None


@pytest.mark.parametrize("record,family", [
    ({"type": "system", "subtype": "model_refusal_no_fallback", "uuid": NATIVE_UUID,
      "session_id": NATIVE_UUID, "content": "PRIVATE-CANARY"},
     "system-model-refusal-no-fallback"),
    ({"type": "system", "subtype": "informational", "prevent_continuation": True,
      "uuid": [], "session_id": ["PRIVATE-CANARY"], "content": "PRIVATE-CANARY"},
     "system-informational"),
])
async def test_claimed_system_negative_is_unsupported_without_validated_envelope(record, family):
    class ClaimedNegativePeer(Peer):
        def emit(self, value):
            if value.get("type") == "result":
                super().emit(record)
            super().emit(value)

    launcher = Launcher(ClaimedNegativePeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure) and outcome.raw_reply is None
    context = assert_refusal(outcome, "system-other")
    assert context.family.value == family
    assert context.predicate.value == "unsupported-family"
    assert context.phase.value == "body-after-callback"
    assert context.terminal_result_accepted is False
    assert len(calls) == launcher.peer.callback_replies == 1
    assert launcher.joined and launcher.conversation._pending is None
    assert "PRIVATE" not in outcome.model_dump_json()


def inert_sideband(kind="permission_check_status", **changes):
    # Pinned schemas B@208364898 / B@208342936 and live producers
    # B@218905919 / B@233017979; no permission or callback result is asserted.
    fields = ({"tool_use_id": "private-tool-label", "status": "checking"}
              if kind == "permission_check_status" else {"title": "private-title"})
    return {"type": "system", "subtype": kind, "uuid": NATIVE_UUID,
            "session_id": SESSION, **fields, **changes}


@pytest.mark.parametrize("fragment", [1, 8192])
async def test_source_sidebands_cross_every_receive_without_authority(fragment):
    class SidebandPeer(Peer):
        snapshot_seen = False

        def emit(self, value):
            # A title may precede init and the authoritative startup snapshot.
            session = SESSION if self.snapshot_seen else NATIVE_UUID
            super().emit(inert_sideband("session_title_changed", session_id=session))
            super().emit(inert_sideband(session_id=session, agent_id="private-agent"))
            super().emit(value)
            if value.get("subtype") == "background_tasks_changed":
                self.snapshot_seen = True

        async def close_stdin(self):
            self.emit(inert_sideband(status="done"))
            await super().close_stdin()

    launcher = Launcher(SidebandPeer(fragment=fragment))
    observed = []

    async def worker(path, remaining):
        observed.append((path, remaining))
        launcher.peer.emit(inert_sideband(status="done"))
        await asyncio.sleep(0)
        return "file text"

    outcome, _ = await run(launcher, worker=worker)
    assert isinstance(outcome, ExecutorSuccess), outcome
    assert observed[0][0] == "README.md" and len(observed) == 1
    assert launcher.conversation._startup_session == SESSION
    assert launcher.conversation._session == SESSION
    assert launcher.conversation._ui_records == 0
    assert launcher.peer.callback_replies == len(launcher.peer.users) == 1
    assert launcher.joined and launcher.peer.closed
    assert "private" not in outcome.model_dump_json()
    assert b"private" not in b"".join(launcher.peer.writes)


@pytest.mark.parametrize("kind", ["permission_check_status", "session_title_changed"])
@pytest.mark.parametrize("damage", ["extra", "wrong-type", "missing", "session"])
async def test_source_sideband_shape_and_correlation_refuse(kind, damage):
    class DamagedPeer(Peer):
        def emit(self, value):
            if value.get("subtype") == "init":
                frame = inert_sideband(kind)
                key = "status" if kind == "permission_check_status" else "title"
                if damage == "extra":
                    frame["unknown"] = "private"
                elif damage == "wrong-type":
                    frame[key] = False
                elif damage == "missing":
                    del frame[key]
                else:
                    frame["session_id"] = NATIVE_UUID
                super().emit(frame)
            super().emit(value)

    launcher = Launcher(DamagedPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    context = assert_refusal(outcome, "system-other")
    assert context.family.value == "system-" + kind.replace("_", "-")
    assert context.predicate.value == ("correlation" if damage == "session" else "shape")
    assert not calls and launcher.peer.callback_replies == 0 and launcher.joined
    assert "private" not in outcome.model_dump_json()


@pytest.mark.parametrize("kind", ["control_request_progress", "permission_denied", "hook_response",
                                  "task_started", "mirror_error", "code_change_published"])
async def test_diagnostic_catalog_is_not_sideband_admission(kind):
    class RefusedPeer(Peer):
        def emit(self, value):
            if value.get("subtype") == "init":
                super().emit(inert_sideband(kind))
            super().emit(value)

    launcher = Launcher(RefusedPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    context = assert_refusal(outcome, "system-other")
    assert context.family.value == "system-" + kind.replace("_", "-")
    assert context.predicate.value == "unsupported-family"
    assert not calls and launcher.peer.callback_replies == 0 and launcher.joined


@pytest.mark.parametrize("kind", ["permission_check_status", "session_title_changed"])
async def test_sideband_cannot_replace_startup_background_snapshot(kind):
    class MissingSnapshotPeer(Peer):
        def emit(self, value):
            if value.get("subtype") == "background_tasks_changed":
                super().emit(inert_sideband(kind))
                self.closed = True  # Deterministic EOF; no snapshot can arrive.
                return
            super().emit(value)

    launcher = Launcher(MissingSnapshotPeer())
    outcome, calls = await run(launcher)
    assert isinstance(outcome, ExecutorFailure)
    assert not calls and not launcher.peer.users and launcher.peer.callback_replies == 0
    assert launcher.conversation._startup_session is None and launcher.joined


def test_every_pinned_driver_family_reaches_the_closed_reader_context():
    from scripts.ops import read_attempt_evidence

    from constructicon.core.claude_read_observation import _SYSTEM_FAMILIES

    async def worker(path, remaining):
        raise AssertionError("diagnostic projection must not execute work")

    transaction = claude_read.ClaudeReadTransaction(
        TaskSpec(instruction="read"), mode=ClaudeAuthMode.SUBSCRIPTION,
        model="model", effort="high",
        worker=worker, input_limit=1000, output_limit=1000, deadline=1,
    )
    # Exercise the actual first-failure binder and public grammar for all labels,
    # including the longest code/phase/predicate combination; no raw field survives.
    transaction._phase = claude_read.ClaudeReadReceivePhase.BODY_AFTER_CALLBACK
    transaction._calls_completed = 1
    transaction._terminal_result_accepted = True
    for subtype, family in _SYSTEM_FAMILIES.items():
        refused = transaction._refused(
            claude_read.ClaudeReadRefusalCode.BARRIER_CONTROL_REQUEST,
            {"type": "system", "subtype": subtype, "private": "private-value"},
            predicate=claude_read.ClaudeReadRefusalPredicate.UNSUPPORTED_FAMILY,
        )
        assert refused.context.family is family
        detail = claude_read.refusal_detail(refused.code, context=refused.context)
        assert len(detail.encode("utf-8")) <= 256 and "private" not in detail
        assert claude_read.parse_refusal_detail(detail) == refused.context
        parsed = read_attempt_evidence.refusal_context(detail)
        assert parsed is not None
        _, public = parsed
        assert public["family"] == family.value
        assert public["terminal_result_accepted"] is True


@pytest.mark.parametrize("ending", ["eof", "negative", "cancel"])
async def test_wait_progress_during_worker_never_hides_failure_or_cancellation(ending):
    peer = Peer()
    entered = asyncio.Event()

    async def worker(path, remaining):
        entered.set()
        peer.emit(inert_sideband(status="done"))
        if ending == "eof":
            peer.closed = True
            peer.ready.set()
        elif ending == "negative":
            peer.emit({"type": "system", "subtype": "permission_denied"})
        await asyncio.Event().wait()

    launcher = Launcher(peer)
    pending = asyncio.create_task(run(launcher, worker=worker))
    await entered.wait()
    if ending == "cancel":
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
    else:
        outcome, _ = await pending
        assert isinstance(outcome, ExecutorFailure) and outcome.raw_reply is None
    assert peer.callback_replies == 0 and launcher.joined


@pytest.mark.parametrize("seam", ["direct", "wrapped", "group"])
async def test_direct_worker_code_survives_joined_launcher_wrap_only(seam):
    from constructicon.core.errors import ContractViolation
    from constructicon.core.refusal import RefusalCode

    async def worker(path, remaining):
        error = ContractViolation("private worker detail", refusal=(
            RefusalCode.CALLBACK_WORKER_NONZERO,))
        if seam == "group":
            raise ExceptionGroup("opaque cleanup", [error])
        raise error

    class JoinedLauncher(Launcher):
        async def exchange(self, command, **kwargs):
            try:
                return await super().exchange(command, **kwargs)
            except claude_read._Refused as error:
                if seam == "wrapped":
                    raise ProcessExchangeError(self.result) from error
                raise

    launcher = JoinedLauncher(Peer())
    outcome, _ = await run(launcher, worker=worker)
    assert isinstance(outcome, ExecutorFailure) and launcher.joined
    assert outcome.error.refusal == (() if seam == "group" else (
        RefusalCode.CALLBACK_WORKER_NONZERO,))
    assert "private worker detail" not in outcome.error.detail
