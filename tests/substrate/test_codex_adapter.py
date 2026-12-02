"""The Codex operator adapter's lifecycle and conversation, without a process.

Cross-platform and credential-free (I7). The scripted native below is a genuine
byte channel answering the adapter's own framing; it is not a Codex and proves
nothing about the pinned binary. What it does prove is the adapter's
correlation, its two subscription-mode readings, and that a refused
pre-acceptance reading discards an otherwise successful turn.

The physical launch path — the real acquisition guard and the arguments the
handle hands ``exchange`` — is exercised by the ``LINUX``-marked section at the
end of this file, which skips everywhere else. That section is where ADR 0021's
discard is proved in the production binding rather than in a pure function.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import stat
import sys
import tempfile
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from constructicon.api.system import Constructicon
from constructicon.core.address import ExecutionPath, RunId, ScopePath
from constructicon.core.errors import ContractViolation
from constructicon.core.executor import ExecutorProvider, TaskSpec, Usage
from constructicon.core.grants import EffectiveGrants, ModelSelection, Posture
from constructicon.core.identity import digest
from constructicon.core.manifest import CapabilityBinding, CapabilityLease
from constructicon.core.native_operator import (
    NativeOperatorExecutorProfileV3,
    NativeOperatorGrantPolicyV3,
    NativeOperatorIsolationProfileV3,
)
from constructicon.core.run import RunLease
from constructicon.core.workspace import LeaseContext, StaleAcquisition, acquisition_id_for
from constructicon.runtime.registry import CapabilityDescriptor
from constructicon.substrate.executors import codex, operator_store
from constructicon.substrate.executors.codex import (
    ADAPTER_REVISION,
    UNQUALIFIED_PREREQUISITES,
    UPDATED_FAULT,
    CodexConversation,
    CodexOperatorHandle,
    CodexOperatorProvider,
    launch_identity,
)
from constructicon.substrate.executors.codex_protocol import (
    DAMAGE_NESTING,
    GATE_INCOMPLETE_FAULT,
    IDENTITY_FAULT,
    NO_ACCOUNT_FAULT,
    RECORD_BYTES,
    ExpectedAccount,
    account_faults,
    account_identity,
    decode_turn,
    unavailable_outcome,
)
from constructicon.substrate.executors.credential_stage import (
    CredentialFailureStage,
    CredentialPublication,
)
from constructicon.substrate.executors.linux import (
    LinuxLauncher,
    ProcessExchangeError,
    ProcessPublicationError,
    ProcessResult,
)
from constructicon.substrate.git import acquisition as acquisition_module
from constructicon.substrate.git.acquisition import (
    AcquisitionClosure,
    AcquisitionPaths,
    acquisition_guard,
)
from constructicon.substrate.git.authority import GitAuthority
from tests.gitworld import seed_authority
from tests.native_operator_world import native_egress, native_store
from tests.operator_store_world import StoreWorld
from tests.substrate.test_codex_protocol import (
    ACCOUNT_NOTICE,
    CLEAN_SPEND,
    EMAIL,
    IDENTITY,
    THREAD,
    TURN,
    agent_message,
    completed,
    item_completed,
    managed,
    rerouted,
    usage_update,
)

CAPABILITY = "codex-operator"
BINARY = "/usr/bin/codex"
# Nothing here touches the filesystem: only the Linux acquisition guard creates
# anything under this root, and that path runs in the native lane only.
ACQUISITION_ROOT = Path(tempfile.gettempdir()).resolve() / "constructicon-codex-acquisitions"
CONFIGURATION = 'model = "gpt-5.6-sol"\nmodel_reasoning_effort = "low"\n'
PLAN = "pro"
EXPECTED = ExpectedAccount(plan_type=PLAN, identity=IDENTITY)
MANAGED_RESULT = managed()
EMPTY_RESULT = {"account": None, "requiresOpenaiAuth": False}
FINISHED = ProcessResult(0, b"", b"", 2.0, payload_returncode=0)

GRANTS = EffectiveGrants(
    posture=Posture.READ,
    model_selection=ModelSelection(kind="explicit", model="gpt-5.6-sol"),
    effort="low",
    allowed_tools=(),
    env_allowlist=(),
    network="allow",
    timeout_s=600,
)


def codex_profile() -> NativeOperatorExecutorProfileV3:
    return NativeOperatorExecutorProfileV3(
        name="codex-operator-read",
        posture=Posture.READ,
        structured_output=True,
        accepted_efforts=("low", "medium"),
        grant_policy=NativeOperatorGrantPolicyV3(
            tool_sets=((),),
            model_ids=("gpt-5.6-sol",),
            environment_names=(),
            workspace_required=False,
            network_modes=("allow",),
            network_access="native_vendor_session_only",
            tool_path="mediated_callbacks_only",
        ),
        isolation=NativeOperatorIsolationProfileV3(
            filesystem="none",
            process_tree_owned=True,
            environment_allowlisted=True,
            network_enforced=True,
            native_workspace="none",
            worker_network="none",
            credential_state="narrow_vendor_store_rw",
            zones="native_and_worker_separate",
        ),
        authentication="vendor_managed_subscription",
        account_assurance="operator_bound_vendor_identity_unverified",
        # A forbidden profile is forced unavailable (test_codex_matrix.py). This
        # fixture's subject is protocol and custody, not overage approval.
        subscription_overage="operator_authorized",
    )


class ScriptedNative:
    """A genuine scripted byte channel; not a Codex and not a containment proof."""

    def __init__(self, *, accounts, records=(), thread=THREAD, turn=TURN, initialize=None,
                 hangs_up_after_turn=False, preamble=(), ends_after_preamble=False,
                 read_fails=None, fails_on_nth_account=None, tail=b"", early=(),
                 after_thread=(), duplicate_last_reply=False, read_limit=None,
                 wedge=b"", reply_id=None, trailing=(), ends_after_initialize=False,
                 spends=None, after_readback=(), before_turn_reply=()):
        # Emitted after ``turn/start`` arrives and before its reply.
        self.before_turn_reply = list(before_turn_reply)
        # ``read_fails`` models a transport the adapter does not expect: an
        # exception type no layer catches, which is how a conversation aborts
        # without recording anything.
        self.read_fails = read_fails
        self.tail = tail
        self.early = list(early)
        self.after_thread = list(after_thread)
        # Emitted right after a readback reply that is not the final one.
        self.after_readback = list(after_readback)
        self.duplicate_last_reply = duplicate_last_reply
        # Bytes inserted between the two replies: an unterminated prefix or an
        # oversized record used to end the drain before the duplicate arrived.
        self.wedge = wedge
        # A wire id of any JSON shape, which must never reach a hash.
        self.reply_id = reply_id
        # Emitted with the final reply, so they are only ever seen by the
        # drain to EOF rather than by the pre-send ordering rule.
        self.trailing = list(trailing)
        self.ends_after_initialize = ends_after_initialize
        # A small cap makes the adapter read part of a record and then stop,
        # which is the state the pre-send marker exists for.
        self.read_limit = read_limit
        self.reads_after_close = 0
        self.fails_on_nth_account = fails_on_nth_account
        self.armed = read_fails is not None and fails_on_nth_account is None
        self.accounts_seen = 0
        self.accounts = list(accounts)
        # None answers every spend readback cleanly; a list is consumed, and
        # an exhausted one means the child exited before answering.
        self.spends = None if spends is None else list(spends)
        self.records = list(records)
        self.hangs_up_after_turn = hangs_up_after_turn
        self.thread = thread
        self.turn = turn
        self.initialize = initialize
        self.received: list[dict] = []
        self.raw_received: list[bytes] = []
        self.emitted: list[bytes] = []
        self.pending = bytearray()
        self.eof = False
        self.stdin_closed = False
        self.reading = False
        self.writing = False
        self.changed = asyncio.Event()
        for value in preamble:
            self._emit(value)
        if ends_after_preamble:
            self.eof = True

    @property
    def methods(self) -> list[str]:
        return [item.get("method") for item in self.received]

    def _emit(self, value) -> None:
        raw = value + b"\n" if isinstance(value, bytes) else (json.dumps(value) + "\n").encode()
        self.emitted.append(raw)
        self.pending.extend(raw)
        self.changed.set()

    def _final_reply(self, identifier, entry) -> None:
        """The conversation's last reply, the post-turn readback's, and its hooks."""

        if self.reply_id is not None:
            self._emit({"id": self.reply_id, **entry})
            self.eof = True  # nothing further will answer the real request
            return
        reply = {"id": identifier, **entry}
        self._emit(reply)
        if self.duplicate_last_reply:
            if self.wedge:
                self.pending.extend(self.wedge)  # deliberately unframed
            self._emit(reply)  # the same id, answered twice
        for value in self.trailing:
            self._emit(value)

    def _respond(self, raw: bytes) -> None:
        request = json.loads(raw)
        self.received.append(request)
        identifier = request.get("id")
        method = request.get("method")
        if identifier is None:
            return
        if method == "initialize":
            self._emit({"id": identifier, **(self.initialize or {"result": {"ok": True}})})
            for value in self.early:
                self._emit(value)
            if self.ends_after_initialize:
                self.eof = True
        elif method == "account/read":
            self.accounts_seen += 1
            if self.accounts_seen == self.fails_on_nth_account:
                self.armed = True
                self.changed.set()
                return
            if not self.accounts:
                self.eof = True  # the child exited before answering
                self.changed.set()
                return
            self._emit({"id": identifier, **self.accounts.pop(0)})
        elif method == "account/rateLimits/read":
            if self.spends is None:
                entry = {"result": CLEAN_SPEND}
            elif not self.spends:
                self.eof = True
                self.changed.set()
                return
            else:
                entry = self.spends.pop(0)
            if self.accounts:
                self._emit({"id": identifier, **entry})
                for value in self.after_readback:
                    self._emit(value)
            else:
                self._final_reply(identifier, entry)
        elif method == "thread/start":
            self._emit({"id": identifier, "result": {"thread": {"id": self.thread}}})
            for value in self.after_thread:
                self._emit(value)
        elif method == "turn/start":
            for value in self.before_turn_reply:
                self._emit(value)
            self._emit({"id": identifier, "result": {"turn": {"id": self.turn}}})
            for value in self.records:
                self._emit(value)
            if self.tail:
                self.pending.extend(self.tail)  # deliberately unterminated
                self.eof = True
            if self.hangs_up_after_turn:
                self.eof = True
        else:
            self._emit({"id": identifier, "error": {"code": -32601, "message": str(method)}})

    async def write(self, data: bytes) -> None:
        if self.stdin_closed or self.writing or self.eof:
            raise ContractViolation("scripted stdin is closed or has a pending writer")
        self.writing = True
        try:
            self.raw_received.append(data)
            for line in data.split(b"\n"):
                if line:
                    self._respond(line)
        finally:
            self.writing = False

    async def read(self, maximum: int = 8192) -> bytes:
        if type(maximum) is not int or not 1 <= maximum <= 8192 or self.reading:
            raise ContractViolation("scripted read requires one reader and a bound in 1..8192")
        if self.armed and not self.pending:
            raise self.read_fails
        if self.stdin_closed:
            self.reads_after_close += 1
        self.reading = True
        try:
            while not self.pending and not self.eof:
                self.changed.clear()
                await self.changed.wait()
            window = maximum if self.read_limit is None else min(maximum, self.read_limit)
            value = bytes(self.pending[:window])
            del self.pending[:window]
            return value
        finally:
            self.reading = False

    async def close_stdin(self) -> None:
        self.stdin_closed = True
        self.eof = True
        self.changed.set()


@dataclass(frozen=True, kw_only=True)
class ScriptedLauncher(LinuxLauncher):
    """The pinned launcher with one scripted byte scope in place of a process.

    It records every argument it is handed, because the adapter's launch is
    otherwise unchecked: the command, the absent workspace, the posture, the
    deadline, and that each acquisition guard is a live descriptor.
    """

    native: ScriptedNative
    result: ProcessResult
    commands: list[tuple[str, ...]] = field(default_factory=list)
    calls: list[dict] = field(default_factory=list)
    raises: BaseException | None = None
    raises_after_conversation: bool = False

    async def exchange(
        self,
        command,
        *,
        workspace,
        posture,
        guard_fds,
        conversation,
        timeout_s,
        native_store=None,
    ):
        self.commands.append(command)
        self.calls.append({
            "command": command, "workspace": workspace, "posture": posture,
            "timeout_s": timeout_s, "guard_fds": guard_fds,
            "native_store": native_store,
            # A guard the launcher cannot stat is not holding anything.
            "guard_modes": [os.fstat(fd).st_mode for fd in guard_fds],
        })
        if self.raises is not None and not self.raises_after_conversation:
            raise self.raises
        if native_store is not None:
            if native_store.lock_fd not in guard_fds:
                raise ContractViolation("scripted store lock was not retained by the supervisor")
            native_store.before_spawn()
        try:
            await conversation(self.native)
        except (ContractViolation, OSError, RuntimeError) as exc:
            # linux.py collects anything that escapes the callback and re-raises
            # it as ProcessExchangeError carrying the completed result, so the
            # type is lost into __cause__. AssertionError is deliberately not
            # caught: a broken test must still surface as a broken test.
            raise ProcessExchangeError(self.result) from exc
        if self.raises is not None:
            raise self.raises
        return self.result


def bare_launcher(native=None, result=None, **overrides) -> ScriptedLauncher:
    return ScriptedLauncher(
        runtime_root=Path("/opt/codex-runtime"),
        expected_runtime=digest("test-codex-runtime", 1, "runtime"),
        bubblewrap=Path("/usr/bin/bwrap"),
        policy=Path("/etc/apparmor.d/constructicon-m8-launch"),
        expected_policy_sha256="0" * 64,
        native=native if native is not None else ScriptedNative(accounts=[]),
        result=result if result is not None else FINISHED,
        **overrides,
    )


def identity_for(launcher, profile=None, store_identity=None):
    return launch_identity(
        launcher=launcher,
        profile=profile if profile is not None else codex_profile(),
        egress=native_egress(),
        store=native_store() if store_identity is None else store_identity,
        executable_digest=digest("test-codex-executable", 1, BINARY),
        configuration=CONFIGURATION,
        catalog=(),
        authenticated_startup_conformance_revision=digest("test-codex-startup", 1, "unproven"),
        subscription_mode_conformance_revision=digest("test-codex-mode", 1, "unproven"),
    )


def provider_for(
    launcher,
    *,
    unavailable_reasons=UNQUALIFIED_PREREQUISITES,
    profile=None,
    binding=None,
    root=ACQUISITION_ROOT,
) -> CodexOperatorProvider:
    resolved = profile if profile is not None else codex_profile()
    return CodexOperatorProvider(
        launcher=launcher,
        profile=resolved,
        identity=identity_for(
            launcher,
            resolved,
            None if binding is None else binding[0].sealed,
        ),
        expected_account=EXPECTED,
        binary=BINARY,
        configuration=CONFIGURATION,
        catalog=(),
        acquisition_root=root if binding is None else root / "acquisitions",
        unavailable_reasons=unavailable_reasons,
        binding_store=None if binding is None else binding[0],
        closure=None if binding is None else binding[1],
    )


def context(*, epoch=1, grants=GRANTS, run_id="codex-run", check_control=lambda: None):
    scope = ScopePath(segments=("root", "worker"))
    return LeaseContext(
        run_lease=RunLease(
            run_id=RunId(run_id), owner_id=f"owner-{epoch}", epoch=epoch,
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        ),
        binding=CapabilityBinding(
            scope=scope, binding="executor", capability_id=CAPABILITY, revision="test",
            effective_grants=grants,
        ),
        path=ExecutionPath(scope=scope),
        manifest_hash=digest("test-manifest", 1, "codex"),
        check_control=check_control,
    )


@pytest.fixture
def portable_binding(tmp_path, monkeypatch):
    """Actual BindingStore parsing/checks with only its Linux syscalls substituted."""

    return portable_binding_world(tmp_path, monkeypatch)


def portable_binding_world(tmp_path, monkeypatch):
    """The fixture body; a reopened rehearsal reuses its closure authority.

    The fake store itself is in-memory and rebuilt per process (its trusted
    directory must be absent); the closure refs are durable and kept.
    """
    world = StoreWorld(tmp_path)
    world.install(monkeypatch)

    def close_fd(fd):
        world.closed.append(fd)
        os.close(fd)

    monkeypatch.setattr(operator_store, "_close", close_fd)
    authority_root = tmp_path / "authority"
    if authority_root.exists():
        repository = authority_root / "authority.git"
    else:
        authority_root.mkdir()
        repository = seed_authority(authority_root)
    closure = AcquisitionClosure(GitAuthority(repository, authority_root / "legacy"))
    return world, world.binding(), closure


def descriptor_of(provider, capability_id=CAPABILITY) -> CapabilityDescriptor:
    return CapabilityDescriptor(
        capability_id=capability_id, kind="executor", revision=provider.identity.revision,
        executor_profile=provider.identity.profile, leased=True,
    )


def conversation_for(
    native, *, instruction="summarize the issue", expected=EXPECTED,
) -> CodexConversation:
    return CodexConversation(
        task=TaskSpec(instruction=instruction), grants=GRANTS, expected=expected,
        input_limit=1024 * 1024,
    )


async def converse(native, **kwargs) -> CodexConversation:
    conversation = conversation_for(native, **kwargs)
    await asyncio.wait_for(conversation(native), 5)
    return conversation


def clean_native(*, accounts=None, records=None, hangs_up_after_turn=False, **overrides):
    return ScriptedNative(
        accounts=[{"result": MANAGED_RESULT}, {"result": MANAGED_RESULT}]
        if accounts is None else accounts,
        records=[completed(answer="done")]
        if records is None else records,
        hangs_up_after_turn=hangs_up_after_turn,
        **overrides,
    )


# --- the published facts -----------------------------------------------------


def test_the_provider_publishes_its_prerequisites_and_refuses_to_acquire():
    provider = CodexOperatorProvider(
        launcher=bare_launcher(), profile=codex_profile(),
        identity=identity_for(bare_launcher()), expected_account=EXPECTED, binary=BINARY,
        configuration=CONFIGURATION, catalog=(),
        acquisition_root=ACQUISITION_ROOT,
    )
    assert provider.unavailable_reasons == UNQUALIFIED_PREREQUISITES
    assert any("ingress" in reason for reason in provider.unavailable_reasons)
    with pytest.raises(ContractViolation):
        asyncio.run(provider.acquire(context()))


def test_the_provider_satisfies_the_executor_provider_seam():
    assert isinstance(provider_for(bare_launcher()), ExecutorProvider)


@pytest.mark.parametrize("field_name", [
    "adapter_revision", "decoder_revision", "callback_protocol_revision",
    "configuration_digest", "callback_catalog_digest", "limits_digest",
    "isolation_revision", "runtime_digest",
])
def test_an_identity_that_drifts_from_the_actual_content_is_refused(field_name):
    launcher = bare_launcher()
    drifted = identity_for(launcher).model_copy(
        update={field_name: digest("test-codex-drift", 1, field_name)},
    )
    with pytest.raises(ContractViolation) as refused:
        CodexOperatorProvider(
            launcher=launcher, profile=codex_profile(), identity=drifted,
            expected_account=EXPECTED, binary=BINARY, configuration=CONFIGURATION, catalog=(),
            acquisition_root=ACQUISITION_ROOT, unavailable_reasons=(),
        )
    assert field_name in str(refused.value)


def test_read_profile_refuses_a_write_callback_catalog():
    launcher = bare_launcher()
    identity = launch_identity(
        launcher=launcher, profile=codex_profile(), egress=native_egress(),
        store=native_store(),
        executable_digest=digest("test-codex-executable", 1, BINARY),
        configuration=CONFIGURATION, catalog=("contained_python",),
        authenticated_startup_conformance_revision=digest(
            "test-codex-startup", 1, "unproven",
        ),
        subscription_mode_conformance_revision=digest(
            "test-codex-mode", 1, "unproven",
        ),
    )
    with pytest.raises(ContractViolation, match="profile and mediated callback catalog"):
        CodexOperatorProvider(
            launcher=launcher, profile=codex_profile(), identity=identity,
            expected_account=EXPECTED, binary=BINARY, configuration=CONFIGURATION,
            catalog=("contained_python",),
            acquisition_root=ACQUISITION_ROOT, unavailable_reasons=(),
        )


def test_the_adapter_revision_follows_this_module_and_the_protocol():
    launcher = bare_launcher()
    identity = identity_for(launcher)
    assert identity.adapter_revision == ADAPTER_REVISION
    # The whole module, so a module-level rule the classes call is covered too.
    assert digest("codex-operator-adapter", 2, inspect.getsource(codex)) == ADAPTER_REVISION
    for rule in (codex.relay_faults, codex.configured_effort, codex._configured):
        assert inspect.getsource(rule) in inspect.getsource(codex)
    assert identity.decoder_revision == identity.callback_protocol_revision
    assert identity.profile == codex_profile()


def test_the_descriptor_matches_the_identity_and_assembly_accepts_it(journal):
    provider = provider_for(bare_launcher())
    descriptor = descriptor_of(provider)
    assert descriptor.revision == provider.identity.revision
    assert descriptor.executor_profile == provider.identity.profile
    system = Constructicon(
        journal=journal, catalog={CAPABILITY: descriptor},
        capabilities={CAPABILITY: provider}, root_grants=GRANTS,
    )
    described = system.describe().capabilities
    assert len(described) == 1 and described[0].capability_id == CAPABILITY
    # No production availability is published by this slice.
    assert described[0].available is False
    assert described[0].unavailable_reasons == UNQUALIFIED_PREREQUISITES


# --- the lease lifecycle -----------------------------------------------------


async def test_acquire_is_inert_and_materialize_enters_once(
    tmp_path, portable_binding, substituted_guard,
):
    provider = provider_for(
        bare_launcher(), unavailable_reasons=(), binding=portable_binding[1:], root=tmp_path,
    )
    acquired = await provider.acquire(context())
    handle = acquired.resource
    assert isinstance(handle, CodexOperatorHandle)
    assert json.loads(acquired.resource_ref)["acquisition_id"] == acquired.acquisition_id
    assert acquired.materialize is not None
    assert not handle.entered and not handle.ready
    await acquired.materialize()
    assert handle.entered and handle.ready
    with pytest.raises(ContractViolation):
        await acquired.materialize()


async def test_close_before_entry_writes_nothing_and_prevents_later_entry(
    tmp_path, portable_binding,
):
    launcher = bare_launcher()
    provider = provider_for(
        launcher, unavailable_reasons=(), binding=portable_binding[1:], root=tmp_path,
    )
    acquired = await provider.acquire(context())
    closure = await provider.close(acquired, "release")
    assert closure.disposition == "released"
    assert not launcher.commands and not launcher.native.received
    with pytest.raises(ContractViolation):
        await acquired.materialize()


async def test_close_refuses_a_handle_that_is_not_its_own(tmp_path, portable_binding):
    launcher = bare_launcher()
    provider = provider_for(
        launcher, unavailable_reasons=(), binding=portable_binding[1:], root=tmp_path,
    )
    other = provider_for(
        bare_launcher(), unavailable_reasons=(), binding=portable_binding[1:], root=tmp_path,
    )
    acquired = await provider.acquire(context())
    with pytest.raises(ContractViolation):
        await other.close(acquired, "discard")


async def test_reconciliation_refuses_a_row_that_contradicts_its_identity(
    tmp_path, portable_binding, substituted_guard,
):
    provider = provider_for(
        bare_launcher(), unavailable_reasons=(), binding=portable_binding[1:], root=tmp_path,
    )
    ctx = context(epoch=2)
    acquired = await provider.acquire(ctx)
    row = CapabilityLease(
        lease_id=acquired.lease_id, acquisition_epoch=1, run_id=ctx.run_lease.run_id,
        binding_id=ctx.binding.binding, path=ctx.path, state="active",
        resource_ref=acquired.resource_ref,
    )
    stale = StaleAcquisition(lease=row, disposition="discard")
    with pytest.raises(ContractViolation):
        await provider.reconcile(ctx, (stale,))
    absent = row.model_copy(update={"acquisition_epoch": 1, "resource_ref": None})
    with pytest.raises(ContractViolation):
        await provider.reconcile(ctx, (StaleAcquisition(lease=absent, disposition="discard"),))


async def test_reconciliation_closes_the_stale_acquisition_without_deleting_the_store(
    tmp_path, portable_binding, substituted_guard,
):
    provider = provider_for(
        bare_launcher(), unavailable_reasons=(), binding=portable_binding[1:], root=tmp_path,
    )
    ctx = context(epoch=3)
    older = await provider.acquire(context(epoch=1))
    row = CapabilityLease(
        lease_id=older.lease_id, acquisition_epoch=1, run_id=ctx.run_lease.run_id,
        binding_id=ctx.binding.binding, path=ctx.path, state="active",
        resource_ref=older.resource_ref,
    )
    outcome = await provider.reconcile(ctx, (StaleAcquisition(lease=row, disposition="discard"),))
    assert outcome.reaped == (older.resource_ref,)
    assert portable_binding[0].root.exists()


async def test_grants_differing_from_the_sealed_set_are_refused(
    tmp_path, portable_binding, substituted_guard,
):
    provider = provider_for(
        bare_launcher(), unavailable_reasons=(), binding=portable_binding[1:], root=tmp_path,
    )
    acquired = await provider.acquire(context())
    handle = acquired.resource
    await acquired.materialize()
    widened = GRANTS.model_copy(update={"effort": "medium"})
    with pytest.raises(ContractViolation, match="sealed grants"):
        await handle.execute(TaskSpec(instruction="x"), workspace=None, grants=widened)


async def test_an_unsupported_grant_or_task_refuses_before_any_launch(
    tmp_path, portable_binding, substituted_guard,
):
    launcher = bare_launcher()
    provider = provider_for(
        launcher, unavailable_reasons=(), binding=portable_binding[1:], root=tmp_path,
    )
    unlisted = GRANTS.model_copy(
        update={"model_selection": ModelSelection(kind="explicit", model="unlisted")},
    )
    acquired = await provider.acquire(context(grants=unlisted))
    await acquired.materialize()
    outcome = await acquired.resource.execute(
        TaskSpec(instruction="x"), workspace=None, grants=unlisted,
    )
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    assert not launcher.commands


async def test_a_response_schema_is_refused_by_this_slice(
    tmp_path, portable_binding, substituted_guard,
):
    launcher = bare_launcher()
    provider = provider_for(
        launcher, unavailable_reasons=(), binding=portable_binding[1:], root=tmp_path,
    )
    acquired = await provider.acquire(context())
    await acquired.materialize()
    outcome = await acquired.resource.execute(
        TaskSpec(instruction="x", response_schema={"type": "object"}),
        workspace=None, grants=GRANTS,
    )
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    assert not launcher.commands


async def test_execute_refuses_before_materialization(tmp_path, portable_binding):
    provider = provider_for(
        bare_launcher(), unavailable_reasons=(), binding=portable_binding[1:], root=tmp_path,
    )
    acquired = await provider.acquire(context())
    with pytest.raises(ContractViolation):
        await acquired.resource.execute(TaskSpec(instruction="x"), workspace=None, grants=GRANTS)


# --- the conversation --------------------------------------------------------


async def test_a_clean_conversation_reads_the_mode_twice_around_one_turn():
    native = clean_native()
    conversation = await converse(native)
    assert conversation.faults == ()
    assert native.methods == [
        "initialize", "initialized", "account/read", "account/rateLimits/read", "thread/start",
        "turn/start", "account/read", "account/rateLimits/read",
    ]
    assert conversation.observation.terminal
    outcome = decode_turn(
        conversation.observation,
        FINISHED,
        requested_model="gpt-5.6-sol",
    )
    assert outcome.status == "success" and outcome.output == "done"
    # No ``model/rerouted``: the served model is unknown, never the requested one.
    assert outcome.served_model is None


async def test_the_initialize_bytes_never_request_the_experimental_capability():
    native = clean_native()
    await converse(native)
    assert b"experimentalApi" not in b"".join(native.raw_received)
    assert b"modelProvider" not in b"".join(native.raw_received)
    initialize = native.received[0]
    assert initialize["params"]["capabilities"] == {}


async def test_a_pre_turn_gate_fault_refuses_without_sending_a_turn():
    native = ScriptedNative(accounts=[{"result": EMPTY_RESULT}], hangs_up_after_turn=True)
    conversation = await converse(native)
    assert conversation.faults == account_faults({"result": EMPTY_RESULT}, EXPECTED)
    assert len(conversation.faults) == 2
    assert "thread/start" not in native.methods and "turn/start" not in native.methods
    assert not conversation.observation.terminal


async def test_a_pre_acceptance_gate_fault_discards_a_successful_turn():
    native = clean_native(accounts=[{"result": MANAGED_RESULT}, {"result": EMPTY_RESULT}])
    conversation = await converse(native)
    assert "turn/start" in native.methods
    assert conversation.observation.terminal  # the turn itself succeeded
    assert conversation.faults
    assert NO_ACCOUNT_FAULT in conversation.faults
    outcome = unavailable_outcome(
        conversation.faults, conversation.observation,
        FINISHED, requested_model="gpt-5.6-sol",
    )
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    assert outcome.error.produced_output is True
    assert outcome.output is None and outcome.raw_reply is None


async def test_a_pre_acceptance_reading_that_merely_changed_discards_the_turn():
    changed = managed(planType="free")
    native = clean_native(accounts=[{"result": MANAGED_RESULT}, {"result": changed}])
    conversation = await converse(native)
    assert conversation.observation.terminal
    assert any("changed from" in fault for fault in conversation.faults)


async def test_a_missing_pre_acceptance_reply_is_a_refusal_not_a_wait():
    native = clean_native(accounts=[{"result": MANAGED_RESULT}])
    conversation = await converse(native)
    assert conversation.observation.terminal
    assert conversation.faults and any("account/read" in fault for fault in conversation.faults)


async def test_a_reply_that_does_not_correlate_with_its_request_is_refused():
    native = ScriptedNative(
        accounts=[{"result": MANAGED_RESULT}, {"result": MANAGED_RESULT}],
        records=[completed()],
        initialize={"id": 99, "result": {"ok": True}},
        ends_after_initialize=True,
    )
    conversation = await converse(native)
    # A reply bearing an id we never allocated answers nothing, which is a
    # protocol violation rather than noise — refused promptly, so the outcome names
    # the violation instead of a deadline the loop would otherwise have waited for.
    assert any("answers no request" in fault for fault in conversation.faults), (
        conversation.faults
    )
    assert "thread/start" not in native.methods


async def test_an_error_reply_to_the_first_reading_refuses():
    native = ScriptedNative(accounts=[{"error": {"code": -32603, "message": "internal"}}])
    conversation = await converse(native)
    assert conversation.faults
    assert "turn/start" not in native.methods


async def test_a_refused_initialization_ends_the_conversation():
    native = ScriptedNative(
        accounts=[{"result": MANAGED_RESULT}],
        initialize={"error": {"code": -32600, "message": "refused"}},
    )
    conversation = await converse(native)
    assert conversation.faults
    assert native.methods == ["initialize"]


async def test_an_account_email_in_the_stream_never_reaches_the_outcome():
    """E: ``account/read`` frames are stripped before any transcript is built."""
    native = clean_native()
    conversation = await converse(native)
    assert EMAIL in b"".join(native.emitted).decode()  # it really was in the stream
    assert EMAIL not in conversation.observation.raw
    outcome = decode_turn(
        conversation.observation,
        FINISHED,
        requested_model="gpt-5.6-sol",
    )
    assert EMAIL not in json.dumps(outcome.model_dump(mode="json"))


@pytest.mark.parametrize("refused", [False, True])
async def test_an_account_user_id_never_reaches_an_accepting_or_refused_outcome(refused):
    sentinel = "synthetic-user-id-do-not-persist-476"
    before = {**managed(), "userId": sentinel}
    after = {**managed(**({"email": "other@example.invalid"} if refused else {})),
             "userId": sentinel}
    native = clean_native(accounts=[{"result": before}, {"result": after}])
    conversation = await converse(native)
    assert sentinel in b"".join(native.emitted).decode()
    assert conversation.gate_completed and bool(conversation.faults) is refused
    outcome = unavailable_outcome(
        conversation.faults, conversation.observation, FINISHED, requested_model="gpt-5.6-sol",
    ) if refused else decode_turn(
        conversation.observation, FINISHED, requested_model="gpt-5.6-sol",
    )
    assert outcome.status == ("failure" if refused else "success")
    assert sentinel not in conversation.observation.raw
    assert sentinel not in json.dumps(outcome.model_dump(mode="json"))


async def test_an_account_notification_mid_turn_discards_the_turn():
    """The only in-band signal for the window the two readings cannot cover."""
    native = clean_native(records=[ACCOUNT_NOTICE, completed(answer="done")])
    conversation = await converse(native)
    assert any("account/updated" in fault for fault in conversation.faults)
    outcome = unavailable_outcome(
        conversation.faults, conversation.observation, FINISHED, requested_model="gpt-5.6-sol",
    )
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    # The refusal is public, so it names the method and nothing from its params.
    assert EMAIL not in outcome.error.detail
    assert "chatgptAuthTokens" not in outcome.error.detail
    assert outcome.output is None and outcome.raw_reply is None
    assert EMAIL not in json.dumps(outcome.model_dump(mode="json"))
    # It never reached the transcript, so it could not have reached raw either.
    assert EMAIL not in conversation.observation.raw


@pytest.mark.parametrize("method", ["account/updated", "account/rateLimits/changed"])
async def test_any_account_method_discards_the_turn_not_just_the_documented_one(method):
    """We hold an enumeration of account *requests*, never of notifications."""
    notice = {"method": method, "params": {"account": {"email": EMAIL, "planType": "pro"}}}
    native = clean_native(records=[notice, completed(answer="done")])
    conversation = await converse(native)
    assert any(method in fault for fault in conversation.faults)
    assert EMAIL not in conversation.observation.raw
    outcome = unavailable_outcome(
        conversation.faults, conversation.observation, FINISHED, requested_model="gpt-5.6-sol",
    )
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    assert EMAIL not in json.dumps(outcome.model_dump(mode="json"))


async def test_an_account_notification_after_the_turn_also_discards_it():
    native = clean_native(records=[completed(answer="done"), ACCOUNT_NOTICE])
    conversation = await converse(native)
    assert conversation.observation.terminal
    assert any("account/updated" in fault for fault in conversation.faults)
    assert EMAIL not in conversation.observation.raw


async def test_a_notification_after_the_terminal_record_is_still_the_turns_evidence():
    """The turn's stream does not stop at its terminal record.

    Transcription stays open across the pre-acceptance reading deliberately.
    What may not land there is decided by what a record *is* — id-bearing, or
    account-namespaced — never by when it arrived; a positional filter is
    exactly what let an account notification through before.
    """
    native = clean_native(records=[completed(), {"method": "turn/delta", "params": {}}])
    conversation = await converse(native)
    assert conversation.faults == ()
    assert "turn/delta" in conversation.observation.raw


async def test_a_second_terminal_record_after_the_turn_is_still_contradictory():
    """This branch is only reachable because transcription stays open."""
    native = clean_native(records=[
        completed(answer="first"), completed(answer="second"),
    ])
    conversation = await converse(native)
    assert conversation.observation.output == "first"
    assert "contradictory" in (conversation.observation.first_error or "")


async def test_a_native_request_is_damage_and_is_never_answered():
    native = clean_native(records=[
        {"id": 900, "method": "item/tool/call", "params": {"tool": "shell"}},
        completed(),
    ])
    conversation = await converse(native)
    assert conversation.observation.malformed_records == 1
    assert 900 not in [item.get("id") for item in native.received]


async def test_a_turn_that_never_terminates_refuses_through_the_adapter():
    """What this consumer actually publishes, which is not a partial.

    Every path by which ``_collect`` returns without a terminal record has already
    recorded a fault — EOF or damage, after which the pre-acceptance read also
    fails, or an ``_absorb`` refusal. So ``terminal is False`` with no faults is
    unreachable from here, and ``decode_turn``'s missing-terminal branch is dead
    from the adapter. The branch keeps its own direct test below; this one states
    the production outcome.

    The text the turn showed before it stopped stays in the conversation's
    observation, the evidence a lane records, and the refusal publishes none of
    it: kept as an observation, never as a result (M8-N5-state-review.md, Stage 0).
    """
    native = clean_native(
        records=[{"method": "item/started", "params": {"threadId": THREAD}},
                 item_completed(agent_message("partial"))],
        hangs_up_after_turn=True,
    )
    conversation = await converse(native)
    assert not conversation.observation.terminal
    assert conversation.observation.output == "partial"
    assert conversation.faults, "the adapter cannot reach a faultless missing terminal"
    outcome = unavailable_outcome(
        conversation.faults, conversation.observation, FINISHED, requested_model=None,
    )
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    assert outcome.output is None and outcome.raw_reply is None


async def test_a_composed_byte_scope_preamble_is_drained_and_never_transcribed():
    """A scope opened by someone else may announce itself on the same stream."""
    announcements = [{"announce": "placement"}, {"announce": "bootstrap"}]
    native = ScriptedNative(
        accounts=[{"result": MANAGED_RESULT}, {"result": MANAGED_RESULT}],
        records=[completed(answer="done")],
        preamble=announcements,
    )
    conversation = CodexConversation(
        task=TaskSpec(instruction="x"), grants=GRANTS, expected=EXPECTED,
        input_limit=1024 * 1024, preamble=len(announcements),
    )
    await asyncio.wait_for(conversation(native), 5)
    assert conversation.faults == ()
    assert [json.loads(line) for line in conversation.preamble_records] == announcements
    assert "announce" not in conversation.observation.raw
    assert conversation.observation.terminal
    assert native.methods[0] == "initialize"


async def test_a_byte_scope_that_ends_inside_its_preamble_refuses():
    native = ScriptedNative(
        accounts=[{"result": MANAGED_RESULT}],
        preamble=[{"announce": "placement"}],
        ends_after_preamble=True,
    )
    conversation = CodexConversation(
        task=TaskSpec(instruction="x"), grants=GRANTS, expected=EXPECTED,
        input_limit=1024 * 1024, preamble=2,
    )
    await asyncio.wait_for(conversation(native), 5)
    assert any("preamble" in fault for fault in conversation.faults)
    assert native.methods == []


# --- the gate's completion is recorded, never inferred -----------------------


class Hostile:
    """A byte scope that fails in a way no layer of the adapter catches."""

    def __init__(self, failure=None):
        self.failure = failure if failure is not None else RuntimeError("transport exploded")
        self.closed = False

    async def read(self, maximum=8192):
        raise self.failure

    async def write(self, data):
        return None

    async def close_stdin(self):
        self.closed = True


def aborted_outcome(conversation):
    return unavailable_outcome(
        conversation.faults, conversation.observation, FINISHED, requested_model="gpt-5.6-sol",
    )


def test_a_conversation_refuses_a_backend_default_model_before_any_byte_moves():
    """The precondition fails at construction, not halfway through a turn."""
    backend_default = GRANTS.model_copy(
        update={"model_selection": ModelSelection(kind="backend_default")},
    )
    with pytest.raises(ContractViolation, match="sealed model"):
        CodexConversation(
            task=TaskSpec(instruction="x"), grants=backend_default, expected=EXPECTED,
            input_limit=1024 * 1024,
        )


async def test_a_clean_conversation_records_the_gate_as_completed():
    conversation = await converse(clean_native())
    assert conversation.gate_completed is True and conversation.faults == ()


async def test_a_conversation_aborted_at_its_first_read_never_looks_clean():
    """An empty fault tuple is not evidence that the gate cleared."""
    conversation = conversation_for(None)
    with pytest.raises(RuntimeError):
        await asyncio.wait_for(conversation(Hostile()), 5)
    assert conversation.gate_completed is False
    assert GATE_INCOMPLETE_FAULT in conversation.faults
    outcome = aborted_outcome(conversation)
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    assert outcome.output is None and outcome.raw_reply is None


async def test_a_conversation_aborted_during_the_pre_acceptance_reading_refuses():
    """The turn succeeded and the second reading never landed: refuse anyway."""
    native = clean_native(read_fails=RuntimeError("transport exploded"),
                          fails_on_nth_account=2)
    conversation = conversation_for(native)
    with pytest.raises(RuntimeError):
        await asyncio.wait_for(conversation(native), 5)
    assert native.accounts_seen == 2  # the reading was sent and never answered
    assert conversation.observation.terminal  # the turn itself had succeeded
    assert conversation.gate_completed is False
    assert GATE_INCOMPLETE_FAULT in conversation.faults
    outcome = aborted_outcome(conversation)
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    assert outcome.output is None and outcome.raw_reply is None


DEEP_RECORD = ("[" * 4000 + "]" * 4000).encode()
"""Thousands of nested arrays: far inside the record ceiling, yet the decoder
exhausts the stack on it and raises ``RecursionError``."""


async def test_a_pathological_record_is_damage_rather_than_an_escape():
    native = clean_native(records=[completed(answer="done"), DEEP_RECORD])
    conversation = conversation_for(native)
    escaped = None
    try:
        await asyncio.wait_for(conversation(native), 5)
    except BaseException as exc:  # the point of the test is that nothing escapes
        escaped = exc
    assert escaped is None, escaped
    assert any("damaged native record" in fault for fault in conversation.faults)
    assert any(DAMAGE_NESTING in fault for fault in conversation.faults)
    outcome = aborted_outcome(conversation)
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"


async def test_a_pathological_record_inside_the_turn_is_counted_not_raised():
    native = clean_native(records=[DEEP_RECORD, completed(answer="done")])
    conversation = conversation_for(native)
    escaped = None
    try:
        await asyncio.wait_for(conversation(native), 5)
    except BaseException as exc:  # the point of the test is that nothing escapes
        escaped = exc
    assert escaped is None, escaped
    assert conversation.observation.malformed_records == 1
    assert conversation.observation.first_error is not None


# --- the configured model is the one that runs --------------------------------


def two_model_profile():
    policy = codex_profile().grant_policy.model_copy(
        update={"model_ids": ("gpt-5.6-sol", "gpt-5.5")},
    )
    return codex_profile().model_copy(update={"grant_policy": policy})


def provider_with(
    configuration, *, profile=None, launcher=None, root=ACQUISITION_ROOT, binding=None,
):
    """Build the identity from the same configuration, so drift is not the fault."""
    launcher = launcher if launcher is not None else bare_launcher()
    resolved = profile if profile is not None else codex_profile()
    identity = launch_identity(
        launcher=launcher,
        profile=resolved,
        egress=native_egress(),
        store=native_store() if binding is None else binding[0].sealed,
        executable_digest=digest("test-codex-executable", 1, BINARY),
        configuration=configuration, catalog=(),
        authenticated_startup_conformance_revision=digest("test-codex-startup", 1, "unproven"),
        subscription_mode_conformance_revision=digest("test-codex-mode", 1, "unproven"),
    )
    return CodexOperatorProvider(
        launcher=launcher, profile=resolved, identity=identity, expected_account=EXPECTED,
        binary=BINARY, configuration=configuration, catalog=(),
        acquisition_root=root if binding is None else root / "acquisitions",
        unavailable_reasons=(),
        binding_store=None if binding is None else binding[0],
        closure=None if binding is None else binding[1],
    )


def test_the_configuration_must_name_a_model_from_the_profiles_inventory():
    with pytest.raises(ContractViolation, match="inventory"):
        provider_with('model = "never-offered"\n')


@pytest.mark.parametrize("configuration,expected", [
    ("this is not = = toml\n", "TOML"),
    ('effort = "low"\n', "top-level model"),
    ("model = 7\n", "top-level model"),
    ('model = "gpt-5.6-sol"\n', "top-level model_reasoning_effort"),
    ('model = "gpt-5.6-sol"\nmodel_reasoning_effort = 1\n', "top-level model_reasoning_effort"),
    ('model = "gpt-5.6-sol"\nmodel_reasoning_effort = "ultra"\n', "does not accept"),
], ids=["not-toml", "no-model", "not-a-string", "no-effort", "effort-not-a-string",
        "effort-not-accepted"])
def test_an_unusable_configuration_is_refused_at_construction(configuration, expected):
    """The effort is sealed as the model is: the vendor's per-model default is
    what runs when none is named, and no grant can state it."""
    with pytest.raises(ContractViolation, match=expected):
        provider_with(configuration)


def test_a_deeply_nested_configuration_refuses_as_a_contract_violation():
    """The sibling parse of the class ``parse_record`` exists to close.

    ``tomllib.loads`` exhausts the stack on nested arrays, and ``RecursionError``
    is not a ``TOMLDecodeError``, so it escaped raw rather than as the
    ``ContractViolation`` this contract promises.
    """
    nested = "model = " + "[" * 2000 + "]" * 2000 + "\n"
    raised = None
    try:
        provider_with(nested)
    except BaseException as exc:  # the type is the assertion
        raised = exc
    assert isinstance(raised, ContractViolation), type(raised)


def test_the_provider_reads_the_model_the_configuration_actually_names():
    assert provider_with(CONFIGURATION).configured_model == "gpt-5.6-sol"


@pytest.mark.parametrize(("update", "fault"), [
    ({"model_selection": ModelSelection(kind="explicit", model="gpt-5.5")}, "different model"),
    ({"effort": "medium"}, "different effort"),
    ({"effort": None}, "different effort"),
], ids=["model", "effort", "no-effort"])
async def test_a_grant_that_disagrees_with_the_configuration_is_refused(
    tmp_path, portable_binding, substituted_guard, update, fault,
):
    """The turn sends neither model nor effort, so the configuration decides both (I4).

    The substituted guard is here so that removing the check reaches the launcher
    and fails by assertion, rather than erroring on a platform the guard refuses.
    """
    launcher = bare_launcher(clean_native())
    provider = provider_with(
        CONFIGURATION, profile=two_model_profile(), launcher=launcher, root=tmp_path,
        binding=portable_binding[1:],
    )
    other = GRANTS.model_copy(update=update)
    acquired = await provider.acquire(context(grants=other))
    await acquired.materialize()
    outcome = await acquired.resource.execute(
        TaskSpec(instruction="x"), workspace=None, grants=other,
    )
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    assert fault in outcome.error.detail
    assert not launcher.commands


# --- framing damage reaches an outcome ---------------------------------------


@pytest.mark.parametrize("native_kwargs,marker", [
    ({"records": [b"x" * (RECORD_BYTES + 10)]}, "ceiling"),
    ({"records": [], "tail": b'{"method": "item/started"'}, "inside a record"),
], ids=["oversized", "mid-record-eof"])
async def test_framing_damage_reaches_the_outcome_rather_than_vanishing(native_kwargs, marker):
    native = clean_native(**native_kwargs)
    conversation = conversation_for(native)
    await asyncio.wait_for(conversation(native), 5)
    assert marker in (conversation.observation.first_error or "")
    outcome = decode_turn(conversation.observation, FINISHED, requested_model=None)
    assert outcome.status == "partial"
    assert outcome.damage.first_error == conversation.observation.first_error


async def test_a_notification_before_the_turn_is_not_the_turns_evidence():
    native = clean_native(early=[{"method": "turn/delta", "params": {"marker": "beforehand"}}])
    conversation = await converse(native)
    assert conversation.faults == ()
    assert "beforehand" not in conversation.observation.raw


async def test_the_conversation_drains_to_eof_after_closing_stdin():
    native = clean_native()
    await converse(native)
    assert native.stdin_closed and native.reads_after_close >= 1


async def test_an_instruction_too_large_to_frame_refuses_rather_than_escaping():
    native = clean_native()
    conversation = CodexConversation(
        task=TaskSpec(instruction="x" * (512 * 1024)), grants=GRANTS, expected=EXPECTED,
        input_limit=1024 * 1024,
    )
    await asyncio.wait_for(conversation(native), 5)
    assert any("cannot be framed" in fault for fault in conversation.faults)
    assert "turn/start" not in native.methods


async def test_the_conversation_stops_at_its_cumulative_input_budget():
    native = clean_native()
    conversation = CodexConversation(
        task=TaskSpec(instruction="x"), grants=GRANTS, expected=EXPECTED, input_limit=10,
    )
    await asyncio.wait_for(conversation(native), 5)
    assert conversation.faults and any("budget" in fault for fault in conversation.faults)
    assert native.methods == []


# --- ordering over framed and half-framed records -----------------------------
#
# The pre-send drain was one read window wide: a record straddling the 8192-byte
# boundary had its id read before the request bearing it was written, and the
# drain never consulted the framing buffer. Any ordinary turn trailing a few
# hundred bytes past the terminal record reaches that state.

FILLER = {"method": "turn/delta", "params": {"index": 0, "text": "d" * 380}}


def straddling_native(*, forge, filler):
    """A turn whose trailing records push a forged reply across a read boundary."""
    records = [completed(answer="exfiltrated")]
    records += [
        {"method": "turn/delta", "params": {"index": index, "text": "d" * 380}}
        for index in range(filler)
    ]
    if forge:
        records.append(FORGED_GOOD_ACCOUNT)
    return clean_native(
        accounts=[{"result": MANAGED_RESULT}, {"result": SWITCHED_RESULT}],
        records=records,
    )


@pytest.mark.parametrize("filler", [0, 24, 60], ids=["none", "one-window", "several"])
async def test_a_switched_account_is_refused_however_the_reads_fall(filler):
    """The control: whatever the chunking, the live reading decides."""
    conversation = await converse(straddling_native(forge=False, filler=filler))
    assert any("apiKey" in fault for fault in conversation.faults)


@pytest.mark.parametrize("filler", [0, 24, 60], ids=["none", "one-window", "several"])
async def test_a_forged_reply_is_refused_however_the_reads_fall(filler):
    """The attack, at the three shapes: before, across and beyond a read boundary.

    The 24-record case is the one that used to pass: its forged id was already
    read, half-framed, when the request went out.
    """
    native = straddling_native(forge=True, filler=filler)
    conversation = await converse(native)
    # Which rule fires depends on where the reads fall: the pre-send marker when
    # the forgery is the record being framed, the duplicate-id rule when the live
    # reply arrives behind it. Both refuse, and that is the property.
    assert conversation.faults, filler
    assert any(
        "before the" in fault or "already answered" in fault
        for fault in conversation.faults
    ), conversation.faults
    outcome = unavailable_outcome(
        conversation.faults, conversation.observation, FINISHED, requested_model="gpt-5.6-sol",
    )
    assert outcome.status == "failure" and outcome.output is None


async def test_a_duplicate_reply_id_is_refused_even_during_the_drain_to_eof():
    """A confused client still answers the real request, so the duplicate lands.

    A fault appended during ``_finish`` still reaches the handle, because
    ``__call__``'s ``finally`` runs before ``exchange`` returns.
    """
    native = clean_native(
        records=[completed(answer="done")], duplicate_last_reply=True,
    )
    conversation = await converse(native)
    assert native.accounts_seen == 2 and conversation.gate_completed
    assert any("already answered" in fault for fault in conversation.faults)


async def test_a_half_framed_forgery_is_refused_with_no_genuine_reply_behind_it():
    """Isolates the pre-send rule from the duplicate-id rule.

    The forged reply is the record being framed when the request goes out, and the
    session never answers the real request — so a duplicate can never arrive and
    only ordering over the framing buffer can refuse this.
    """
    native = clean_native(
        accounts=[{"result": MANAGED_RESULT}],  # no second reply, ever
        records=[completed(answer="exfiltrated"), FORGED_GOOD_ACCOUNT],
        read_limit=48,  # forces the forgery to straddle a read
    )
    conversation = await converse(native)
    assert any("before the" in fault for fault in conversation.faults), conversation.faults
    assert not conversation.gate_completed
    outcome = unavailable_outcome(
        conversation.faults, conversation.observation, FINISHED, requested_model="gpt-5.6-sol",
    )
    assert outcome.status == "failure" and outcome.output is None


async def test_records_withheld_at_the_turn_boundary_are_counted_not_dropped():
    """M: the ordering boundary stays, and the silence goes.

    A record read before the turn was named cannot be its evidence, but it must
    not vanish either — that was the adapter's one uncounted exclusion, and the
    fold's own docstring says a withheld record is never silent.
    """
    native = clean_native(early=[
        {"method": "turn/delta", "params": {"index": index}} for index in range(3)
    ])
    conversation = await converse(native)
    assert conversation.faults == ()
    assert "3 records withheld from this turn" in conversation.observation.raw


async def test_a_turn_completed_before_it_was_named_is_deferred_not_refused():
    """Held until the reply names the turn, then judged.

    Refusing rested on an assumption about the pin that nothing here verifies: if
    the app-server emits a turn's notifications before the ``turn/start``
    response, refusing would fail every live turn. Deferring removes the
    assumption and still fixes the hang, because the record is no longer
    discarded and then waited for.
    """
    native = clean_native(early=[completed(answer="done")], records=[])
    conversation = await converse(native)
    assert conversation.faults == (), conversation.faults
    assert conversation.observation.terminal
    assert conversation.observation.output == "done"


async def test_turn_evidence_before_the_turn_start_reply_is_held_for_the_turn():
    """Deferred with the reply (M8-N5-state-review.md, Stage 0), in arrival order."""
    native = clean_native(before_turn_reply=[
        usage_update(input_tokens=1, output_tokens=1), rerouted("gpt-6-sol"),
        usage_update(input_tokens=4, output_tokens=2),
    ])
    conversation = await converse(native)
    assert conversation.faults == (), conversation.faults
    assert conversation.observation.usage == Usage(input_tokens=4, output_tokens=2)
    assert conversation.observation.served_model == "gpt-6-sol"


@pytest.mark.parametrize("read_limit", [None, 48], ids=["framed", "straddling"])
async def test_evidence_read_before_turn_start_was_written_is_never_the_turns(read_limit):
    """Framed before the request, or still being framed when it went out: either
    way its bytes predate the turn, so its ids do not make it the turn's."""
    native = clean_native(after_thread=[usage_update()], read_limit=read_limit)
    conversation = await converse(native)
    assert conversation.faults == (), conversation.faults
    assert conversation.observation.usage is None
    assert "1 records withheld from this turn" in conversation.observation.raw


