"""The pure Codex operator protocol: framing, requests, the mode gate, decode.

Cross-platform, credential-free, and with no process anywhere (I7). Every
account reply here is scripted; nothing in this file reaches a vendor.
"""

import ast
import inspect
import json
from dataclasses import replace

import pytest

from constructicon.core.errors import ContractViolation
from constructicon.core.executor import TaskSpec, Usage
from constructicon.core.grants import EffectiveGrants, ModelSelection, Posture
from constructicon.substrate.executors import codex_protocol
from constructicon.substrate.executors.codex_protocol import (
    ACCOUNT_NAMESPACE,
    ACCOUNT_NOTICE_FAULT,
    ACCOUNT_TYPE_KEY,
    DAMAGE_REASONS,
    DAMAGE_REPEATED_KEY,
    DETAIL_CHARS,
    EVIDENCE_BYTES,
    FIRST_ERROR_CHARS,
    IDENTITY_FAULT,
    NAMEABLE_VALUE,
    NO_ACCOUNT_FAULT,
    NO_IDENTITY_FAULT,
    NO_PLAN_FAULT,
    NO_RESULT_FAULT,
    NUMBER_CHARS,
    PLAN_TYPE_KEY,
    PROVIDER_FLAG_KEY,
    PROVIDER_OVERRIDE_FAULT,
    READ_WINDOW,
    RECORD_BYTES,
    TRANSCRIPT_CHARS,
    UNSEALED_BACKEND_FAULT,
    ExpectedAccount,
    RecordDamaged,
    RecordStream,
    TurnObservation,
    account_change_faults,
    account_faults,
    account_identity,
    account_notice_faults,
    account_read_request,
    decode_turn,
    encode_record,
    initialize_request,
    initialized_notification,
    is_terminal_record,
    is_turn_evidence,
    named_method,
    named_value,
    observe_turn,
    parse_record,
    rate_limit_of,
    spend_reading,
    split_records,
    thread_start_request,
    turn_request,
    unavailable_outcome,
)

THREAD = "thread-n2"
TURN = "turn-n2"
EMAIL = "operator@example.invalid"
ACCOUNT_ID = "acct-planted-identity"
MANAGED = {ACCOUNT_TYPE_KEY: "chatgpt", "email": EMAIL, PLAN_TYPE_KEY: "pro"}
ROUTING = {"chatgptAccountId": ACCOUNT_ID, "backendOrigin": "https://chatgpt.com",
           "accountRoutingOverride": "NO_CONSTRAINT"}
"""The pinned ``WorkspaceRouting``: with the email, it names the account."""


def managed(**account):
    """A clean managed reading's result: the account, its workspace, OpenAI auth."""
    return {"account": {**MANAGED, **account}, "requiresOpenaiAuth": True,
            "workspaceRouting": ROUTING}


IDENTITY = account_identity({"result": managed()})
EXPECTED = ExpectedAccount(plan_type="pro", identity=IDENTITY)


def codex_bucket(**changes):
    """The pinned ``RateLimitSnapshot`` shape (``v2/account.rs:565-575``), clean."""

    bucket = {
        "limitId": "codex", "limitName": "Codex " + EMAIL,
        "primary": {"usedPercent": 3, "windowDurationMins": 300, "resetsAt": 1},
        "secondary": {"usedPercent": 1, "windowDurationMins": 10080, "resetsAt": 2},
        "credits": {"hasCredits": False, "unlimited": False, "balance": None},
        "individualLimit": None, "spendControlReached": None, "planType": "pro",
        "rateLimitReachedType": None,
    }
    bucket.update(changes)
    return bucket


def spend_result(**changes):
    """A whole ``GetAccountRateLimitsResponse`` whose Codex bucket is ``changes``."""

    bucket = codex_bucket(**changes)
    return {
        "rateLimits": bucket, "rateLimitsByLimitId": {"codex": bucket},
        "rateLimitResetCredits": {"availableCount": 1, "credits": None},
        "accountId": ACCOUNT_ID, "rateLimitUpsell": {"message": EMAIL},
    }


CLEAN_SPEND = spend_result()

GRANTS = EffectiveGrants(
    posture=Posture.READ,
    model_selection=ModelSelection(kind="explicit", model="gpt-5.6-sol"),
    effort="low",
    allowed_tools=(),
    env_allowlist=(),
    network="allow",
    timeout_s=600,
)


class Facts:
    """A ProcessFacts double: read-only members, exactly as ProcessResult has."""

    def __init__(
        self,
        *,
        returncode: int = 0,
        payload_returncode: int | None = 0,
        timed_out: bool = False,
        bound_exceeded: str | None = None,
        elapsed_s: float = 1.5,
        stderr: bytes = b"",
    ) -> None:
        self._facts = (returncode, payload_returncode, timed_out, bound_exceeded,
                       elapsed_s, stderr)

    @property
    def returncode(self):
        return self._facts[0]

    @property
    def payload_returncode(self):
        return self._facts[1]

    @property
    def timed_out(self):
        return self._facts[2]

    @property
    def bound_exceeded(self):
        return self._facts[3]

    @property
    def elapsed_s(self):
        return self._facts[4]

    @property
    def stderr(self):
        return self._facts[5]


def account_reply(identifier=1, *, account=None, flag=True, present=True, routing=ROUTING):
    result = {"requiresOpenaiAuth": flag, "workspaceRouting": routing}
    if present:
        result["account"] = account
    return {"id": identifier, "result": result}


def record(value):
    return encode_record(value).removesuffix(b"\n")


def agent_message(text, *, identifier="msg-1"):
    """The pinned ``ThreadItem::AgentMessage``, its nullable fields serialized."""
    return {"type": "agentMessage", "id": identifier, "text": text, "phase": None,
            "memoryCitation": None, "delivery": None, "questions": None}


def completed(*, thread=THREAD, turn=TURN, status="completed", answer="done", **fields):
    """The pinned ``turn/completed``: the last agent message as the summary, or none."""
    items = {"items": [agent_message(answer)], "itemsView": "summary"} if answer is not None \
        else {"items": [], "itemsView": "notLoaded"}
    return {"method": "turn/completed", "params": {
        "threadId": thread, "turn": {
            "id": turn, **items, "status": status, "error": None,
            "startedAt": 1, "completedAt": 2, "durationMs": 1000, **fields,
        },
    }}


def usage_update(*, input_tokens=7, output_tokens=3, thread=THREAD, turn=TURN):
    """The pinned ``thread/tokenUsage/updated``; ``total`` is the thread's running sum."""
    def breakdown(scale):
        return {"totalTokens": (input_tokens + output_tokens) * scale,
                "inputTokens": input_tokens * scale, "cachedInputTokens": 0,
                "cacheWriteInputTokens": 0, "outputTokens": output_tokens * scale,
                "reasoningOutputTokens": 0}
    return {"method": "thread/tokenUsage/updated", "params": {
        "threadId": thread, "turnId": turn,
        "tokenUsage": {"total": breakdown(1), "last": breakdown(1), "modelContextWindow": None},
    }}


def rerouted(to_model, *, thread=THREAD, turn=TURN):
    return {"method": "model/rerouted", "params": {
        "threadId": thread, "turnId": turn, "fromModel": "gpt-6.1-sol", "toModel": to_model,
        "reason": "highRiskCyberActivity",
    }}


def item_completed(item, *, thread=THREAD, turn=TURN):
    return {"method": "item/completed", "params": {
        "item": item, "threadId": thread, "turnId": turn, "completedAtMs": 1,
    }}


def folded(records, **kwargs):
    return observe_turn(records, thread_id=THREAD, turn_id=TURN, **kwargs)


# --- framing -----------------------------------------------------------------


