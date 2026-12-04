"""Fixed private model peer for the bounded Pi local READ profile."""

from __future__ import annotations

import asyncio
import inspect
import json
import re
from collections.abc import Awaitable, Callable, Collection
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from constructicon.core.errors import ContractViolation
from constructicon.core.executor import ExecutorOutcome, ProviderRouteIdentity
from constructicon.core.grants import Posture
from constructicon.core.identity import digest, parse_json_value
from constructicon.core.process import ProcessIO
from constructicon.substrate._lifetime import finish_owned
from constructicon.substrate.executors import _egress_bridge, pi_peer
from constructicon.substrate.executors._egress_bridge import PI_PORT
from constructicon.substrate.executors.linux import LinuxLauncher, LinuxLaunchProfile
from constructicon.substrate.executors.pi_peer import PiPeerRoute

LOCAL_TIMEOUT_S = 200
PI_BINARY = "/opt/pi-startup/pi/pi"
SERVER_BINARY = "/opt/pi-local/llama-server"
MODEL_FILE = "/opt/pi-local/model.gguf"

_SERVER = r"""
import http.client, json, os, socket, subprocess, sys, time

def startup_failure(code, detail):
    # Stderr can contain server logs. End with a fixed, non-sensitive marker.
    print(f'\npi-local-startup:{code}:{detail}', file=sys.stderr, flush=True)
    raise SystemExit(code)

try:
    # The HTTP pool is separate from inference and otherwise sizes from host CPUs.
    p = subprocess.Popen(['/opt/pi-local/llama-server', '--host', '/workspace/pi.sock',
                          '-m', '/opt/pi-local/model.gguf', '--ctx-size', '1024',
                          '--threads', '2', '--threads-http', '2', '--parallel', '1',
                          '--n-predict', '128',
                          '--alias', 'pi-read', '--reasoning', 'off', '--jinja'],
                         stdout=subprocess.DEVNULL)
except OSError as error:
    startup_failure(70, error.errno if error.errno is not None else '')
status = None
timed_out = False
try:
    until = time.monotonic() + 180
    while time.monotonic() < until:
        status = p.poll()
        if status is not None:
            break
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(1)
                s.connect('/workspace/pi.sock')
                s.sendall(b'GET /health HTTP/1.0\r\n\r\n')
                with http.client.HTTPResponse(s) as response:
                    response.begin()
                    healthy = response.status == 200
                if healthy:
                    st = os.lstat('/workspace/pi.sock')
                    print(json.dumps({'ready': [st.st_dev, st.st_ino],
                                      'net': os.readlink('/proc/self/ns/net')}), flush=True)
                    break
        except (OSError, http.client.HTTPException):
            pass
        time.sleep(.2)
    else:
        timed_out = True
    if status is None and not timed_out:
        p.wait()
finally:
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            if not timed_out:
                raise
            p.kill()
            p.wait(timeout=5)
if status is not None:
    startup_failure(71, status)
if timed_out:
    startup_failure(72, '')
"""

_BOOT = r"""
import os, sys
from pathlib import Path

model, *command = sys.argv[1:]
config = Path.home() / '.pi' / 'agent'
config.mkdir(parents=True)
(config / 'models.json').write_text(model)
(config / 'settings.json').write_text(
    '{"compaction":{"enabled":false},"retry":{"enabled":false,"provider":{"maxRetries":0}},'
    '"cacheWarming":"off"}')
os.execv(command[0], command)
"""

# The placeholder exists only in the private fixture config. It is neither read
# from caller state nor used for authentication by the local model server.
_MODEL_CONFIG = json.dumps({"providers": {"fixture": {
    "baseUrl": f"http://127.0.0.1:{PI_PORT}/v1", "api": "openai-completions",
    "apiKey": "fixture-key", "models": [{"id": "pi-read", "maxTokens": 128}],
}}})
LOCAL_COMMAND = (
    "/usr/bin/python3", "-I", "-c", _BOOT, _MODEL_CONFIG, PI_BINARY,
    "--mode", "rpc", "--offline", "--no-session", "--no-approve", "--no-extensions", "--no-mcp",
    "--no-skills", "--no-prompt-templates", "--no-themes", "--no-context-files",
    "--tools", "read", "--provider", "fixture", "--model", "pi-read", "--thinking", "off",
)
_SERVER_COMMAND = ("/usr/bin/python3", "-I", "-c", _SERVER)


def _network_namespace() -> str:
    return Path("/proc/self/ns/net").readlink().as_posix()


def _runtime_file(launcher: LinuxLauncher, name: str) -> None:
    root = launcher.root.resolve(strict=True)
    artifact = (root / name.lstrip("/")).resolve(strict=True)
    if not artifact.is_relative_to(root) or not artifact.is_file():
        raise ContractViolation("local Pi artifact is outside its fixed runtime")


async def _read_ready(io: ProcessIO) -> tuple[str, tuple[int, int]]:
    pending = bytearray()
    while b"\n" not in pending:
        part = await io.read(512)
        if type(part) is not bytes or not part or len(pending) + len(part) > 512:
            raise ContractViolation("local Pi peer did not emit bounded readiness")
        pending.extend(part)
    raw, _, tail = pending.partition(b"\n")
    try:
        record = parse_json_value(raw.decode("utf-8"))
    except ValueError as error:
        raise ContractViolation("local Pi peer readiness is invalid") from error
    if (tail or type(record) is not dict or set(record) != {"net", "ready"}
            or type(record["net"]) is not str
            or re.fullmatch(r"net:\[[1-9][0-9]*\]", record["net"]) is None
            or type(record["ready"]) is not list or len(record["ready"]) != 2
            or any(type(item) is not int or not 0 < item < 2**64 for item in record["ready"])):
        raise ContractViolation("local Pi peer readiness is invalid")
    device, inode = record["ready"]
    return record["net"], (device, inode)