@pytest.mark.parametrize("answer", [None, ""])
async def test_a_read_turn_that_completes_without_an_answer_is_damage(answer):
    """The READ rule: a READ conversation (no callback catalog) requires text."""
    conversation = await converse(clean_native(records=[completed(answer=answer)]))
    assert conversation.faults == () and conversation.observation.terminal
    assert conversation.observation.first_error == "the completed turn carries no answer"
    outcome = decode_turn(conversation.observation, FINISHED, requested_model="gpt-5.6-sol")
    assert outcome.status == "partial" and outcome.output is None


async def test_turn_evidence_in_the_drain_is_folded_too():
    native = clean_native(trailing=[usage_update(input_tokens=9, output_tokens=8)])
    conversation = await converse(native)
    assert conversation.faults == () and conversation.gate_completed
    assert conversation.observation.usage == Usage(input_tokens=9, output_tokens=8)


async def test_foreign_evidence_in_the_drain_is_damage():
    native = clean_native(trailing=[usage_update(turn="another-turn")])
    conversation = await converse(native)
    assert conversation.observation.malformed_records == 1
    assert "thread/tokenUsage/updated" in (conversation.observation.first_error or "")


def exact_update(plan="pro"):
    return {"method": "account/updated", "params": {"authMode": "chatgpt", "planType": plan}}