def test_the_protocol_module_never_reaches_a_launcher_or_the_platform():
    """Process facts arrive structurally, so this module stays pure and portable."""
    source = inspect.getsource(codex_protocol)
    assert "executors.linux" not in source and "LinuxLauncher" not in source
    assert "acquisition_guard" not in source
    assert "\nimport asyncio" not in source and "\nimport os" not in source
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert all(
        module in {"json", "__future__", "collections.abc", "dataclasses", "typing"}
        or module.startswith("constructicon.core.")
        for module in imported
    ), imported


def test_records_split_on_boundaries_and_a_short_read_makes_progress():
    stream = RecordStream()
    first = encode_record({"method": "one"})
    second = encode_record({"method": "two"})
    whole = first + second
    seen = []
    for index in range(0, len(whole), 7):  # deliberately smaller than a record
        seen.extend(stream.feed(whole[index:index + 7]))
    assert seen == [first.removesuffix(b"\n"), second.removesuffix(b"\n")]
    assert stream.damage is None and not stream.pending


def test_every_clamped_read_stays_inside_the_launchers_window_and_the_budget():
    stream = RecordStream()
    assert stream.next_read() == READ_WINDOW <= 8192
    stream.feed(b"x" * (RECORD_BYTES - 3))
    assert stream.next_read() == 3
    assert stream.damage is None


def test_an_oversized_record_is_damage_rather_than_an_exception():
    stream = RecordStream()
    assert stream.feed(b"x" * RECORD_BYTES) == []
    assert stream.damage is not None
    # The clamped read argument can never become zero after the ceiling is hit.
    assert 1 <= stream.next_read() <= READ_WINDOW


def test_a_stream_ending_inside_a_record_is_refused_not_accepted():
    stream = RecordStream()
    assert stream.feed(b'{"method": "partial"') == []
    assert stream.feed(b"") == []
    assert stream.damage is not None


def test_split_records_consumes_only_complete_lines():
    buffer = bytearray(b"a\nb\nincomplete")
    assert split_records(buffer) == [b"a", b"b"]
    assert bytes(buffer) == b"incomplete"


DEEP_RECORD = ("[" * 4000 + "]" * 4000).encode()
"""Thousands of nested arrays: far inside the record ceiling, yet the decoder
exhausts the stack on it. ``RecursionError`` is neither a ``ValueError`` nor a
``UnicodeError``, which is how it used to escape every parse site."""


@pytest.mark.parametrize("line", [
    DEEP_RECORD,
    b"{not json",
    b'{"method": "\xff\xfe"}',
    b'{"a": 1, "a": 2}',
], ids=["pathological", "malformed", "not-utf8", "duplicate-keys"])
def test_every_decoder_failure_is_one_damage_type(line):
    with pytest.raises(RecordDamaged) as damaged:
        parse_record(line)
    assert str(damaged.value) in DAMAGE_REASONS


@pytest.mark.parametrize("key,leak", [
    (EMAIL, EMAIL),
    ("k" * 100_000, "k" * 100_000),
], ids=["operator-string", "oversized"])
def test_a_duplicated_key_is_classified_never_quoted(key, leak):
    """A duplicated key is wire content, and the decoder reports it by name.

    Classified rather than truncated: truncation still publishes the first
    characters, and an email fits inside them.
    """
    line = ('{"method": "turn/delta", "' + key + '": 1, "' + key + '": 2}').encode()
    with pytest.raises(RecordDamaged) as damaged:
        parse_record(line)
    assert str(damaged.value) == DAMAGE_REPEATED_KEY

    observation = folded([line, record(completed())])
    assert observation.malformed_records == 1
    assert leak not in (observation.first_error or "")
    assert DAMAGE_REPEATED_KEY in (observation.first_error or "")
    outcome = decode_turn(observation, Facts(), requested_model=None)
    assert leak not in json.dumps(outcome.model_dump(mode="json"))


def test_the_duplicate_key_literal_is_pinned_to_the_decoders_wording():
    """``_damage_reason`` reads our own message; a reword degrades, never leaks."""
    with pytest.raises(RecordDamaged) as damaged:
        parse_record(b'{"a": 1, "a": 2}')
    assert str(damaged.value) == DAMAGE_REPEATED_KEY


def test_a_valid_record_decodes_and_keeps_its_shape_checks_with_the_caller():
    assert parse_record(b'{"method": "x"}') == {"method": "x"}
    # A non-object is not damage here; each caller decides what shape it needs.
    assert parse_record(b'"just a string"') == "just a string"


def test_a_pathological_record_escapes_no_parse_site():
    assert is_terminal_record(DEEP_RECORD, thread_id=THREAD, turn_id=TURN) is False
    observation = folded([DEEP_RECORD, record(completed())])
    assert observation.malformed_records == 1 and observation.first_error is not None
    assert observation.terminal


def test_an_oversized_outbound_record_is_refused_before_it_is_sent():
    with pytest.raises(ContractViolation):
        encode_record({"method": "x", "params": {"text": "y" * RECORD_BYTES}})


# --- requests ----------------------------------------------------------------


def test_initialize_never_requests_the_experimental_capability():
    request = initialize_request(1, client="constructicon", version="0")
    assert b"experimentalApi" not in encode_record(request)
    assert request["params"]["capabilities"] == {}
    assert initialized_notification() == {"method": "initialized"}


def test_account_read_observes_and_never_causes_a_refresh():
    assert b'"refreshToken":false' in encode_record(account_read_request(4)).replace(b" ", b"")
    assert account_read_request(4)["params"] == {"refreshToken": False}


def test_account_read_requests_refresh_only_when_explicitly_selected():
    assert account_read_request(4, request_refresh=True) == {
        "id": 4, "method": "account/read", "params": {"refreshToken": True},
    }
    assert account_read_request(4, request_refresh=False) == account_read_request(4)


@pytest.mark.parametrize("value", [0, 1, None, "true"])
def test_account_refresh_selector_is_exactly_boolean(value):
    with pytest.raises(ContractViolation, match="boolean"):
        account_read_request(4, request_refresh=value)


def test_neither_session_request_can_carry_a_model_or_a_provider():
    started = thread_start_request(2, cwd="/tmp")
    turn = turn_request(3, thread_id=THREAD, task=TaskSpec(instruction="x"), grants=GRANTS)
    for request in (started, turn):
        assert not {"model", "modelProvider"} & set(request["params"])
        assert b"modelProvider" not in encode_record(request)
    assert set(turn["params"]) == {"threadId", "input"}


def test_the_account_namespace_is_the_wire_prefix():
    assert ACCOUNT_NAMESPACE == "account/"
    assert account_read_request(1)["method"].startswith(ACCOUNT_NAMESPACE)


def test_a_thread_never_opts_into_an_approval_policy():
    """The field is experimental-nested at the pin and this adapter never opts in."""
    started = thread_start_request(2, cwd="/tmp")
    assert set(started["params"]) == {"cwd", "sandbox", "ephemeral"}
    assert b"approvalPolicy" not in encode_record(started)


def test_a_provider_override_field_is_refused_structurally():
    with pytest.raises(ContractViolation):
        codex_protocol._sealed({"id": 1, "method": "thread/start", "params": {
            "cwd": "/tmp", "modelProvider": "somewhere-else",
        }})


def test_a_turn_requires_the_explicit_sealed_model_even_though_it_never_sends_it():
    backend_default = GRANTS.model_copy(
        update={"model_selection": ModelSelection(kind="backend_default")},
    )
    with pytest.raises(ContractViolation):
        turn_request(3, thread_id=THREAD, task=TaskSpec(instruction="x"), grants=backend_default)


# --- the mode gate -----------------------------------------------------------


def test_a_clean_managed_reply_is_accepted():
    assert account_faults(account_reply(account=MANAGED), EXPECTED) == ()