async def _wait_owned(
    tasks: Collection[asyncio.Future[Any]], check_control: Callable[[], None],
) -> None:
    # ControlPlane cancellation records intent without cancelling the host task.
    while True:
        done, _ = await asyncio.wait(tasks, timeout=0.25, return_when=asyncio.FIRST_COMPLETED)
        check_control()
        if done:
            return


@dataclass(frozen=True)
class LocalPiPeer:
    launcher: LinuxLauncher

    def check_artifacts(self, worker: LinuxLauncher) -> None:
        for launcher in (worker, self.launcher):
            if (launcher.vendor is not None or launcher.claude is not None
                    or launcher.effective_profile is not LinuxLaunchProfile.GENERIC_WORKLOAD
                    or launcher.limits != worker.limits):
                raise ContractViolation("local Pi requires exact generic containment")
        self.launcher.check_artifacts()
        _runtime_file(worker, PI_BINARY)
        for name in (SERVER_BINARY, MODEL_FILE, "/usr/bin/python3"):
            _runtime_file(self.launcher, name)

    @property
    def identity(self) -> ProviderRouteIdentity:
        return ProviderRouteIdentity(
            build_digest=self.launcher.expected_runtime,
            configuration_digest=digest("pi-local-configuration", 1, (
                LOCAL_COMMAND, _SERVER_COMMAND, LOCAL_TIMEOUT_S, asdict(self.launcher.limits),
            )),
            policy_digest=digest("pi-local-route-policy", 1, (
                self.launcher.revision, inspect.getsource(pi_peer),
                inspect.getsource(_egress_bridge),
            )),
            conformance_revision=digest("pi-local-route-law", 1, (
                inspect.getsource(LocalPiPeer), inspect.getsource(_read_ready),
                inspect.getsource(_wait_owned),
            )),
        )

    async def run(
        self, *, directory: Path, guard_fds: tuple[int, ...], deadline: float,
        check_control: Callable[[], None],
        execute: Callable[[PiPeerRoute], Awaitable[ExecutorOutcome]],
    ) -> ExecutorOutcome:
        loop = asyncio.get_running_loop()
        check_control()
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise TimeoutError("local Pi deadline expired before peer startup")
        directory.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory.mkdir(mode=0o700)
        route = PiPeerRoute(directory)
        host_namespace = _network_namespace()
        ready: asyncio.Future[None] = loop.create_future()
        lost: asyncio.Future[None] = loop.create_future()

        async def observe(io: ProcessIO) -> None:
            namespace, identity = await _read_ready(io)
            check_control()
            if namespace == host_namespace:
                raise ContractViolation("local Pi peer shares the host network namespace")
            route.ready(identity)
            ready.set_result(None)
            # The server's stdout stays open and quiet after its sole record.
            try:
                await io.read(1)
            finally:
                lost.set_result(None)
            raise ContractViolation("local Pi peer stream ended or emitted unexpected data")

        server = asyncio.create_task(self.launcher.exchange(
            _SERVER_COMMAND, workspace=directory, posture=Posture.WRITE, guard_fds=guard_fds,
            conversation=observe, timeout_s=remaining,
        ), name="pi-local-model-server")
        worker: asyncio.Task[ExecutorOutcome] | None = None
        primary: BaseException | None = None
        try:
            async with asyncio.timeout_at(deadline):
                await _wait_owned((server, ready, lost), check_control)
                self._require_running(server, lost)
                route.require_current()

                async def run_worker() -> ExecutorOutcome:
                    check_control()
                    self._require_running(server, lost)
                    return await execute(route)

                worker = asyncio.create_task(run_worker(), name="pi-local-worker")
                await _wait_owned((server, worker, lost), check_control)
                self._require_running(server, lost)
                route.require_current()
                if worker.cancelled():
                    raise ContractViolation("local Pi worker cancelled unexpectedly")
                return worker.result()
        except BaseException as error:
            primary = error
            raise
        finally:
            await finish_owned(asyncio.create_task(self._close(route, worker, server, primary)))

    @staticmethod
    def _require_running(server: asyncio.Task[object], lost: asyncio.Future[None]) -> None:
        if server.cancelled():
            raise ContractViolation("local Pi model server cancelled unexpectedly")
        if server.done():
            server.result()
        if server.done() or lost.done():
            raise ContractViolation("local Pi model server exited during the exchange")

    @staticmethod
    async def _close(
        route: PiPeerRoute, worker: asyncio.Task[ExecutorOutcome] | None,
        server: asyncio.Task[object], primary: BaseException | None,
    ) -> None:
        errors: list[BaseException] = []
        try:
            route.revoke()
        except BaseException as error:
            errors.append(error)
        tasks = tuple(task for task in (worker, server) if task is not None)
        for task in tasks:
            if not task.done():
                task.cancel()
        results = await asyncio.gather(*tasks, return_exceptions=True)
        # Control loss or one child's failure may have been observed before the
        # other child's simultaneous failure. Keep both until the caller sees them.
        for result in results:
            if (isinstance(result, BaseException) and not isinstance(result, asyncio.CancelledError)
                    and result is not primary and all(result is not error for error in errors)):
                errors.append(result)
        if errors:
            if primary is not None:
                errors.insert(0, primary)
            raise BaseExceptionGroup("local Pi exchange teardown failed", errors)