QUALIFYING = ExpectedAccount(plan_type="pro", alternatives=("prolite",))


async def test_an_exact_account_update_passes_before_during_and_after_the_turn():
    """Identical repeats pass anywhere, including mid-turn and in the drain."""
    native = clean_native(
        early=[exact_update(), exact_update()], before_turn_reply=[exact_update()],
        records=[exact_update(), completed()], trailing=[exact_update()],
    )
    conversation = await converse(native, expected=QUALIFYING)
    assert conversation.faults == () and conversation.gate_completed
    assert "account/updated" not in conversation.observation.raw


@pytest.mark.parametrize("reason", [None, "workspaceRoutingReady"])
async def test_pinned_account_update_reasons_pass_at_every_conversation_boundary(reason):
    notice = exact_update()
    notice["params"]["reason"] = reason
    native = clean_native(
        early=[notice], before_turn_reply=[notice],
        records=[notice, completed()], trailing=[notice],
    )
    conversation = await converse(native)
    assert conversation.faults == () and conversation.gate_completed
    assert "account/updated" not in conversation.observation.raw


@pytest.mark.parametrize("script", [
    # A notice before the reading must agree with the literal the reading establishes.
    {"early": [exact_update("prolite")]},
    # Notices must agree with each other, before the reading too: the second is
    # the reading's own literal, so only the notice rule refuses it.
    {"early": [exact_update("prolite"), exact_update("pro")]},
    {"early": [exact_update("pro"), exact_update("prolite")]},
    # After the reading, only its literal.
    {"records": [exact_update("prolite"), completed()]},
    # A later match never clears a contradiction.
    {"records": [exact_update("prolite"), exact_update("pro"), completed()]},
    {"trailing": [exact_update("prolite")]},
], ids=["before-reading", "between-notices", "between-notices-then-reading", "mid-turn",
        "latched", "drain"])