@pytest.mark.parametrize("reply", [
    {"id": 1, "error": {"code": -32603, "message": "internal"}},
    {"id": 1},
    "not an object",
    {"id": 1, "result": []},
], ids=["error", "no-result", "not-an-object", "result-is-not-an-object"])
def test_an_error_or_missing_result_refuses(reply):
    assert account_faults(reply, EXPECTED) == (NO_RESULT_FAULT,)


def test_a_null_account_refuses_without_naming_a_cause():
    assert account_faults(account_reply(account=None), EXPECTED) == (NO_ACCOUNT_FAULT,)
    # A null account has at least four distinct causes at the pin; the message
    # must not pick one of them.
    assert "log" not in NO_ACCOUNT_FAULT and "expire" not in NO_ACCOUNT_FAULT


def test_a_missing_account_field_refuses_exactly_as_a_null_one_does():
    assert account_faults(account_reply(present=False), EXPECTED) == (NO_ACCOUNT_FAULT,)


@pytest.mark.parametrize("kind", ["apiKey", "amazonBedrock"])
def test_an_api_or_cloud_credential_refuses(kind):
    reply = account_reply(account={ACCOUNT_TYPE_KEY: kind, PLAN_TYPE_KEY: "pro"})
    faults = account_faults(reply, EXPECTED)
    assert len(faults) == 1 and kind in faults[0]


@pytest.mark.parametrize("flag", [False, None, "true", 1], ids=["false", "absent", "text", "one"])
def test_a_provider_override_refuses_independently_of_the_account(flag):
    reply = account_reply(account=MANAGED, flag=flag, present=True)
    if flag is None:
        del reply["result"][PROVIDER_FLAG_KEY]
    assert account_faults(reply, EXPECTED) == (PROVIDER_OVERRIDE_FAULT,)


def test_a_null_account_and_a_provider_override_are_both_named():
    reply = account_reply(account=None, flag=False)
    assert account_faults(reply, EXPECTED) == (NO_ACCOUNT_FAULT, PROVIDER_OVERRIDE_FAULT)


def test_a_missing_plan_fact_refuses():
    reply = account_reply(account={ACCOUNT_TYPE_KEY: "chatgpt", "email": EMAIL})
    assert account_faults(reply, EXPECTED) == (NO_PLAN_FAULT,)


@pytest.mark.parametrize("change", [
    {"email": None}, {"email": ""}, {"email": 7}, {"routing": None},
    {"routing": {**ROUTING, "chatgptAccountId": ""}},
    {"routing": {**ROUTING, "chatgptAccountId": 7}},
], ids=["null-email", "empty-email", "non-string-email", "no-routing", "empty-workspace",
        "non-string-workspace"])
def test_an_account_the_wire_does_not_name_refuses(change):
    """Fail-closed: nothing identifies the login and workspace, so nothing binds."""
    routing = change.pop("routing", ROUTING)
    reply = account_reply(account={**MANAGED, **change}, routing=routing)
    assert account_identity(reply) is None
    faults = account_faults(reply, EXPECTED)
    assert faults[:1] == (NO_IDENTITY_FAULT,), faults
    assert EMAIL not in " ".join(faults) and ACCOUNT_ID not in " ".join(faults)


@pytest.mark.parametrize("change", [
    {"email": "another@example.invalid"},
    {"routing": {**ROUTING, "chatgptAccountId": "acct-other"}},
], ids=["another-login", "another-workspace"])
def test_another_account_than_the_sealed_one_refuses(change):
    routing = change.pop("routing", ROUTING)
    reply = account_reply(account={**MANAGED, **change}, routing=routing)
    assert account_identity(reply) not in (None, IDENTITY)
    assert account_faults(reply, EXPECTED) == (IDENTITY_FAULT,)
    # Qualification seals whichever account it first reads.
    assert account_faults(reply, ExpectedAccount(plan_type="pro")) == ()


def test_the_identity_is_a_digest_of_both_facts_and_names_neither():
    reply = account_reply(account=MANAGED)
    identity = account_identity(reply)
    assert identity == IDENTITY and EMAIL not in identity.root and ACCOUNT_ID not in identity.root
    assert identity == account_identity(account_reply(7, account=dict(MANAGED)))


def test_the_seal_is_one_token_and_reads_back_exactly():
    assert ExpectedAccount.from_seal(EXPECTED.seal) == EXPECTED
    assert EXPECTED.seal == f"pro/{IDENTITY.root}"


@pytest.mark.parametrize("token", [
    "pro", f"/{'0' * 64}", "pro/", "pro/sha256:" + "0" * 63, "pro/sha256:" + "G" * 64,
    f"pro/{'x'}/sha256:{'0' * 64}", f"pro/md5:{'0' * 64}",
], ids=["no-identity", "no-plan", "empty-identity", "short", "not-hex", "two-slashes", "md5"])
def test_a_malformed_seal_is_refused(token):
    with pytest.raises(ValueError):
        ExpectedAccount.from_seal(token)


@pytest.mark.parametrize("expected", [
    ExpectedAccount(plan_type="pro"),
    ExpectedAccount(plan_type="pro", alternatives=("prolite",), identity=IDENTITY),
], ids=["unsealed", "qualifying"])
def test_only_a_sealed_account_has_a_seal(expected):
    with pytest.raises(ValueError, match="only a sealed account"):
        _ = expected.seal


def routed(routing):
    reply = account_reply(account=MANAGED)
    reply["result"]["workspaceRouting"] = routing
    return reply


@pytest.mark.parametrize("routing", [
    {"chatgptAccountId": ACCOUNT_ID, "backendOrigin": "https://chatgpt.com",
     "accountRoutingOverride": "NO_CONSTRAINT"},
    {"chatgptAccountId": ACCOUNT_ID, "backendOrigin": "https://chatgpt.com",
     "accountRoutingOverride": "us_cr"},
], ids=["sealed", "sealed-with-residency"])
def test_a_reading_routed_to_the_sealed_backend_passes(routing):
    assert account_faults(routed(routing), EXPECTED) == ()


@pytest.mark.parametrize("routing", [
    {"chatgptAccountId": ACCOUNT_ID, "backendOrigin": "https://eu.chatgpt.example",
     "accountRoutingOverride": "NO_CONSTRAINT"},
    {"chatgptAccountId": ACCOUNT_ID, "backendOrigin": "https://chatgpt.com/",
     "accountRoutingOverride": "NO_CONSTRAINT"},
    {"chatgptAccountId": ACCOUNT_ID, "backendOrigin": "http://chatgpt.com",
     "accountRoutingOverride": "NO_CONSTRAINT"},
    {"chatgptAccountId": ACCOUNT_ID, "backendOrigin": "https://chatgpt.com",
     "accountRoutingOverride": "elsewhere"},
    {"chatgptAccountId": ACCOUNT_ID, "backendOrigin": "https://chatgpt.com"},
    {"chatgptAccountId": ACCOUNT_ID, "backendOrigin": "https://chatgpt.com",
     "accountRoutingOverride": []},
    "https://chatgpt.com",
], ids=["other-origin", "trailing-slash", "plain-http", "unknown-override", "no-override",
        "unhashable-override", "not-an-object"])
def test_a_reading_routed_anywhere_else_stops_the_session(routing):
    """Decision 2: an unsealed backend stops the session; the origin is never named.
    A routing that is no object also names no workspace, so nothing binds either."""
    faults = account_faults(routed(routing), EXPECTED)
    assert faults == ((NO_IDENTITY_FAULT,) if isinstance(routing, str) else ()) + (
        UNSEALED_BACKEND_FAULT,)
    assert all("example" not in fault and ACCOUNT_ID not in fault for fault in faults)


def test_a_different_plan_refuses():
    reply = account_reply(account={**MANAGED, PLAN_TYPE_KEY: "free"})
    faults = account_faults(reply, EXPECTED)
    assert len(faults) == 1 and "free" in faults[0] and "pro" in faults[0]


