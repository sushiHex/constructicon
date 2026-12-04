"""Durable local Pi READ with scripted vendor bytes and portable host primitives."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from constructicon.api.control import ControlPlane
from constructicon.api.system import Constructicon
from constructicon.core.control import CancellationResult, RunSubmission
from constructicon.core.grants import ModelSelection, Posture
from constructicon.core.manifest import parse_manifest_json
from constructicon.core.run import RunStatus
from constructicon.substrate._lifetime import finish_owned
from constructicon.substrate.executors import pi_local
from constructicon.substrate.executors.linux import LinuxLaunchProfile, ProcessResult
from constructicon.substrate.executors.pi_provider import PiReadProvider
from constructicon.substrate.executors.pi_read import PI_LOCAL_MODEL
from tests.api.test_common_workspace_read import descriptors, graph, register
from tests.api.test_control_response_loss import RUN_ACTOR
from tests.conftest import await_attempt_terminal
from tests.piworld import PeerIO, record
from tests.substrate.test_pi_provider import PortableLauncher, wait
from tests.substrate.test_pi_provider import world as world
from tests.substrate.test_pi_read import grants

CAPABILITY = "pi-read-local"
VALUE = "leased workspace bytes"


def exact_answer(events):
    (settled,) = (event for event in events if event["type"] == "agent_end")
    # The scripted cycle shares this message across message_end, turn_end and agent_end.
    (answer,) = settled["messages"][-1]["content"]
    answer["text"] = answer["text"].removeprefix("Read: ")
    return events


class ReadyIO:
    """Fragmented, source-shaped readiness followed by an active peer."""

    def __init__(self, peer_eof):
        self.ready = bytearray(record({"ready": [11, 13], "net": "net:[2]"}))
        self.peer_eof = peer_eof

    async def read(self, maximum=8192):
        if not self.ready:
            await self.peer_eof.wait()
            return b""
        count = min(maximum, 7)
        chunk = bytes(self.ready[:count])
        del self.ready[:count]
        return chunk


class LocalExchange:
    """Expose precisely when the two transport calls are active and joined."""

    def __init__(self, worker, *, block):
        self.host = worker
        self.block = block
        self.worker_io = None
        self.worker_ready = asyncio.Event()
        self.worker_joined = asyncio.Event()
        self.worker_cancelled = asyncio.Event()
        self.peer_eof = asyncio.Event()
        self.peer_stopping = asyncio.Event()
        self.finish_peer = asyncio.Event()
        self.peer_joined = asyncio.Event()
        self.revoked = asyncio.Event()
        self.peer_path = None
        self.route_identity = None
        self.peer_calls = self.worker_calls = 0

    def route(self, directory):
        assert self.peer_path is None
        self.peer_path = directory
        assert directory.is_dir()
        return self

    def ready(self, reported):
        assert self.peer_calls == 1 and not self.revoked.is_set()
        self.route_identity = tuple(reported)

    def require_current(self):
        assert self.route_identity == (11, 13) and not self.revoked.is_set()
        return self.peer_path / "pi.sock", self.route_identity

    def revoke(self):
        assert not self.revoked.is_set()
        self.revoked.set()

    async def server(self, command, *, workspace, guard_fds, conversation, posture,
                     timeout_s, **kwargs):
        self.peer_calls += 1
        assert command[0] == "/usr/bin/python3"
        assert workspace == self.peer_path and posture is Posture.WRITE
        assert tuple(self.host.held_guards.values()) == guard_fds
        assert 0 < timeout_s <= 10 and not kwargs.get("pi_peer")

        async def join():
            self.peer_stopping.set()
            await self.finish_peer.wait()
            self.peer_joined.set()

        try:
            await conversation(ReadyIO(self.peer_eof))
        finally:
            await finish_owned(asyncio.create_task(join()))

    async def worker(self, command, *, workspace, guard_fds, conversation, posture,
                     timeout_s, pi_peer):
        self.worker_calls += 1
        assert command[0] == "/usr/bin/python3"
        assert pi_peer is self and self.peer_calls == 1
        self.require_current()
        assert workspace != self.peer_path and posture is Posture.READ
        assert tuple(self.host.held_guards.values()) == guard_fds
        assert 0 < timeout_s <= 10
        fixture = Path(workspace, "fixture.txt")
        before = fixture.read_bytes()
        assert before == VALUE.encode()
        assert {path.name for path in workspace.iterdir()} == {"fixture.txt"}
        self.worker_io = PeerIO(workspace, transform=exact_answer)
        try:
            await conversation(self.worker_io)
            assert self.worker_io.eof
            (call,) = conversation.decoder.calls.values()
            assert call.started and call.ended and call.result is not None
            assert call.arguments == {"path": "fixture.txt"}
            assert call.content == [{"type": "text", "text": VALUE}]
            self.worker_ready.set()
            if self.block:
                await asyncio.Future()
            return ProcessResult(0, bytes(self.worker_io.history), b"", .01,
                                 payload_returncode=0)
        except asyncio.CancelledError:
            self.worker_cancelled.set()
            raise
        finally:
            assert fixture.read_bytes() == before
            assert {path.name for path in workspace.iterdir()} == {"fixture.txt"}
            self.worker_joined.set()


def runtime_file(launcher, name):
    path = launcher.root / name
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(name.encode())


@pytest.mark.parametrize(
    ("mode", "expected_terminal"),
    [("complete", "RunSucceeded"), ("cancel", "RunCancelled"), ("shutdown", None),
     ("peer-eof", "RunFailed")],
)
async def test_durable_local_read_joins_peer_before_finalizing_lease(
    world, tmp_path, monkeypatch, mode, expected_terminal,
):
    _fixture_system, journal, fixture_provider, workspace, worker, _facts = world
    server = PortableLauncher(tmp_path / "server-runtime")
    for launcher in (worker, server):
        launcher.claude = None
        launcher.effective_profile = LinuxLaunchProfile.GENERIC_WORKLOAD
    runtime_file(worker, "opt/pi-startup/pi/pi")
    runtime_file(server, "opt/pi-local/llama-server")
    runtime_file(server, "opt/pi-local/model.gguf")
    exchange = LocalExchange(worker, block=mode != "complete")
    monkeypatch.setattr(pi_local, "PiPeerRoute", exchange.route)
    monkeypatch.setattr(pi_local, "_network_namespace", lambda: "net:[1]")
    monkeypatch.setattr(server, "exchange", exchange.server)
    monkeypatch.setattr(worker, "exchange", exchange.worker)
    provider = PiReadProvider.local(
        worker, server, workspace_provider=workspace,
        workspace_capability_id=fixture_provider.workspace_capability_id,
        workspace_revision=fixture_provider.workspace_revision,
        acquisition_root=tmp_path / "local-executor",
    )
    await provider.qualify()
    assert provider.identity.provider_route is not None
    assert fixture_provider.identity.provider_route is None
    assert provider.identity.revision != fixture_provider.identity.revision
    local_grants = grants().model_copy(update={
        "model_selection": ModelSelection(kind="explicit", model=PI_LOCAL_MODEL),
    })
    system = Constructicon(
        journal=journal, root_grants=local_grants,
        capabilities={CAPABILITY: provider, provider.workspace_capability_id: workspace},
        catalog=descriptors(
            CAPABILITY, provider, provider.workspace_capability_id, provider.workspace_revision,
        ),
    )
    control = ControlPlane(system=system, store=journal)
    before = workspace.authority.read_ref(workspace.target_ref)
    assert before is not None
    shutdown = None
    await control.startup()
    try:
        await register(control)
        submitted = await control.runs_start(
            RUN_ACTOR, proposal=graph(CAPABILITY, provider.workspace_capability_id),
            inputs={"issue": {"title": "fixture.txt"}},
            idempotency_key=f"local-pi-{mode}",
        )
        assert isinstance(submitted, RunSubmission), submitted
        run_id = submitted.run_id
        await wait(exchange.worker_ready)
        if mode != "complete":
            assert not exchange.worker_joined.is_set() and not exchange.revoked.is_set()
            if mode == "cancel":
                cancelled = await control.runs_cancel(
                    RUN_ACTOR, run_id=run_id, idempotency_key="cancel-active-local-pi",
                )
                assert isinstance(cancelled, CancellationResult) and (
                    cancelled.status == "cancel_requested"
                )
                assert journal.cancel_requested(run_id)
            elif mode == "shutdown":
                shutdown = asyncio.create_task(control.shutdown())
            else:
                exchange.peer_eof.set()
        await wait(exchange.peer_stopping)
        await wait(exchange.worker_joined)
        assert exchange.revoked.is_set()
        assert exchange.worker_cancelled.is_set() == (mode != "complete")
        assert not exchange.peer_joined.is_set()
        assert worker.held_guards
        rows = journal.capability_leases(run_id)
        assert len(rows) == 2 and {row.binding_id for row in rows} == {"executor", "workspace"}
        assert all(row.state == "active" for row in rows)
        assert journal.checkpoint(run_id, rows[0].path) is None
        assert journal.latest_terminal_event(run_id) is None
        exchange.finish_peer.set()
        if shutdown is not None:
            async with asyncio.timeout(10):
                await shutdown
            assert journal.run_state(run_id).status is RunStatus.RUNNING
            assert not journal.cancel_requested(run_id)
        else:
            terminal = await await_attempt_terminal(journal, run_id, baseline_event_seq=0,
                                                     timeout_s=10)
            assert terminal.kind == expected_terminal
        final_rows = journal.capability_leases(run_id)
        assert {row.lease_id for row in final_rows} == {row.lease_id for row in rows}
        disposition = "released" if mode == "complete" else "discarded"
        assert all(row.state == "closed" and row.disposition == disposition
                   for row in final_rows)
    finally:
        exchange.finish_peer.set()
        await control.shutdown()

    assert exchange.peer_joined.is_set() and not worker.held_guards
    assert exchange.worker_calls == exchange.peer_calls == 1
    state, prompt = map(json.loads, exchange.worker_io.writes)
    assert state["type"] == "get_state" and prompt["type"] == "prompt"
    assert prompt["message"] == (
        'Call the read tool once with these exact JSON arguments: {"path": "fixture.txt"}. '
        "Reply with its exact content only, either bare or in a single Markdown code fence."
    )
    manifest_hash = journal.run_manifest_hash(run_id)
    assert manifest_hash is not None
    manifest_json = journal.load_manifest_json(manifest_hash)
    assert manifest_json is not None
    manifest = parse_manifest_json(manifest_json)
    bindings = {binding.binding: binding for binding in manifest.capability_bindings}
    assert bindings["executor"].capability_id == CAPABILITY
    assert bindings["executor"].revision == provider.identity.revision
    assert bindings["workspace"].revision == provider.workspace_revision
    assert bindings["executor"].effective_grants == local_grants
    checkpoint = journal.checkpoint(run_id, rows[0].path)
    if mode == "complete":
        assert checkpoint is not None
        assert checkpoint.outputs["summary"].payload == VALUE
    else:
        assert checkpoint is None
    assert workspace.authority.read_ref(workspace.target_ref) == before
    assert not list(workspace.root.glob("payloads/*"))
    assert not list(provider.acquisition_root.glob("payloads/*"))


async def test_local_peer_preserves_both_exchange_failures_from_one_turn(tmp_path, monkeypatch):
    exchange = LocalExchange(None, block=False)
    monkeypatch.setattr(pi_local, "PiPeerRoute", exchange.route)
    monkeypatch.setattr(pi_local, "_network_namespace", lambda: "net:[1]")
    worker_error = OSError("worker join failure")
    server_error = OSError("server join failure")

    class BrokenPeerIO(ReadyIO):
        async def read(self, maximum=8192):
            data = await super().read(maximum)
            if not data:
                raise server_error
            return data

    async def server(_command, **kwargs):
        exchange.peer_calls += 1
        await kwargs["conversation"](BrokenPeerIO(exchange.peer_eof))

    async def worker(route):
        assert route is exchange
        # Wake the server's blocked reader before the worker's done callback.
        # Both exchanges raise before the waiter can select the primary.
        exchange.peer_eof.set()
        raise worker_error

    peer = pi_local.LocalPiPeer(SimpleNamespace(exchange=server))
    with pytest.raises(ExceptionGroup) as caught:
        await peer.run(
            directory=tmp_path / "peer", guard_fds=(17,),
            deadline=asyncio.get_running_loop().time() + 10,
            check_control=lambda: None, execute=worker,
        )

    assert caught.value.exceptions == (server_error, worker_error)
    assert exchange.revoked.is_set()