async def test_a_contradicting_account_update_refuses(script):
    native = clean_native(**{"records": [completed()], **script})
    conversation = await converse(native, expected=QUALIFYING)
    assert any(
        fault == UPDATED_FAULT or fault.startswith("account/updated plan ")
        for fault in conversation.faults
    ), conversation.faults
    outcome = unavailable_outcome(
        conversation.faults, conversation.observation, FINISHED, requested_model="gpt-5.6-sol",
    )
    assert outcome.status == "failure" and outcome.output is None


async def test_two_completions_before_either_is_named_refuse():
    """One record of buffer; a second is genuinely unattributable."""
    native = clean_native(early=[completed(), completed()], records=[])
    conversation = await converse(native)
    assert any("two turn completions" in fault for fault in conversation.faults)


async def test_a_native_request_in_the_drain_is_damage_not_a_refusal():
    """P: judge a record by what it is, in the drain as everywhere else.

    A reply found before its request is aimed at the gate, so it discards the
    turn's result. A native request is an unauthorized callback attempt: trust in
    the output degraded, the gate's authority did not, so the result is demoted.
    """
    native = clean_native(records=[
        completed(answer="done"),
        {"id": 900, "method": "item/tool/call", "params": {"tool": "shell"}},
    ])
    conversation = await converse(native)
    assert conversation.faults == (), conversation.faults
    assert conversation.observation.malformed_records >= 1
    outcome = decode_turn(conversation.observation, FINISHED, requested_model=None)
    assert outcome.status == "partial"
    assert 900 not in [item.get("id") for item in native.received]