def test_the_expected_plan_is_required_so_a_lapse_to_free_cannot_pass():
    with pytest.raises(TypeError):
        ExpectedAccount()  # type: ignore[call-arg]
    with pytest.raises(ValueError):
        ExpectedAccount(plan_type="  ")


def test_the_gate_cannot_separate_the_chatgpt_credential_variants():
    """The screen's finding, asserted so a later "fix" would be noticed.

    Four pinned credential variants collapse onto one wire account shape, so a
    managed session and an externally supplied one can be identical bytes. The
    gate says nothing about which is in use, and must not start guessing: the
    precise carrier is the deprecated operation this adapter excludes.

    ``account/updated`` is another carrier: it states ``authMode`` itself, and
    decision 1 of M8-N5-state-review.md admits it only as ``"chatgpt"``. That is
    matching a notice's own claim exactly, not inferring one from the reading,
    which still never reads a mode.
    """
    managed = account_reply(account=MANAGED)
    external = account_reply(account=dict(MANAGED))
    assert encode_record(managed) == encode_record(external)
    assert account_faults(managed, EXPECTED) == account_faults(external, EXPECTED) == ()
    assert "getAuthStatus" not in inspect.getsource(codex_protocol)
    assert "authMode" not in inspect.getsource(account_faults)


def test_a_wire_value_reaches_a_public_detail_only_when_it_is_short_and_lexical():
    assert named_value("pro") == "'pro'" and named_value("free") == "'free'"
    assert named_value("apiKey") == "'apiKey'"
    assert named_value(None) == "absent" and named_value(True) == "True"
    assert named_value("x" * (NAMEABLE_VALUE + 1)) == "a str value"
    assert named_value({"email": EMAIL}) == "a dict value"
    assert named_value([EMAIL]) == "a list value"
    assert named_value("has space") == "a str value"
    # A method carries "/" by construction, so it has its own bounded form;
    # sharing the value charset would make every real method unnameable and
    # strip the account refusal of its only specificity.
    assert named_method("account/updated") == "'account/updated'"
    assert named_value("account/updated") == "a str value"
    assert named_method("account/" + "m" * 200) == "a str value"
    assert named_method({"email": EMAIL}) == "a dict value"


@pytest.mark.parametrize("account,leak", [
    ({ACCOUNT_TYPE_KEY: {"chatgpt": {"email": EMAIL}}, PLAN_TYPE_KEY: "pro"}, EMAIL),
    ({ACCOUNT_TYPE_KEY: "chatgpt", PLAN_TYPE_KEY: "p" * 200_000}, "p" * 200_000),
], ids=["nested-type", "oversized-plan"])
def test_no_unbounded_wire_value_reaches_a_public_fault_detail(account, leak):
    faults = account_faults(account_reply(account=account), EXPECTED)
    joined = "; ".join(faults)
    assert faults and leak not in joined
    assert len(joined) < 512


def test_a_changed_reading_reports_a_type_rather_than_an_object():
    after = account_reply(account={ACCOUNT_TYPE_KEY: {"nested": EMAIL}, PLAN_TYPE_KEY: "pro"})
    faults = account_change_faults(account_reply(account=MANAGED), after)
    joined = "; ".join(faults)
    assert faults and EMAIL not in joined and "a dict value" in joined


def test_the_account_notice_fault_classifies_its_wire_method():
    long = "account/" + "m" * 200
    detail = ACCOUNT_NOTICE_FAULT.format(method=named_method(long))
    assert long not in detail and len(detail) < 200
    named = ACCOUNT_NOTICE_FAULT.format(method=named_method("account/updated"))
    assert "account/updated" in named


def test_two_agreeing_readings_carry_no_change_fault():
    reply = account_reply(account=MANAGED)
    assert account_change_faults(reply, account_reply(2, account=MANAGED)) == ()
    assert account_change_faults(reply, reply) == ()


@pytest.mark.parametrize("after,named", [
    (account_reply(account={**MANAGED, ACCOUNT_TYPE_KEY: "apiKey"}), "type"),
    (account_reply(account={**MANAGED, PLAN_TYPE_KEY: "free"}), "plan"),
    (account_reply(account=MANAGED, flag=False), "authentication"),
    (account_reply(account=None), "type"),
], ids=["type", "plan", "provider", "vanished"])
def test_a_reading_that_differs_from_the_pre_turn_one_refuses(after, named):
    faults = account_change_faults(account_reply(account=MANAGED), after)
    assert faults and any(named in fault for fault in faults)


# --- observing one turn ------------------------------------------------------


def test_a_clean_turn_reports_only_what_the_stream_emitted():
    observation = folded([
        record({"method": "turn/delta", "params": {"threadId": THREAD}}),
        record(completed(answer=None)),
    ])
    assert observation.terminal and observation.first_error is None
    assert observation.malformed_records == 0
    # I4: nothing was emitted, so nothing is inferred.
    assert observation.served_model is None
    assert observation.usage is None and observation.rate_limit is None
    assert observation.output is None
    assert "turn/delta" in observation.raw


def test_the_answer_usage_and_reroute_come_from_the_pinned_events():
    observation = folded([
        record(usage_update(input_tokens=5, output_tokens=1)),
        record(rerouted("gpt-6-sol")),
        record(usage_update(input_tokens=11, output_tokens=3)),
        record(completed(answer="the answer")),
    ])
    assert observation.output == "the answer" and observation.first_error is None
    # The last total is the turn's; the last reroute is the served model.
    assert observation.usage == Usage(input_tokens=11, output_tokens=3)
    assert observation.served_model == "gpt-6-sol"


def test_the_old_turn_fields_are_never_read():
    """``Turn`` has no ``output``, ``model`` or ``usage`` (``v2/thread_data.rs:366``)."""
    observation = folded([record(completed(
        answer=None, output={"summary": "done"}, model="gpt-5.6-sol",
        usage={"inputTokens": 11, "outputTokens": 3},
    ))])
    assert observation.output is None and observation.served_model is None
    assert observation.usage is None


def test_a_synthesized_total_makes_the_usage_unknown_not_zero():
    """``fill_to_context_window`` (``protocol.rs:2316``) replaces the measured total
    with the context window and every other count zero: a report, not damage."""
    observation = folded([
        record(usage_update(input_tokens=11, output_tokens=3)),
        record(usage_total(totalTokens=272000, inputTokens=0, cachedInputTokens=0,
                           cacheWriteInputTokens=0, outputTokens=0, reasoningOutputTokens=0)),
        record(completed(status="failed", answer=None)),
    ])
    assert observation.usage is None
    assert observation.malformed_records == 0
    assert observation.first_error == "the turn reported status 'failed'"


def test_an_initialized_zero_total_is_no_measurement():
    """With no prior usage the client initializes a zero total
    (``session/mod.rs:4861``): every model request has input, so no input is no
    measurement, and the usage is unknown rather than a false zero."""
    observation = folded([
        record(usage_total(totalTokens=0, inputTokens=0, outputTokens=0)), record(completed()),
    ])
    assert observation.usage is None and observation.malformed_records == 0


def test_a_compaction_makes_the_turns_usage_unknown():
    """A compaction's own request is not added to the total
    (``compact_remote_v2.rs:319``), so every later total is incomplete too."""
    observation = folded([
        record(usage_update(input_tokens=11, output_tokens=3)),
        record(item_completed({"type": "contextCompaction", "id": "c1"})),
        record(usage_update(input_tokens=20, output_tokens=5)),
        record(completed()),
    ])
    assert observation.usage is None and observation.first_error is None
    assert '"contextCompaction"' in observation.raw


@pytest.mark.parametrize("item", [
    {"type": "contextCompaction"}, {"type": "contextCompaction", "id": ""},
    {"type": "contextCompaction", "id": 7},
], ids=["no-id", "empty-id", "non-string-id"])
def test_a_malformed_compaction_is_damage_and_clears_nothing(item):
    observation = folded([
        record(usage_update(input_tokens=11, output_tokens=3)),
        record(item_completed(item)), record(completed()),
    ])
    assert observation.usage == Usage(input_tokens=11, output_tokens=3)
    assert observation.malformed_records == 1
    assert "item/completed" in (observation.first_error or "")


def test_another_turns_compaction_is_damage_not_this_turns_fact():
    observation = folded([
        record(usage_update(input_tokens=11, output_tokens=3)),
        record(item_completed({"type": "contextCompaction", "id": "c1"}, turn="another-turn")),
        record(completed()),
    ])
    assert observation.usage == Usage(input_tokens=11, output_tokens=3)
    assert observation.malformed_records == 1


def test_no_reroute_means_the_served_model_is_unknown_never_the_requested_one():
    observation = folded([record(usage_update()), record(completed())])
    outcome = decode_turn(observation, Facts(), requested_model="gpt-6.1-sol")
    assert outcome.status == "success" and outcome.served_model is None


@pytest.mark.parametrize("required", [True, False])
@pytest.mark.parametrize("answer", [None, ""])
def test_a_completed_turn_without_an_answer_is_damage_only_where_one_is_required(
    required, answer,
):
    """The READ rule: a completed turn answers with non-empty text. A WRITE turn
    may complete without prose (``notLoaded``), and that is not damage."""
    observation = observe_turn(
        [record(completed(answer=answer))], thread_id=THREAD, turn_id=TURN,
        answer_required=required,
    )
    assert observation.terminal and observation.output is None
    assert (observation.first_error == "the completed turn carries no answer") is required


@pytest.mark.parametrize("items", [
    {"items": [agent_message("a"), agent_message("b")], "itemsView": "summary"},
    {"items": [{"type": "userMessage", "id": "u", "content": []}], "itemsView": "summary"},
    {"items": [{**agent_message("a"), "text": 7}], "itemsView": "summary"},
    {"items": [agent_message("a")], "itemsView": "full"},
    {"items": [agent_message("a")], "itemsView": "notLoaded"},
    {"items": None, "itemsView": "summary"},
    {"itemsView": "summary"},
])
def test_terminal_items_that_are_not_the_pinned_summary_are_damage(items):
    turn = completed(answer=None)
    turn["params"]["turn"].update(items)
    observation = folded([record(turn)])
    assert observation.terminal and observation.output is None
    assert observation.first_error == "the terminal items are not the pinned summary"


@pytest.mark.parametrize("status", ["failed", "interrupted"])
def test_a_failed_turn_keeps_its_partial_text_only_as_the_output_of_a_partial(status):
    """The vendor drops the last message on failure and interruption
    (``bespoke_event_handling.rs:1579, 1614``), so the text seen before it
    stays, and never as an answer."""
    observation = observe_turn([
        record(item_completed(agent_message("half"))),
        record(completed(status=status, answer=None)),
    ], thread_id=THREAD, turn_id=TURN, answer_required=True)
    assert observation.output == "half"
    assert observation.first_error == f"the turn reported status '{status}'"
    outcome = decode_turn(observation, Facts(), requested_model=None)
    assert outcome.status == "partial" and outcome.output == "half"


def test_partial_text_never_satisfies_the_read_rule():
    observation = observe_turn([
        record(item_completed(agent_message("draft"))), record(completed(answer=None)),
    ], thread_id=THREAD, turn_id=TURN, answer_required=True)
    assert observation.first_error == "the completed turn carries no answer"


def test_a_turn_that_never_completes_keeps_its_completed_messages_as_partial_text():
    """M8-N5-state-review.md, Stage 0: a timeout keeps the partial text as an
    observation, never as an accepted result."""
    observation = folded([
        record(item_completed(agent_message("first"))),
        record(item_completed(agent_message(""))),
        record(item_completed(agent_message("second"))),
    ])
    assert not observation.terminal and observation.output == "second"
    outcome = decode_turn(observation, Facts(timed_out=True), requested_model=None)
    assert outcome.status == "failure" and outcome.error.kind == "timeout"
    assert outcome.output == "second"


def test_an_empty_last_message_leaves_no_partial_text():
    """The last completed message is the partial text, and an empty one is none."""
    observation = folded([
        record(item_completed(agent_message("stale"))),
        record(item_completed(agent_message(""))),
    ])
    assert not observation.terminal and observation.output is None


def test_a_terminal_answer_replaces_the_partial_text():
    observation = folded([
        record(item_completed(agent_message("draft"))), record(completed(answer="final")),
    ])
    assert observation.output == "final"


def test_only_agent_message_items_are_evidence():
    command = {"type": "commandExecution", "id": "c", "command": "cat secret",
               "aggregatedOutput": EMAIL}
    observation = folded([record(item_completed(command)), record(completed())])
    assert EMAIL not in observation.raw and "[1 records withheld" in observation.raw
    assert observation.first_error is None


def usage_total(**total):
    """A usage update whose ``total`` is exactly the given wire values."""
    value = usage_update()
    value["params"]["tokenUsage"]["total"] = total
    return value


@pytest.mark.parametrize("evidence", [
    usage_update(turn="another-turn"), usage_update(thread="another-thread"),
    rerouted("gpt-6-sol", turn="another-turn"),
    item_completed(agent_message("x"), turn="another-turn"),
    # Each malformed total is wrong in exactly one count, so each check is load-bearing.
    usage_total(inputTokens=-1, outputTokens=1, totalTokens=1),
    usage_total(inputTokens=True, outputTokens=1, totalTokens=2),
    usage_total(inputTokens=10 ** 40, outputTokens=1, totalTokens=2),
    usage_total(inputTokens=1, totalTokens=1),
    usage_total(inputTokens=1.0, outputTokens=1, totalTokens=2), usage_total(),
    usage_total(inputTokens=1, outputTokens=1),
    rerouted(""), rerouted("x" * 65), rerouted("gpt 6"), rerouted(None),
    item_completed({"type": "agentMessage", "id": "m"}),
])
def test_evidence_that_is_not_this_turns_or_is_malformed_is_damage(evidence):
    observation = folded([
        record(usage_update(input_tokens=2, output_tokens=1)), record(rerouted("gpt-6-sol")),
        record(evidence), record(completed()),
    ])
    assert observation.malformed_records == 1 and observation.first_error is not None
    assert evidence["method"] in observation.first_error
    # A bad snapshot never rewrites an earlier fact.
    assert observation.usage == Usage(input_tokens=2, output_tokens=1)
    assert observation.served_model == "gpt-6-sol"


def test_a_turn_record_is_never_a_rate_limit_source():
    """The pinned ``Turn`` has no rate limits (``thread_data.rs:366``).

    The readbacks are the only spend source (M8-N4-state-review.md, section 2),
    so a ``rateLimits`` object inside a turn record publishes nothing, even
    numbers, and never an identity fact beside them.
    """
    observation = folded([record(completed(rateLimits={
        "usingOverage": True, "windowMinutes": 300, "usedPercent": 12.5,
        "accountId": "acct_9182736455", "email": EMAIL, "planType": "pro",
    }))])
    outcome = decode_turn(observation, Facts(), requested_model=None)
    assert outcome.status == "success" and outcome.rate_limit is None
    published = outcome.model_dump(mode="json")
    transcript = published.pop("raw_reply")
    for leaked in (EMAIL, "acct_9182736455"):
        assert leaked not in json.dumps(published)
    # The stated limit, pinned by a test rather than left in prose: a legitimate
    # turn record's payload is the vendor's and passes through raw_reply.
    assert EMAIL in transcript