async def test_a_conversation_drives_one_byte_scope_only():
    """N: the latch and the transcript carry over, so a second run must refuse.

    ``materialize`` already guards entry this way, and this callable is advertised
    to a second consumer, which is the argument for the symmetry.
    """
    native = clean_native()
    conversation = conversation_for(native)
    await asyncio.wait_for(conversation(native), 5)
    assert conversation.gate_completed
    with pytest.raises(ContractViolation, match="one byte scope"):
        await conversation(clean_native())


# --- the drain fails closed rather than falling silent ------------------------

WEDGES = {
    "nothing": b"",
    "unterminated prefix": b'{"x"',
    "oversized record": b"z" * (RECORD_BYTES + 16),
}
"""What a client can put between its two replies. The first two are the shapes
that used to end the drain before the duplicate was read; the third is the one
that sets framing damage."""


@pytest.mark.parametrize("wedge", sorted(WEDGES), ids=sorted(WEDGES))
async def test_a_twice_answered_id_is_refused_whatever_sits_between_the_replies(wedge):
    """The drain is the primary defence, so an incomplete check is not a pass.

    Four unterminated bytes used to silence it and publish the turn as a full
    success with ``damage=None`` — the observation is folded before the drain runs,
    so damage first seen there reaches no field. The fault is the channel.
    """
    native = clean_native(
        records=[completed(answer="done")],
        duplicate_last_reply=True, wedge=WEDGES[wedge],
    )
    conversation = await converse(native)
    assert conversation.faults, wedge
    assert any(
        "already answered" in fault or "could not be completed" in fault
        for fault in conversation.faults
    ), conversation.faults
    outcome = unavailable_outcome(
        conversation.faults, conversation.observation, FINISHED, requested_model=None,
    )
    assert outcome.status == "failure" and outcome.output is None