def test_a_malformed_record_is_damage_a_later_success_cannot_promote():
    observation = folded([b"{not json", record(completed())])
    assert observation.malformed_records == 1
    assert observation.terminal and observation.first_error is not None


def test_two_terminal_records_are_contradictory_rather_than_last_wins():
    observation = folded([record(completed(answer="first")), record(completed(answer="second"))])
    assert observation.terminal and observation.output == "first"
    assert "contradictory" in (observation.first_error or "")


def test_a_terminal_record_naming_another_invocation_is_damage():
    observation = folded([record(completed(turn="another-turn"))])
    assert not observation.terminal and observation.first_error is not None


def test_a_non_completed_terminal_status_is_damage_not_a_quiet_success():
    observation = folded([record(completed(status="failed"))])
    assert observation.terminal and "failed" in (observation.first_error or "")


def test_a_reply_or_a_native_request_never_reaches_the_transcript():
    """E: an account reply in the stream must not become ``raw_reply``."""
    observation = folded([
        record(account_reply(9, account=MANAGED)),
        record({"id": 10, "method": "item/tool/call", "params": {}}),
        record(completed()),
    ])
    assert EMAIL not in observation.raw
    assert "item/tool/call" not in observation.raw
    assert observation.malformed_records == 2 and observation.terminal


ACCOUNT_NOTICE = {"method": "account/updated", "params": {
    "account": {ACCOUNT_TYPE_KEY: "chatgpt", "email": EMAIL, PLAN_TYPE_KEY: "pro"},
    "authMode": "chatgptAuthTokens",
}}


def test_an_id_less_account_notification_never_reaches_the_transcript():
    """The pin emits account notifications carrying auth mode and plan type."""
    observation = folded([record(ACCOUNT_NOTICE), record(completed())])
    assert EMAIL not in observation.raw
    assert "chatgptAuthTokens" not in observation.raw and "account/updated" not in observation.raw
    # It is not malformed; it is simply not this turn's evidence.
    assert observation.malformed_records == 0 and observation.first_error is None
    assert observation.terminal


@pytest.mark.parametrize("damaged", [
    b'{"method": "account/updated", "params": {"email": "' + EMAIL.encode() + b'"',
    b'{"id": 3, "result": {"account": {"type": "chatgpt", "email": "' + EMAIL.encode()
    + b'", "planType": "pro"}, "requiresOpenaiAuth"',
    b'{"method": "authStatusChange", "params": {"email": "' + EMAIL.encode() + b'"',
    b"thread 'main' panicked: signed in as " + EMAIL.encode(),
    b"[INFO] refreshed credentials for " + EMAIL.encode(),
], ids=["account-notification", "account-reply", "other-namespace", "panic", "diagnostic"])
def test_no_unparseable_byte_is_ever_published(damaged):
    """Bytes we could not parse we could not classify, so none are published.

    A marker on the word "account" was a heuristic: it closed the two shapes it
    was tested against and left the class open — a diagnostic line, a panic, or a
    truncation one field earlier all name an operator without that word.
    """
    observation = folded([damaged, record(completed())])
    assert EMAIL not in observation.raw
    assert damaged.decode("utf-8", errors="replace") not in observation.raw
    # I4: the count and the damage still report them, so this is not silence.
    assert observation.malformed_records == 1 and observation.first_error is not None
    assert observation.terminal


@pytest.mark.parametrize("method", [
    "account/updated", "account/read", "account/login/start", "account/anythingUnenumerated",
    "modelProvider/authRecoveryCompleted",
])
def test_the_whole_account_namespace_is_refused_not_a_list_of_known_methods(method):
    assert account_notice_faults({"method": method}, EXPECTED)


@pytest.mark.parametrize("method", [
    "account/updated", "account/read", "account/login/start", "account/anythingUnenumerated",
])
def test_no_account_method_is_attested_turn_evidence(method):
    """``observe_turn`` needs no account clause, and this is why.

    The allowlist already excludes the namespace, so a second clause there would
    have no observable effect and could not be falsified. This assertion is what
    an author widening the allowlist to admit ``account/`` would break.
    """
    assert not is_turn_evidence({"method": method})
    assert EMAIL not in folded([
        record({"method": method, "params": {"email": EMAIL}}), record(completed()),
    ]).raw
    assert EMAIL not in folded([record({"method": method, "params": {"email": EMAIL}})]).raw


@pytest.mark.parametrize("record_value", [
    {"method": "item/started"}, {"method": "turn/completed"}, {"method": 7}, {"params": {}},
    {"method": "accounts/other"},
])
def test_an_ordinary_notification_is_not_an_account_record(record_value):
    assert account_notice_faults(record_value, EXPECTED) == ()


@pytest.mark.parametrize("reason", [None, "workspaceRoutingReady"])
def test_the_pinned_account_update_reasons_pass_without_becoming_turn_evidence(reason):
    notice = {"method": "account/updated", "params": {
        "authMode": "chatgpt", "planType": "pro", "reason": reason,
    }}
    assert account_notice_faults(notice, EXPECTED) == ()
    assert "account/updated" not in folded([record(notice), record(completed())]).raw


@pytest.mark.parametrize("changes", [
    {"reason": "unknown"}, {"reason": "other"}, {"reason": False},
    {"reason": 0}, {"reason": []}, {"reason": {}},
    {"reason": "workspaceRoutingReady", "extra": None},
    {"reason": "workspaceRoutingReady", "authMode": None},
    {"reason": "workspaceRoutingReady", "planType": "free"},
])
def test_new_account_update_reasons_never_widen_the_existing_gate(changes):
    notice = {"method": "account/updated", "params": {
        "authMode": "chatgpt", "planType": "pro", **changes,
    }}
    assert account_notice_faults(notice, EXPECTED)


def test_the_account_fault_names_the_method_and_nothing_from_its_params():
    detail = ACCOUNT_NOTICE_FAULT.format(method="account/updated")
    assert "account/updated" in detail
    assert EMAIL not in detail and "pro" not in detail and "chatgptAuthTokens" not in detail
    # Neutral about what changed: a non-updated account record need not be one.
    assert "mode change" not in detail


@pytest.mark.parametrize("method", ["turn/delta", "turn/anything", "error", "warning"])
def test_an_attested_turn_notification_is_kept_as_evidence(method):
    observation = folded([record({"method": method, "params": {"x": 1}}), record(completed())])
    assert method in observation.raw and observation.malformed_records == 0


@pytest.mark.parametrize("method", [
    "authStatusChange", "sessionConfigured", "hook/started", "item/started",
])
def test_an_unattested_method_is_excluded_without_being_called_damage(method):
    """An unknown method is an open assumption, not evidence, and not damage."""
    notice = {"method": method, "params": {"email": EMAIL}}
    observation = folded([record(notice), record(completed())])
    assert EMAIL not in observation.raw and method not in observation.raw
    assert observation.malformed_records == 0 and observation.first_error is None
    assert observation.terminal


def test_the_item_namespace_is_excluded_and_says_so_rather_than_going_silent():
    """``item/`` has never been observed emitting a notification, so it is out.

    Its only attested member is the id-bearing ``item/tool/call`` request. The
    exclusion is deliberate and must be *visible*: a near-empty transcript with
    no count is an evidence blackout, which is the same class of defect as
    something consequential happening invisibly.
    """
    records = [record({"method": "item/started", "params": {"index": index}})
               for index in range(37)]
    observation = folded([*records, record(completed())])
    assert "item/started" not in observation.raw
    assert "[37 records withheld from this turn]" in observation.raw
    # Our own classification is not transport damage.
    assert observation.malformed_records == 0 and observation.first_error is None
    assert decode_turn(observation, Facts(), requested_model=None).status == "success"


def test_a_fully_classified_turn_carries_no_exclusion_marker():
    observation = folded([record({"method": "turn/delta"}), record(completed())])
    assert "withheld from this turn" not in observation.raw


def test_the_transcript_is_bounded_and_says_how_much_it_dropped():
    chatty = [record({"method": "turn/delta", "params": {"text": "x" * 2000}})
              for _ in range(200)]
    observation = folded([*chatty, record(completed())])
    assert len(observation.raw) <= TRANSCRIPT_CHARS + 200
    assert "further records not shown" in observation.raw
    # Our own bound is not transport damage and must not demote a clean success.
    assert observation.first_error is None and observation.malformed_records == 0
    assert decode_turn(observation, Facts(), requested_model=None).status == "success"


def test_transport_damage_from_the_framing_is_carried_into_the_observation():
    observation = folded([record(completed())], transport_damage="record bound")
    assert observation.first_error == "record bound"


def test_a_terminal_record_is_recognized_only_for_its_own_invocation():
    assert is_terminal_record(record(completed()), thread_id=THREAD, turn_id=TURN)
    assert not is_terminal_record(record(completed(turn="x")), thread_id=THREAD, turn_id=TURN)
    assert not is_terminal_record(b"{not json", thread_id=THREAD, turn_id=TURN)
    assert not is_terminal_record(record({"method": "item/started"}),
                                  thread_id=THREAD, turn_id=TURN)


# --- decode ------------------------------------------------------------------


CLEAN = TurnObservation(
    output={"summary": "done"}, served_model="gpt-5.6-sol", usage=None, rate_limit=None,
    terminal=True, malformed_records=0, first_error=None, raw='{"method":"turn/completed"}',
)


def test_a_clean_turn_with_a_complete_exit_report_succeeds():
    outcome = decode_turn(CLEAN, Facts(), requested_model="gpt-5.6-sol")
    assert outcome.status == "success"
    assert outcome.output == {"summary": "done"} and outcome.served_model == "gpt-5.6-sol"
    assert outcome.requested_model == "gpt-5.6-sol" and outcome.elapsed_s == 1.5


def test_a_timeout_salvages_the_output_it_did_see():
    outcome = decode_turn(CLEAN, Facts(timed_out=True, returncode=143, payload_returncode=None),
                          requested_model="gpt-5.6-sol")
    assert outcome.status == "failure" and outcome.error.kind == "timeout"
    assert outcome.output == {"summary": "done"} and outcome.error.produced_output is True


def test_a_nonzero_exit_without_a_bound_breach_is_an_exit_failure():
    outcome = decode_turn(CLEAN, Facts(returncode=2, payload_returncode=2),
                          requested_model=None)
    assert outcome.status == "failure" and outcome.error.kind == "exit"
    assert outcome.error.exit_code == 2


@pytest.mark.parametrize("payload", [None, 1], ids=["absent", "mismatched"])
def test_an_incomplete_private_exit_report_is_never_a_success_or_an_exit(payload):
    outcome = decode_turn(CLEAN, Facts(returncode=0, payload_returncode=payload),
                          requested_model=None)
    assert outcome.status == "partial"
    assert "complete" in outcome.damage.first_error


def test_an_incomplete_exit_report_outranks_a_nonzero_return_code():
    outcome = decode_turn(CLEAN, Facts(returncode=2, payload_returncode=None),
                          requested_model=None)
    assert outcome.status == "partial"


def test_a_bound_breach_demotes_to_partial_with_bounded_stderr_evidence():
    outcome = decode_turn(
        CLEAN,
        Facts(returncode=137, payload_returncode=None, bound_exceeded="record",
              stderr=b"e" * 4096),
        requested_model=None,
    )
    assert outcome.status == "partial" and outcome.damage.first_error == "record"
    assert len(outcome.damage.evidence_excerpt) == 256


def test_the_stderr_excerpt_is_unfiltered_vendor_output_by_decision():
    """A pinned limit, not an oversight: filtering it is the unwinnable heuristic.

    An author who starts filtering this field breaks this test and has to revisit
    the stated N4 prerequisite rather than quietly closing the edge.
    """
    outcome = decode_turn(
        CLEAN, Facts(bound_exceeded="record", stderr=f"signed in as {EMAIL}".encode()),
        requested_model=None,
    )
    assert outcome.status == "partial" and EMAIL in outcome.damage.evidence_excerpt


def test_a_malformed_record_demotes_to_partial():
    observation = TurnObservation(
        output=None, served_model=None, usage=None, rate_limit=None, terminal=True,
        malformed_records=3, first_error="malformed protocol", raw="",
    )
    outcome = decode_turn(observation, Facts(), requested_model=None)
    assert outcome.status == "partial" and outcome.damage.malformed_records == 3


def test_a_turn_with_no_terminal_record_demotes_to_partial():
    """A branch only a direct ``decode_turn`` caller reaches.

    The adapter cannot produce ``terminal is False`` with no faults, so this
    covers the branch rather than the production outcome; the adapter's own test
    states what it publishes instead.
    """
    observation = TurnObservation(
        output=None, served_model=None, usage=None, rate_limit=None, terminal=False,
        malformed_records=0, first_error=None, raw="",
    )
    outcome = decode_turn(observation, Facts(), requested_model=None)
    assert outcome.status == "partial" and "terminal" in outcome.damage.first_error


def test_a_refused_gate_discards_the_result_and_still_reports_that_a_turn_ran():
    outcome = unavailable_outcome(
        (NO_ACCOUNT_FAULT, PROVIDER_OVERRIDE_FAULT), CLEAN, Facts(), requested_model="m",
    )
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    assert NO_ACCOUNT_FAULT in outcome.error.detail
    assert PROVIDER_OVERRIDE_FAULT in outcome.error.detail
    assert outcome.error.produced_output is True
    # The turn's result is refused, not reported: none of it survives.
    assert outcome.output is None and outcome.raw_reply is None
    assert outcome.served_model is None and outcome.requested_model == "m"


# --- the invariant over every published surface -------------------------------
#
# Three review passes each fixed a leak site and each missed one. The set of
# public text surfaces on an ExecutorOutcome is finite and enumerable, so state
# the rule over the set and let a test walk it. This fails when a *new* surface
# appears, rather than after someone finds it.

FIELD_BOUNDS = {
    "raw_reply": TRANSCRIPT_CHARS,
    "detail": DETAIL_CHARS,
    "first_error": FIRST_ERROR_CHARS,
    "evidence_excerpt": EVIDENCE_BYTES,
}
"""Every public text field, with the named constant that bounds it."""

WIRE_PERMITTED = frozenset({"raw_reply", "evidence_excerpt"})
"""The two fields a recorded limit permits wire content to reach.

``raw_reply`` carries a legitimate turn record's payload, and ``evidence_excerpt``
is unfiltered vendor stderr. Both limits are stated in the module docstring and
pinned by their own tests; every other surface must be free of wire content.
"""

PLANTED = "planted-operator@example.invalid"