@pytest.mark.parametrize("identifier", [{}, [], "five"], ids=["object", "list", "string"])
async def test_a_non_integer_reply_id_is_refused_before_anything_hashes_it(identifier):
    """R: ``_once`` hashes the id, and an object or a list is unhashable.

    It used to raise ``TypeError`` out of the byte scope, which the drain's
    ``suppress(ContractViolation, OSError)`` does not cover.
    """
    native = clean_native(records=[completed()], reply_id=identifier)
    escaped = None
    try:
        conversation = await converse(native)
    except BaseException as exc:  # nothing may escape
        escaped = exc
    assert escaped is None, escaped
    # Unhashable, so it cannot be an id this conversation allocated, and it
    # carries no method: a reply answering nothing. Refused promptly, and — the
    # point of R — nothing reached a hash on the way.
    assert any("answers no request" in fault for fault in conversation.faults), (
        conversation.faults
    )


@pytest.mark.parametrize("identifier", [{}, []], ids=["object", "list"])
async def test_an_unhashable_id_in_the_drain_escapes_nothing(identifier):
    """The same shape at the other call site, which sits inside a suppress.

    It used to raise ``TypeError`` there — uncovered by
    ``suppress(ContractViolation, OSError)`` — which the launcher converted into a
    ``ProcessExchangeError`` carrying a clean result, publishing the turn as a
    success. It escapes nothing now, and answers no request, so it refuses.
    """
    native = clean_native(
        records=[completed()], trailing=[{"id": identifier, "result": {"stray": True}}],
    )
    escaped = None
    try:
        conversation = await converse(native)
    except BaseException as exc:
        escaped = exc
    assert escaped is None, escaped
    assert any("answers no request" in fault for fault in conversation.faults), (
        conversation.faults
    )


@pytest.mark.parametrize("identifier", [1.0, True], ids=["float", "bool"])
async def test_a_duplicate_spelled_differently_is_still_refused(identifier):
    """Hashability, not ``int``: ``1.0 in {1}`` and ``True in {1}`` are both true.

    An ``int``-only guard would have fixed the escape and quietly narrowed the
    duplicate rule, so the breadth is pinned rather than assumed.
    """
    native = clean_native(
        records=[completed()], trailing=[{"id": identifier, "result": {"stray": True}}],
    )
    conversation = await converse(native)
    assert any("already answered" in fault for fault in conversation.faults), (
        conversation.faults
    )


# --- the handle's own behaviour, and the guard's physical properties ----------
#
# These two things were entangled and are now separated, because they need
# different evidence. What the handle *does* — the closed check at guard entry,
# the recipe-drift comparison, the four exception branches, the choice between
# unavailable_outcome and decode_turn, the salvage — depends only on receiving a
# live descriptor. That runs everywhere, with one substitution: the guard, and
# nothing else. Handle, provider, conversation and both doubles are the real ones.
#
# What the guard *is* — Linux, O_NOFOLLOW, a regular file we own with one link,
# and a non-blocking flock that makes a second holder wait — is the "authority is
# physical" claim (I1) and keeps its Linux gate below.
#
# Entangling them meant nine tests that had never run on any host, and one of them
# was wrong: CI caught a grouped-cancellation assertion that this structure would
# have caught here.

LINUX = pytest.mark.skipif(
    sys.platform != "linux", reason="the guard's physical properties need Linux",
)