def strings_of(value, field=None):
    """Every string in a published outcome, with the field name it sits under."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from strings_of(item, key)
    elif isinstance(value, list):
        for item in value:
            yield from strings_of(item, field)
    elif isinstance(value, str):
        yield field, value


def planted_records():
    """One record per place the wire can put a string, all planting PLANTED."""
    return {
        "duplicated key": (
            '{"method": "turn/delta", "' + PLANTED + '": 1, "' + PLANTED + '": 2}'
        ).encode(),
        "oversized status": record(completed(status={"note": PLANTED + "x" * 150_000})),
        "oversized rate-limit key": record(completed(
            rateLimits={PLANTED + "k" * 500: 1, "usedPercent": 3},
        )),
        "oversized usage": record(completed(usage={"inputTokens": 10 ** 4200})),
        "long method": record({"method": "turn/" + PLANTED + "m" * 300, "params": {}}),
    }


def planted_replies():
    return {
        "account type of the wrong type": account_reply(
            account={ACCOUNT_TYPE_KEY: {"nested": PLANTED}, PLAN_TYPE_KEY: "pro"},
        ),
        "oversized plan": account_reply(
            account={ACCOUNT_TYPE_KEY: "chatgpt", PLAN_TYPE_KEY: PLANTED + "p" * 200_000},
        ),
    }


def assert_published_surfaces_are_bounded(outcome, *, permitted=WIRE_PERMITTED):
    published = outcome.model_dump(mode="json")
    for field, text in strings_of(published):
        bound = FIELD_BOUNDS.get(field)
        if bound is not None:
            assert len(text) <= bound + len("[truncated]"), (field, len(text))
        if PLANTED in text:
            assert field in permitted, (field, text[:200])
    # No public surface is unbounded in aggregate either, whatever its type.
    serialized = json.dumps(published)
    assert len(serialized) <= sum(FIELD_BOUNDS.values()) + RECORD_BYTES + 4096, len(serialized)


@pytest.mark.parametrize("name", sorted(planted_records()))
def test_no_planted_wire_string_escapes_its_permitted_field_on_a_turn(name):
    """The accepting and partial paths, over every record shape that plants one."""
    observation = folded([planted_records()[name], record(completed())])
    for facts in (Facts(), Facts(bound_exceeded="record", stderr=PLANTED.encode())):
        assert_published_surfaces_are_bounded(
            decode_turn(observation, facts, requested_model=None),
        )


@pytest.mark.parametrize("name", sorted(planted_replies()))
def test_no_planted_wire_string_escapes_a_refusal(name):
    """The refusing path: faults are built from the reply, and detail is public."""
    reply = planted_replies()[name]
    faults = account_faults(reply, EXPECTED) + account_change_faults(
        account_reply(account=MANAGED), reply,
    )
    assert faults
    outcome = unavailable_outcome(
        faults, folded([record(completed())]), Facts(), requested_model=None,
    )
    # A refusal publishes no transcript at all, so nothing is permitted here.
    assert_published_surfaces_are_bounded(outcome, permitted=frozenset())


def test_the_bounded_fields_are_the_whole_public_text_surface():
    """If a new text field appears on an outcome, this notices."""
    observation = folded([record(rerouted("gpt-6-sol")), record(completed())])
    outcome = decode_turn(observation, Facts(bound_exceeded="record", stderr=b"e"),
                          requested_model="m")
    fields = {field for field, _ in strings_of(outcome.model_dump(mode="json"))}
    # ``output`` is the task result rather than a diagnostic, and ``status``,
    # ``kind`` and ``requested_model`` are ours, not the wire's. The served
    # model is a bounded model name (``MODEL_CHARS``).
    assert fields <= set(FIELD_BOUNDS) | {
        "status", "kind", "output", "requested_model", "served_model",
    }, fields


def test_the_withheld_record_count_is_exact_not_merely_present():
    """The count *is* the feature: a marker with a wrong number is quieter silence."""
    item = record({"method": "turn/delta", "params": {"text": "x" * 1000}})
    observation = folded([*([item] * 200), record(completed())])
    kept = observation.raw.count('"turn/delta"')
    assert 0 < kept < 200
    assert f"{201 - kept} further records not shown" in observation.raw


def test_the_transcript_bound_counts_the_newlines_it_adds():
    """Many small records, because that is where the newline term shows.

    With large records the accumulated slack never adds up to another record and
    the term is unobservable; with small ones it admits hundreds.
    """
    item = record({"method": "turn/delta"})
    observation = folded([*([item] * 6000), record(completed())])
    # Correct accounting keeps the joined records inside the bound, so only the
    # marker may exceed it. Dropping the newline term lets the join overrun.
    marker = observation.raw.rsplit("\n", 1)[-1]
    assert "further records not shown" in marker
    # Only the marker may exceed the bound; the joined records may not.
    assert len(observation.raw) - len(marker) - 1 <= TRANSCRIPT_CHARS


def test_a_non_ascii_value_is_not_nameable_despite_being_alphanumeric():
    """``str.isalnum`` is Unicode-aware; the documented alphabet is not."""
    for value in ("日本語", "pro²", "١٢٣"):
        assert value.isalnum()
        assert named_value(value) == "a str value"
    assert named_value("pro") == "'pro'"


def test_an_unidentified_invocation_can_have_no_terminal_record():
    """K: ``produced_output`` is a truthfulness field, so make the case impossible."""
    for ids in (None, ""):
        claimed = {"method": "turn/completed", "params": {
            "threadId": ids, "turn": {"id": ids, "status": "completed"},
        }}
        observation = observe_turn([record(claimed)], thread_id=None, turn_id=None)
        assert not observation.terminal, ids
        assert not is_terminal_record(record(claimed), thread_id=None, turn_id=None)
    observation = observe_turn([record(completed())], thread_id=None, turn_id=None)
    assert not observation.terminal
    outcome = unavailable_outcome(
        ("refused",), observation, Facts(), requested_model=None,
    )
    assert outcome.error.produced_output is False


def test_a_long_transport_damage_string_is_bounded_in_the_outcome():
    """``first_error`` needs its own bound, not only a classified source.

    Every source this module feeds it is already a literal, so the bound is only
    observable through ``observe_turn``'s own parameter — which is the contract a
    caller can reach, and therefore the one worth pinning.
    """
    observation = folded([record(completed())], transport_damage="d" * 10_000)
    outcome = decode_turn(observation, Facts(), requested_model=None)
    assert outcome.status == "partial"
    assert len(outcome.damage.first_error) <= FIRST_ERROR_CHARS + len("[truncated]")


def numbers_of(value, field=None):
    """Every number in a published outcome, skipping the task result."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key != "output":  # the payload, not a diagnostic
                yield from numbers_of(item, key)
    elif isinstance(value, list):
        for item in value:
            yield from numbers_of(item, field)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield field, value


def test_no_published_number_is_larger_than_a_number():
    """Bounding key count and name length left magnitude unbounded.

    ``json.loads`` accepts 4,300-digit integers, so sixteen admitted rate-limit
    keys serialized past the transcript bound this module declares. Numeric bloat
    is the same defect as a long string, in a different type.
    """
    huge = 10 ** 4200
    observation = folded([
        record(usage_update(input_tokens=2, output_tokens=7)),
        record(usage_total(inputTokens=huge, outputTokens=7, totalTokens=7)), record(completed()),
    ])
    window = {"usedPercent": huge, "windowDurationMins": 300, "resetsAt": 1}
    readback = spend_reading({"result": spend_result(primary=window, secondary=window)})
    observation = replace(observation, rate_limit=rate_limit_of(readback, readback))
    outcome = decode_turn(observation, Facts(), requested_model=None)
    # The oversized snapshot is damage and never replaces the earlier total.
    assert outcome.status == "partial"
    for field, number in numbers_of(outcome.model_dump(mode="json")):
        assert len(repr(number)) <= NUMBER_CHARS, (field, len(repr(number)))
    assert outcome.usage == Usage(input_tokens=2, output_tokens=7)
    assert "before.primary_used_percent" not in outcome.rate_limit.detail
    assert outcome.rate_limit.detail["before.has_credits"] is False


def test_a_long_refusal_detail_is_bounded_in_the_outcome():
    """``detail`` needs its own bound as well as its classifier.

    Every fault this module produces is already classified and short, so the
    bound is observable through the faults a caller supplies — which is how the
    adapter reaches it, since a launch failure's ``str(exc)`` has no length rule
    of its own.
    """
    outcome = unavailable_outcome(
        ("x" * 10_000, "y" * 10_000), CLEAN, Facts(), requested_model=None,
    )
    assert len(outcome.error.detail) <= DETAIL_CHARS + len("[truncated]")