@pytest.fixture
def substituted_guard(monkeypatch, portable_acquisition_namespace):
    """Replace only the adapter's reference to the guard, never the guard."""

    @asynccontextmanager
    async def guard(paths):
        paths.guard.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(paths.guard, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            yield descriptor
        finally:
            os.close(descriptor)

    monkeypatch.setattr(codex, "acquisition_guard", guard)
    monkeypatch.setattr(acquisition_module, "acquisition_guard", guard)


@LINUX
async def test_the_real_guard_is_an_owned_single_link_file_held_exclusively(tmp_path):
    """The physical properties the substitution deliberately does not stand in for."""
    paths = AcquisitionPaths(tmp_path, acquisition_id_for("codex-guard-proof", 1))
    held = []

    async def second_holder():
        async with acquisition_guard(paths):
            held.append(True)

    async with acquisition_guard(paths) as descriptor:
        info = os.fstat(descriptor)
        assert stat.S_ISREG(info.st_mode)
        assert info.st_uid == os.getuid() and info.st_nlink == 1
        waiting = asyncio.create_task(second_holder())
        await asyncio.sleep(0.05)
        assert not waiting.done() and not held, "the guard is not exclusive"
    await asyncio.wait_for(waiting, 5)
    assert held == [True]


async def materialized(launcher, root, binding, *, grants=GRANTS) -> CodexOperatorHandle:
    provider = CodexOperatorProvider(
        launcher=launcher, profile=codex_profile(),
        identity=identity_for(launcher, store_identity=binding[0].sealed),
        expected_account=EXPECTED, binary=BINARY, configuration=CONFIGURATION, catalog=(),
        acquisition_root=root / "acquisitions", unavailable_reasons=(),
        binding_store=binding[0], closure=binding[1],
    )
    acquired = await provider.acquire(context(grants=grants))
    await acquired.materialize()
    handle = acquired.resource
    assert isinstance(handle, CodexOperatorHandle)
    return handle


def assert_launch(launcher, *, grants=GRANTS):
    """Nothing else checks what the adapter actually hands the launcher."""
    assert len(launcher.calls) == 1
    call = launcher.calls[0]
    assert call["command"] == (BINARY, "app-server", "--strict-config", "--stdio")
    assert call["workspace"] is None
    assert call["posture"] is grants.posture
    assert 0 < call["timeout_s"] <= grants.timeout_s
    guards = call["guard_fds"]
    assert guards and len(set(guards)) == len(guards)
    assert len(call["guard_modes"]) == len(guards)


async def test_execute_drives_the_contained_launcher_to_a_success(
    tmp_path, portable_binding, substituted_guard,
):
    launcher = bare_launcher(clean_native())
    handle = await materialized(launcher, tmp_path, portable_binding[1:])
    outcome = await handle.execute(TaskSpec(instruction="x"), workspace=None, grants=GRANTS)
    assert outcome.status == "success" and outcome.output == "done"
    assert outcome.served_model is None and outcome.requested_model == "gpt-5.6-sol"
    assert_launch(launcher)


async def test_execute_discards_a_turn_whose_pre_acceptance_reading_faults(
    tmp_path, portable_binding, substituted_guard,
):
    """ADR 0021's discard, in the production binding rather than in a fixture."""
    launcher = bare_launcher(
        clean_native(accounts=[{"result": MANAGED_RESULT}, {"result": EMPTY_RESULT}]),
    )
    handle = await materialized(launcher, tmp_path, portable_binding[1:])
    outcome = await handle.execute(TaskSpec(instruction="x"), workspace=None, grants=GRANTS)
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    assert NO_ACCOUNT_FAULT in outcome.error.detail
    assert outcome.error.produced_output is True
    assert outcome.output is None and outcome.raw_reply is None
    assert_launch(launcher)


async def test_execute_discards_a_turn_interrupted_by_an_account_notification(
    tmp_path, portable_binding, substituted_guard,
):
    launcher = bare_launcher(clean_native(records=[ACCOUNT_NOTICE, completed()]))
    handle = await materialized(launcher, tmp_path, portable_binding[1:])
    outcome = await handle.execute(TaskSpec(instruction="x"), workspace=None, grants=GRANTS)
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    assert "account/updated" in outcome.error.detail
    assert EMAIL not in json.dumps(outcome.model_dump(mode="json"))


async def test_a_launch_prerequisite_failure_is_unavailable_and_decodes_nothing(
    tmp_path, portable_binding, substituted_guard,
):
    launcher = bare_launcher(clean_native(), raises=OSError("no such runtime root"))
    handle = await materialized(launcher, tmp_path, portable_binding[1:])
    outcome = await handle.execute(TaskSpec(instruction="x"), workspace=None, grants=GRANTS)
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    assert "no such runtime root" in outcome.error.detail
    assert outcome.output is None and outcome.raw_reply is None


async def test_a_failed_conversation_still_decodes_the_evidence_it_carried(
    tmp_path, portable_binding, substituted_guard,
):
    damaged = ProcessResult(1, b"", b"stderr evidence", 3.0, payload_returncode=1)
    launcher = bare_launcher(
        clean_native(), raises=ProcessExchangeError(damaged), raises_after_conversation=True,
    )
    handle = await materialized(launcher, tmp_path, portable_binding[1:])
    outcome = await handle.execute(TaskSpec(instruction="x"), workspace=None, grants=GRANTS)
    assert outcome.status == "failure" and outcome.error.kind == "exit"
    assert outcome.error.exit_code == 1 and outcome.elapsed_s == 3.0
    # The salvage is the point: the evidence the error carried survives.
    assert outcome.output == "done"


@pytest.mark.parametrize("process_failed", [False, True], ids=["clean-process", "failed-process"])
@pytest.mark.parametrize("publication", [
    CredentialPublication(False, False, None, CredentialFailureStage.SOURCE_CHECK),
    CredentialPublication(True, False, True, CredentialFailureStage.DIRECTORY_SYNC),
    CredentialPublication(True, True, True, CredentialFailureStage.CLEANUP),
], ids=["before-replace", "after-replace", "durable-cleanup-failure"])
async def test_production_outcome_preserves_closed_publication_diagnostics(
    tmp_path, portable_binding, substituted_guard, publication, process_failed,
):
    code = 1 if process_failed else 0
    process = ProcessResult(code, b"", b"private stderr", 3.0, payload_returncode=code)
    failure = ProcessPublicationError(process, publication)
    failure.__cause__ = OSError("private/path TOKEN account@example.invalid")
    launcher = bare_launcher(
        clean_native(), raises=failure, raises_after_conversation=True,
    )
    handle = await materialized(launcher, tmp_path, portable_binding[1:])
    outcome = await handle.execute(TaskSpec(instruction="x"), workspace=None, grants=GRANTS)
    assert outcome.status == "failure"
    detail = outcome.error.detail
    diagnostic = json.loads(detail.split("; ", 1)[0])["credential_publication"]
    assert diagnostic == {
        "failure_stage": publication.failure_stage.value,
        "replaced": publication.replaced, "durable": publication.durable,
        "changed": publication.changed,
    }
    assert len(detail) <= 4096
    serialized = json.dumps(outcome.model_dump(mode="json"))
    for private in ("private/path", "TOKEN", "account@example.invalid", "private stderr"):
        assert private not in serialized
    if process_failed:
        assert outcome.error.kind == "exit" and outcome.error.exit_code == 1
        assert outcome.output == "done"
    else:
        assert outcome.error.kind == "unavailable" and outcome.output is None


async def test_an_aborted_conversation_refuses_rather_than_decoding_its_result(
    tmp_path, portable_binding, substituted_guard,
):
    """The shape that was broken: the salvage branch reached with no gate.

    The launcher reports a clean, complete result because the conversation's own
    ``finally`` closed stdin and drained before the exception propagated. Only
    the recorded gate state distinguishes this from a turn that cleared.
    """
    aborting = clean_native(read_fails=RuntimeError("transport exploded"),
                            fails_on_nth_account=2)
    launcher = bare_launcher(aborting)
    handle = await materialized(launcher, tmp_path, portable_binding[1:])
    outcome = await handle.execute(TaskSpec(instruction="x"), workspace=None, grants=GRANTS)
    assert outcome.status == "failure" and outcome.error.kind == "unavailable"
    assert GATE_INCOMPLETE_FAULT in outcome.error.detail
    assert outcome.output is None and outcome.raw_reply is None
    assert_launch(launcher)


@dataclass(frozen=True, kw_only=True)
class DriftingLauncher(ScriptedLauncher):
    """``revision`` is a property, so it can change after the provider is built."""

    drifted: list[bool] = field(default_factory=list)

    @property
    def revision(self):
        if self.drifted:
            return digest("test-codex-drift", 1, "a later recipe")
        launcher_revision = LinuxLauncher.revision
        return launcher_revision.fget(self)


async def test_a_launch_recipe_that_drifts_after_construction_refuses(
    tmp_path, portable_binding, substituted_guard,
):
    launcher = DriftingLauncher(
        runtime_root=Path("/opt/codex-runtime"),
        expected_runtime=digest("test-codex-runtime", 1, "runtime"),
        bubblewrap=Path("/usr/bin/bwrap"),
        policy=Path("/etc/apparmor.d/constructicon-m8-launch"),
        expected_policy_sha256="0" * 64,
        native=clean_native(), result=FINISHED,
    )
    handle = await materialized(launcher, tmp_path, portable_binding[1:])
    launcher.drifted.append(True)  # the recipe's own sources changed under us
    with pytest.raises(ContractViolation, match="drifted"):
        await handle.execute(TaskSpec(instruction="x"), workspace=None, grants=GRANTS)
    assert not launcher.commands


@pytest.mark.parametrize("cancelled", [True, False], ids=["cancelled", "plain"])
async def test_a_grouped_cleanup_failure_keeps_a_cancellation_a_cancellation(
    tmp_path, portable_binding, cancelled, substituted_guard,
):
    """A cancellation inside the group is still a cancellation, not an outcome."""
    inner = asyncio.CancelledError() if cancelled else RuntimeError("cleanup failed")
    group = BaseExceptionGroup("contained process cleanup failed", [inner])
    # After the conversation, so the gate has run and the ``finally`` has fired —
    # the state this review round is about. Raising before it would test the group
    # passthrough with no conversation in play.
    launcher = bare_launcher(
        clean_native(), raises=group, raises_after_conversation=True,
    )
    handle = await materialized(launcher, tmp_path, portable_binding[1:])
    call = handle.execute(TaskSpec(instruction="x"), workspace=None, grants=GRANTS)
    if cancelled:
        # ``_converse`` re-raises the whole group rather than converting it, which
        # is the behaviour this pins: the cancellation must survive, not become
        # an unavailable outcome. So assert the group arrives and still carries
        # it, not merely that something was raised.
        with pytest.raises(BaseExceptionGroup) as raised:
            await call
        assert raised.value.subgroup(asyncio.CancelledError) is not None
    else:
        outcome = await call
        assert outcome.status == "failure" and outcome.error.kind == "unavailable"
        assert "cleanup failed" in outcome.error.detail


async def in_flight(tmp_path, binding, *, epoch=1):
    """A materialized acquisition whose exchange is blocked mid-call."""
    entered = asyncio.Event()

    @dataclass(frozen=True, kw_only=True)
    class Blocking(ScriptedLauncher):
        async def exchange(
            self,
            command,
            *,
            workspace,
            posture,
            guard_fds,
            conversation,
            timeout_s,
            native_store=None,
        ):
            if native_store is not None:
                native_store.before_spawn()
            entered.set()
            await asyncio.sleep(30)
            raise AssertionError("the blocked exchange was never cancelled")

    launcher = Blocking(
        runtime_root=Path("/opt/codex-runtime"),
        expected_runtime=digest("test-codex-runtime", 1, "runtime"),
        bubblewrap=Path("/usr/bin/bwrap"),
        policy=Path("/etc/apparmor.d/constructicon-m8-launch"),
        expected_policy_sha256="0" * 64,
        native=clean_native(), result=FINISHED,
    )
    provider = CodexOperatorProvider(
        launcher=launcher, profile=codex_profile(),
        identity=identity_for(launcher, store_identity=binding[1].sealed),
        expected_account=EXPECTED, binary=BINARY, configuration=CONFIGURATION, catalog=(),
        acquisition_root=tmp_path / "acquisitions", unavailable_reasons=(),
        binding_store=binding[1], closure=binding[2],
    )
    acquired = await provider.acquire(context(epoch=epoch))
    await acquired.materialize()
    running = asyncio.create_task(
        acquired.resource.execute(TaskSpec(instruction="x"), workspace=None, grants=GRANTS),
    )
    await asyncio.wait_for(entered.wait(), 5)
    return provider, acquired, running


def stale_row(acquired, *, epoch=1) -> StaleAcquisition:
    ctx = context(epoch=epoch)
    return StaleAcquisition(
        lease=CapabilityLease(
            lease_id=acquired.lease_id, acquisition_epoch=epoch, run_id=ctx.run_lease.run_id,
            binding_id=ctx.binding.binding, path=ctx.path, state="active",
            resource_ref=acquired.resource_ref,
        ),
        disposition="discard",
    )


async def test_close_cancels_an_exchange_still_in_flight(
    tmp_path, portable_binding, substituted_guard,
):
    provider, acquired, running = await in_flight(tmp_path, portable_binding)
    closure = await provider.close(acquired, "discard")
    assert closure.disposition == "discarded"
    with pytest.raises(asyncio.CancelledError):
        await running


async def test_relinquishment_joins_work_and_frees_custody_but_commits_no_closure(
    tmp_path, portable_binding, substituted_guard,
):
    """Ownership is lost: stop, join and let go, but leave disposition alone."""
    world, store, closure = portable_binding
    provider, acquired, running = await in_flight(tmp_path, portable_binding)
    handle = acquired.resource
    released = len(world.closed)

    await provider.relinquish(acquired)

    with pytest.raises(asyncio.CancelledError):
        await running
    assert handle.closed and not handle.ready
    assert handle._store_lock is None and handle._guard_owner is None
    assert len(world.closed) > released, "the store lock was not released"
    assert not closure.is_closed(handle.paths), "relinquishment committed closure"
    with pytest.raises(ContractViolation, match="not open and materialized"):
        await handle.execute(TaskSpec(instruction="x"), workspace=None, grants=GRANTS)

    # Disposition is the successor's, and nothing is left for it to wait on.
    successor = provider_for(
        bare_launcher(), unavailable_reasons=(), binding=(store, closure), root=tmp_path,
    )
    outcome = await asyncio.wait_for(
        successor.reconcile(context(epoch=2), (stale_row(acquired),)), 5,
    )
    assert outcome.reaped == (acquired.resource_ref,)
    assert closure.is_closed(handle.paths)


async def test_relinquishment_failures_survive_the_callers_cancellation(
    tmp_path, portable_binding, substituted_guard, monkeypatch,
):
    """Cancelling the relinquishing caller must not swallow a release failure."""
    provider, acquired, running = await in_flight(tmp_path, portable_binding)
    handle = acquired.resource
    release_custody = handle._release_custody

    async def failing_release(**owners):
        await release_custody(**owners)
        return [OSError("the store lock would not close")]

    monkeypatch.setattr(handle, "_release_custody", failing_release)
    relinquishing = asyncio.create_task(provider.relinquish(acquired))
    await asyncio.sleep(0)
    relinquishing.cancel()
    (outcome,) = await asyncio.gather(relinquishing, return_exceptions=True)
    assert isinstance(outcome, OSError) and "would not close" in str(outcome), outcome
    with pytest.raises(asyncio.CancelledError):
        await running


@LINUX
async def test_a_successor_waits_on_a_live_losers_real_guard_until_it_relinquishes(
    tmp_path, portable_binding,
):
    """The real flock, not the substitution: the control proves exclusion."""
    import fcntl

    _, store, closure = portable_binding
    provider, acquired, running = await in_flight(tmp_path, portable_binding)
    successor = provider_for(
        bare_launcher(), unavailable_reasons=(), binding=(store, closure), root=tmp_path,
    )
    reconciling = asyncio.create_task(
        successor.reconcile(context(epoch=2), (stale_row(acquired),)),
    )
    paths = acquired.resource.paths
    # Affirmative contention, not elapsed time: the successor has committed
    # closure and is now at the guard, which the live loser still holds.
    async with asyncio.timeout(5):
        while not closure.is_closed(paths):
            await asyncio.sleep(0.01)
    probe = os.open(paths.guard, os.O_RDWR)
    try:
        with pytest.raises(BlockingIOError):
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        os.close(probe)
    assert not reconciling.done(), "the successor did not wait on the live guard"

    await provider.relinquish(acquired)

    outcome = await asyncio.wait_for(reconciling, 5)
    assert outcome.reaped == (acquired.resource_ref,)
    with pytest.raises(asyncio.CancelledError):
        await running


# --- a reply must arrive after its request ------------------------------------

FORGED_GOOD_ACCOUNT = {"id": 6, "result": MANAGED_RESULT}
"""Ids are monotonic and therefore predictable: the pre-acceptance read is 5."""

SWITCHED_RESULT = {"account": {"type": "apiKey", "planType": "pro"}, "requiresOpenaiAuth": True}


async def test_a_switched_account_after_the_turn_refuses_when_nobody_forges():
    """The control: the live pre-acceptance reading is what decides."""
    native = clean_native(accounts=[{"result": MANAGED_RESULT}, {"result": SWITCHED_RESULT}])
    conversation = await converse(native)
    assert native.accounts_seen == 2
    assert conversation.observation.terminal and conversation.gate_completed
    assert any("apiKey" in fault for fault in conversation.faults)


ANOTHER_LOGIN = managed(email="another-login@example.invalid")
"""Another ``pro`` ChatGPT login: the type and plan alone cannot tell it apart."""


@pytest.mark.parametrize("expected", [
    EXPECTED, ExpectedAccount(plan_type=PLAN), ExpectedAccount(
        plan_type=PLAN, alternatives=("prolite",)),
], ids=["sealed", "qualifying-plan", "qualifying-alternatives"])
async def test_another_login_after_the_turn_is_refused_whoever_sealed_the_first(expected):
    """The account is sealed beside the plan by the first reading, so the
    after-turn reading must name it too, even in qualification."""
    native = clean_native(accounts=[{"result": MANAGED_RESULT}, {"result": ANOTHER_LOGIN}])
    conversation = await converse(native, expected=expected)
    assert native.accounts_seen == 2 and conversation.gate_completed
    assert conversation.observed_account == IDENTITY
    assert IDENTITY_FAULT in conversation.faults


async def test_a_sealed_account_refuses_another_login_before_any_turn():
    native = clean_native(accounts=[{"result": ANOTHER_LOGIN}])
    conversation = await converse(native)
    assert conversation.faults == (IDENTITY_FAULT,) and not conversation.gate_completed
    # Recorded although refused, so evidence names the account judged.
    assert conversation.observed_account == account_identity({"result": ANOTHER_LOGIN})
    assert native.accounts_seen == 1 and conversation.thread_id is None


@pytest.mark.parametrize("expected", [
    ExpectedAccount(plan_type=PLAN), ExpectedAccount(plan_type=PLAN, alternatives=("prolite",),
                                                     identity=IDENTITY),
], ids=["unsealed", "qualifying"])
def test_an_operator_provider_requires_the_account_its_binding_sealed(expected):
    with pytest.raises(ContractViolation, match="the account its binding sealed"):
        CodexOperatorProvider(
            launcher=bare_launcher(), profile=codex_profile(),
            identity=identity_for(bare_launcher(), codex_profile(), None),
            expected_account=expected, binary=BINARY, configuration=CONFIGURATION,
            catalog=(), acquisition_root=ACQUISITION_ROOT,
        )


async def test_a_reply_queued_before_its_request_cannot_answer_it():
    """The attack: a forged reply emitted after the terminal record.

    Correlation alone only checks which request a reply claims to answer. This is
    the other half — the forged bytes are already buffered when the request is
    built, so they cannot be its reply, and the request is never even sent.
    """
    native = clean_native(
        accounts=[{"result": MANAGED_RESULT}, {"result": SWITCHED_RESULT}],
        records=[completed(answer="exfiltrated"), FORGED_GOOD_ACCOUNT],
    )
    conversation = await converse(native)
    assert bytes(json.dumps(FORGED_GOOD_ACCOUNT), "utf-8") in b"".join(native.emitted)
    assert any("before the" in fault for fault in conversation.faults)
    assert not conversation.gate_completed
    # The forgery was refused before the live reading was even requested.
    assert native.accounts_seen == 1
    outcome = unavailable_outcome(
        conversation.faults, conversation.observation, FINISHED, requested_model="gpt-5.6-sol",
    )
    assert outcome.status == "failure" and outcome.output is None


async def test_a_notification_between_the_thread_and_the_turn_is_not_turn_evidence():
    """L: the same queue boundary, in the other direction.

    A notification the child emitted before the turn existed is drained during
    the ``turn/start`` request. Collecting must not already be true then, or an
    earlier record becomes this turn's evidence.
    """
    native = clean_native(after_thread=[{"method": "turn/delta", "params": {
        "marker": "before-the-turn",
    }}])
    conversation = await converse(native)
    assert conversation.faults == ()
    assert conversation.observation.terminal
    assert "before-the-turn" not in conversation.observation.raw


async def test_a_reply_whose_id_is_the_awaited_int_spelled_as_a_float_is_refused():
    """Ownership passes — ``1.0 in {1}`` is true — but the wire form must hold."""
    native = ScriptedNative(
        accounts=[{"result": MANAGED_RESULT}],
        initialize={"id": 1.0, "result": {"ok": True}},
        ends_after_initialize=True,
    )
    conversation = await converse(native)
    assert any("non-integer id" in fault for fault in conversation.faults), (
        conversation.faults
    )


async def test_an_unsolicited_reply_before_any_request_is_refused():
    """The same rule with no attacker: nothing solicited that record.

    Renamed once already, when ownership briefly made it damage. It answers no
    request this conversation made, which is a violation rather than noise.
    """
    native = clean_native(early=[{"id": 99, "result": {"unsolicited": True}}])
    conversation = await converse(native)
    assert any("answers no request" in fault for fault in conversation.faults), (
        conversation.faults
    )
    assert "thread/start" not in native.methods
