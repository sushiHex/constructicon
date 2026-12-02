"""One concrete, networkless Linux launch recipe and bounded subprocess pump.

Backend adapters and contained Git/gates consume this boundary; it knows no
models, command journal, lease disposition, or graph scheduling. Provisioning
is an operator action, never an import or runtime fallback.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import math
import os
import stat
import struct
import sys
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import asdict, dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Literal

from constructicon.core.errors import ContractViolation
from constructicon.core.grants import Posture
from constructicon.core.identity import Digest, digest
from constructicon.core.process import ProcessIO
from constructicon.substrate._lifetime import finish_owned
from constructicon.substrate.executors._egress_bridge import BRIDGE_SCRIPT
from constructicon.substrate.executors._supervisor import (
    CLAUDE_BOOTSTRAP_LABEL,
    CLAUDE_NATIVE_LABEL,
    NAMESPACE_SCRIPT,
)
from constructicon.substrate.executors.claude_native import (
    ADMIN_ROOT,
    ANTHROPIC_ROOT,
    CONFIG_ROOT,
    CREDENTIAL_MOUNT,
    MCP_MOUNT,
    POLICY_MOUNT,
    SECURE_ROOT,
    STORAGE_PARENT,
    ClaudeNativeLayout,
    ClaudeNativeRecipe,
    ClaudeNativeStoreMount,
    ClaudeNativeVendor,
    native_environment,
)
from constructicon.substrate.executors.claude_native import VENDOR_MOUNT as CLAUDE_VENDOR_MOUNT
from constructicon.substrate.executors.codex_stage import CredentialStage
from constructicon.substrate.executors.credential_stage import (
    CredentialPublication,
    CredentialPublicationError,
    publish_credential,
)
from constructicon.substrate.executors.egress import ZONE_SOCKET, EgressSocket
from constructicon.substrate.executors.operator_store import BindingCheck
from constructicon.substrate.executors.pi_peer import PiPeerRoute

SUPERVISOR_PATH = Path(NAMESPACE_SCRIPT.removeprefix("/"))
BWRAP_SHA256 = "e318903862396f96de3df57264e0158682b952fd3fb53ac23d876413e7b30f71"
_PROBE = """
import ctypes, errno, json, os
from pathlib import Path
libc = ctypes.CDLL(None, use_errno=True)
nested = libc.unshare(0x10000000)
print(json.dumps({
    'namespaces': {n: os.readlink('/proc/self/ns/' + n)
                   for n in ('user', 'mnt', 'pid', 'ipc', 'uts', 'net')},
    'profile': Path('/proc/self/attr/current').read_text().strip(),
    'status': '\\n'.join(line for line in Path('/proc/self/status').read_text().splitlines()
                        if line.startswith(('NoNewPrivs:', 'CapEff:'))),
    'nested_denied': nested == -1 and ctypes.get_errno() in (errno.EACCES, errno.EPERM),
    'sys_absent': not Path('/sys').exists(),
}))
"""


def _sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require_fixed_artifact(path: Path) -> None:
    """The service cannot replace a trusted tool or any of its ancestors."""

    info = path.stat()
    if path.is_symlink() or info.st_uid != 0 or info.st_mode & 0o6022:
        raise ContractViolation("launcher artifacts must be fixed root-owned files")
    for parent in path.parents:
        info = parent.stat()
        if info.st_uid != 0 or info.st_mode & 0o022:
            raise ContractViolation(f"launcher ancestor {parent} must be root-owned")


def runtime_inventory(root: Path, *, require_immutable: bool = True) -> list[tuple[str, int, str]]:
    """Hash actual installed content and topology, never version text or paths.

    The operator supplies a dedicated root-owned closure. Symlink targets are
    bytes, not host paths to follow; no device, socket, or writable file belongs
    in an immutable userspace. Immutability prevents check-to-mount replacement.
    """

    if not root.is_dir() or root.is_symlink():
        raise ContractViolation("runtime root must be a real directory")
    entries: list[tuple[str, int, str]] = []
    for path in [root, *sorted(root.rglob("*"))]:
        info = path.lstat()
        mode = stat.S_IMODE(info.st_mode)
        if require_immutable and (
            info.st_uid != 0 or (not stat.S_ISLNK(info.st_mode) and mode & 0o6222)
        ):
            raise ContractViolation("runtime content must be root-owned and immutable")
        name = path.relative_to(root).as_posix()
        if stat.S_ISLNK(info.st_mode):
            if not path.resolve().is_relative_to(root.resolve()):
                raise ContractViolation("runtime symlink leaves the immutable closure")
            content = "link:" + os.readlink(path)
        elif stat.S_ISDIR(info.st_mode):
            content = "directory"
        elif stat.S_ISREG(info.st_mode):
            content = "sha256:" + _sha(path)
        else:
            raise ContractViolation("runtime contains a non-file entry")
        entries.append((name, mode, content))
    return entries


def runtime_digest(root: Path, *, require_immutable: bool = True) -> Digest:
    return digest(
        "linux-runtime-root", 1, runtime_inventory(root, require_immutable=require_immutable),
    )


@dataclass(frozen=True)
class ProcessLimits:
    input_bytes: int = 1024 * 1024
    artifact_bytes: int = 16 * 1024 * 1024
    stdout_bytes: int = 32 * 1024 * 1024
    record_bytes: int = 4 * 1024 * 1024
    stderr_bytes: int = 64 * 1024

    def __post_init__(self) -> None:
        if any(type(value) is not int or value <= 0 for value in asdict(self).values()):
            raise ValueError("process byte limits must be positive integers")


@dataclass(frozen=True)
class ProcessResult:
    returncode: int
    stdout: bytes
    stderr: bytes
    elapsed_s: float
    timed_out: bool = False
    bound_exceeded: str | None = None
    # Only the private trusted-reaper channel can supply this observation.
    payload_returncode: int | None = None


DEFAULT_PROCESS_LIMITS = ProcessLimits()

Conversation = Callable[[ProcessIO], Awaitable[None]]


NATIVE_HOME = "/tmp/home/.codex"
"""The native zone's vendor home: a fresh tmpfs directory, disposable with it."""

VENDOR_MOUNT = "/opt/codex"
CATALOG_MOUNT = "/opt/codex-models.json"
"""Where the launch set's vendor tree and sealed model catalog appear in the zone.

The runtime image carries only the two empty mount points; the tree is bound
read-only from the launch set (M8-N4-state-review.md, host-runtime interface
item 1), and the catalog is the launcher's seal of the launch set's catalog
(``sealed_catalog``)."""

ENVIRONMENTS_MOUNT = f"{NATIVE_HOME}/environments.toml"
NATIVE_ENVIRONMENTS = b"include_local = false\n"
"""No execution environment: with no default and no local one, the vendor's
default is ``Disabled`` (``exec-server/src/environment_toml.rs:236-248``), so
no environment-backed tool registers."""


def sealed_catalog(source: bytes) -> bytes:
    """The catalog the zone receives: every entry's tool selectors closed.

    At rust-v0.160.1 these four fields outrank the configuration
    (M8-N5-native-tool-inventory.md): a patch tool whenever an environment
    exists, code mode's ``exec`` and ``wait``, the collaboration tools, and the
    ``clock`` and asynchronous user-input tools. ``tool_mode`` is spelled out,
    since a missing or unknown value falls back to the feature flags. Nothing
    else changes in any entry, so a pin bump that moves the sealed choice stays
    covered and no model's identity or instructions move.
    """

    catalog = json.loads(source)
    for entry in catalog["models"]:
        entry.update(apply_patch_tool_type=None, tool_mode="direct",
                     multi_agent_version=None, experimental_supported_tools=[])
    return (json.dumps(catalog, sort_keys=True) + "\n").encode()

TRUST_BUNDLE = "/etc/ssl/certs/ca-certificates.crt"
"""The zone's one trust store: the runtime image's copy of the host bundle.

Installation admits it with the rest of the image, so ``runtime_digest`` pins
its bytes and every launch rechecks them. ``CODEX_CA_CERTIFICATE`` names it to
the vendor:
- the client's HTTP stack then switches to rustls and adds these roots, and
  reqwest adds the compiled-in Mozilla roots and the native roots beside them
  (``http-client/src/custom_ca.rs:296-330``, reqwest ``client.rs:683-702`` at
  rust-v0.160.1);
- its websocket stack layers them over the native roots, which it finds at this
  same standard path.

A CA in this file is therefore what the client needs, and it is not all it
trusts: setting the variable widens trust rather than narrowing it, and a TLS
protocol-version fallback trusts the Mozilla set too. So trust roots are not a
containment control here. The egress relay is: every connection must reach a
sealed, address-pinned destination. Without this store, the pinned client's
default TLS found no roots in the zone (#77, S3)."""


def _require_root_fixed(info: os.stat_result, *, kind: int) -> None:
    if stat.S_IFMT(info.st_mode) != kind or info.st_uid != 0 or info.st_mode & 0o6022:
        raise ContractViolation("the native vendor content must be root-owned and fixed")


@dataclass(frozen=True)
class NativeVendor:
    """The launch set's installed vendor package and catalog, bound, never copied.

    verify-launch checks both against their pinned digests at installation and
    requalification. Rehashing the ~340 MB tree on every launch would cost each
    launch, containment test and mutant up to ~0.7 s, so a launch checks custody
    only (orchestrator decision, 2026-09-24):
    - every entry is a real directory or regular file, never a link or device;
    - every entry is root-owned, with no set-id bit and no group or other write;
    - every ancestor is root-owned and not group- or other-writable.

    Nothing but root can then change what the zone receives between this check
    and the mount.
    """

    tree: Path
    catalog: Path

    def check(self) -> None:
        for path in (self.tree, self.catalog):
            if not path.is_absolute():
                raise ContractViolation("the native vendor content needs absolute paths")
            for parent in path.parents:
                info = os.stat(parent)
                if info.st_uid != 0 or info.st_mode & 0o022:
                    raise ContractViolation(f"native vendor ancestor {parent} must be root-owned")
        _require_root_fixed(os.lstat(self.catalog), kind=stat.S_IFREG)
        pending = [self.tree]
        _require_root_fixed(os.lstat(self.tree), kind=stat.S_IFDIR)
        while pending:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    info = os.lstat(entry.path)
                    if stat.S_ISDIR(info.st_mode):
                        _require_root_fixed(info, kind=stat.S_IFDIR)
                        pending.append(Path(entry.path))
                    else:
                        _require_root_fixed(info, kind=stat.S_IFREG)


@dataclass(frozen=True)
class NativeStoreMount:
    """One trusted native-only layout, never a caller-selected mount catalogue.

    The zone receives a disposable staged home and sealed configuration by
    descriptor. The canonical store stays outside it. The binding owns its
    retained lock through reap and opaque publication (ADR 0028). The egress
    leaf travels only with the native store, so no worker launch can carry it.
    """

    lock_fd: int
    configuration_fd: int
    credential_fd: int
    before_spawn: Callable[[], BindingCheck]
    egress: EgressSocket | None = None
    store_fd: int | None = None
    stage_fd: int | None = None
    publication: CredentialPublication | None = None
    after_reap: Callable[[], BindingCheck] | None = None
    in_use: bool = False

    def __post_init__(self) -> None:
        fds = (self.lock_fd, self.configuration_fd, self.credential_fd)
        if any(type(fd) is not int or fd < 0 for fd in fds) or len(set(fds)) != len(fds):
            raise ContractViolation("the native store requires three distinct descriptors")

    @property
    def mount_fds(self) -> tuple[int, int]:
        """The descriptors bubblewrap itself must receive, in argv order."""

        if self.stage_fd is None:
            raise ContractViolation("the Codex credential stage has not been prepared")
        return (self.configuration_fd, self.stage_fd)

    def check_publication(self) -> BindingCheck:
        checked = (self.after_reap or self.before_spawn)()
        if not isinstance(checked, BindingCheck):
            raise ContractViolation("the native store did not complete its publication check")
        return checked


_F_LINUX_SPECIFIC_BASE = 1024
_UAPI_SEALS = {
    # Linux UAPI include/uapi/linux/fcntl.h: F_ADD_SEALS and F_GET_SEALS are
    # F_LINUX_SPECIFIC_BASE + 9 and + 10; the seal bits are 1, 2, 4 and 8.
    "F_ADD_SEALS": _F_LINUX_SPECIFIC_BASE + 9,
    "F_GET_SEALS": _F_LINUX_SPECIFIC_BASE + 10,
    "F_SEAL_SEAL": 0x0001,
    "F_SEAL_SHRINK": 0x0002,
    "F_SEAL_GROW": 0x0004,
    "F_SEAL_WRITE": 0x0008,
}
_UAPI_MEMFD = {
    # Linux UAPI include/uapi/linux/memfd.h.
    "MFD_CLOEXEC": 0x0001,
    "MFD_ALLOW_SEALING": 0x0002,
}


def seal_constants(fcntl_module: object) -> tuple[int, int, int]:
    """``(F_ADD_SEALS, F_GET_SEALS, the four seals)``: the module's, else the UAPI's.

    Some CPython builds, including CI's uv-managed 3.11, omit the seal names. A
    wrong fallback cannot pass silently: :func:`sealed_data_fd` reads the seals
    back and refuses anything but exactly the four it applied.
    """

    value = {name: getattr(fcntl_module, name, uapi) for name, uapi in _UAPI_SEALS.items()}
    return value["F_ADD_SEALS"], value["F_GET_SEALS"], (
        value["F_SEAL_WRITE"] | value["F_SEAL_GROW"] | value["F_SEAL_SHRINK"]
        | value["F_SEAL_SEAL"]
    )


def memfd_flags(os_module: object) -> int:
    """``MFD_CLOEXEC | MFD_ALLOW_SEALING``: the module's, else the UAPI's."""

    return int(getattr(os_module, "MFD_CLOEXEC", _UAPI_MEMFD["MFD_CLOEXEC"])) | int(
        getattr(os_module, "MFD_ALLOW_SEALING", _UAPI_MEMFD["MFD_ALLOW_SEALING"]),
    )


def sealed_data_fd(data: bytes) -> int:
    """A sealed memfd holding exactly ``data``, positioned for bubblewrap's read.

    Sealing makes the content immutable before anything checks it, so the bytes
    verified here are the bytes ``--ro-bind-data`` copies into the zone. The
    seals are read back and must be exactly the four applied: an affirmative
    fact, never an assumption about which constants this build exposes.
    """

    if sys.platform != "linux":
        raise ContractViolation("sealed native configuration requires Linux")
    import fcntl

    if not hasattr(os, "memfd_create"):
        raise ContractViolation("this Python cannot create a memfd")
    add_seals, get_seals, seals = seal_constants(fcntl)
    fd = os.memfd_create("constructicon-native-data", memfd_flags(os))
    try:
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            if written <= 0:
                raise ContractViolation("the sealed native data was not written")
            view = view[written:]
        fcntl.fcntl(fd, add_seals, seals)
        if fcntl.fcntl(fd, get_seals) != seals:
            raise ContractViolation("the native data is not sealed exactly as applied")
        if os.pread(fd, len(data) + 1, 0) != data:
            raise ContractViolation("the sealed native data differs from what was written")
        os.lseek(fd, 0, os.SEEK_SET)
    except BaseException:
        os.close(fd)
        raise
    return fd


@dataclass(frozen=True)
class NativeLayout:
    """The launcher's own native data for one launch, by sealed descriptor.

    Its content is fixed here, never chosen by a caller: no execution
    environment, and the launch set's catalog with its tool selectors closed.
    Together with the configuration they leave the model only the admitted
    callback (M8-N5-native-tool-inventory.md). The catalog is read after the
    probe's custody check, from the one file custody admitted.
    """

    environments_fd: int
    catalog_fd: int | None

    @classmethod
    def seal(cls, vendor: NativeVendor | None) -> NativeLayout:
        environments = sealed_data_fd(NATIVE_ENVIRONMENTS)
        try:
            if vendor is None:
                return cls(environments, None)
            try:
                catalog = sealed_catalog(vendor.catalog.read_bytes())
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise ContractViolation("the launch set's catalog cannot be sealed") from exc
            return cls(environments, sealed_data_fd(catalog))
        except BaseException:
            os.close(environments)
            raise

    @property
    def mount_fds(self) -> tuple[int, ...]:
        return tuple(fd for fd in (self.environments_fd, self.catalog_fd) if fd is not None)

    def close(self) -> None:
        for fd in self.mount_fds:
            os.close(fd)


class ProcessExchangeError(Exception):
    """A failed conversation with captured evidence after completed teardown."""

    def __init__(self, result: ProcessResult) -> None:
        super().__init__("contained process conversation failed")
        self.result = result


class ProcessPublicationError(ProcessExchangeError):
    """Reaped native result whose staged credential failed publication."""

    def __init__(self, result: ProcessResult, publication: CredentialPublication) -> None:
        super().__init__(result)
        self.publication = publication


def _publish_stage(stage: CredentialStage, mount: NativeStoreMount) -> None:
    assert mount.store_fd is not None
    try:
        publication = publish_credential(
            stage.fd, mount.store_fd, owner_uid=os.fstat(stage.fd).st_uid,
            check_custody=mount.check_publication,
        )
    except CredentialPublicationError as exc:
        object.__setattr__(mount, "publication", CredentialPublication(
            replaced=exc.replaced, durable=exc.durable, changed=exc.changed,
            failure_stage=exc.stage,
        ))
        raise
    object.__setattr__(mount, "publication", publication)


class _OwnedStop(ContractViolation):
    """An interrupted operation belongs to the owner's initiating stop cause."""


class _ProcessIO:
    def __init__(
        self, writer: asyncio.StreamWriter, output: bytearray, input_limit: int,
    ) -> None:
        self._writer = writer
        self._output = output
        self.input_limit = input_limit
        self.spent = 0
        self.offset = 0
        self.changed = asyncio.Event()
        self.eof = False
        self.active = True
        self.stopping = False
        self.stdin_closed = False
        self.reading = False
        self.writing = False
        self._draining: asyncio.Future[None] | None = None
        self._interrupted_drain: asyncio.Future[None] | None = None

    @property
    def stdout_bytes_received(self) -> int:
        self.require_active()
        return len(self._output)

    @property
    def stdout_eof_received(self) -> bool:
        self.require_active()
        return self.eof

    def require_active(self) -> None:
        if self.stopping:
            raise _OwnedStop("process conversation is closed")
        if not self.active:
            raise ContractViolation("process conversation is closed")

    def invalidate(self, *, stopping: bool = False) -> None:
        if (
            stopping and not self.stopping and self._draining is not None
            and not self._draining.done()
        ):
            self._interrupted_drain = self._draining
        self.stopping |= stopping
        self.active = False
        self.stdin_closed = True
        self.changed.set()
        self._writer.close()

    async def write(self, data: bytes) -> None:
        self.require_active()
        if self.writing or self.stdin_closed:
            raise ContractViolation("process stdin is closed or has a pending writer")
        if not isinstance(data, bytes) or len(data) > self.input_limit - self.spent:
            raise ContractViolation("process write exceeds the cumulative input budget")
        self.spent += len(data)
        self.writing = True
        try:
            for offset in range(0, len(data), 8192):
                self.require_active()
                self._writer.write(data[offset:offset + 8192])
                self._draining = asyncio.ensure_future(self._writer.drain())
                try:
                    await asyncio.shield(self._draining)
                except asyncio.CancelledError:
                    # A settled failure predates this cancellation. Shielding
                    # keeps it intact even if its waiter has not resumed yet.
                    if self._draining.done() and not self._draining.cancelled():
                        self._draining.result()
                    self._draining.cancel()
                    await asyncio.gather(self._draining, return_exceptions=True)
                    raise
                self.require_active()
        except OSError as exc:
            if self._draining is not None and self._draining is self._interrupted_drain:
                raise _OwnedStop from exc
            raise
        except asyncio.CancelledError as exc:
            if self.stopping:
                raise _OwnedStop from exc
            raise
        finally:
            self._draining = None
            self.writing = False

    async def read(self, maximum: int = 8192) -> bytes:
        self.require_active()
        if type(maximum) is not int or not 1 <= maximum <= 8192 or self.reading:
            raise ContractViolation("process read requires one reader and a bound in 1..8192")
        self.reading = True
        try:
            while self.offset == len(self._output) and not self.eof:
                self.changed.clear()
                await self.changed.wait()
                self.require_active()
            end = min(len(self._output), self.offset + maximum)
            data = bytes(self._output[self.offset:end])
            self.offset = end
            return data
        except asyncio.CancelledError as exc:
            if self.stopping:
                raise _OwnedStop from exc
            raise
        finally:
            self.reading = False

    async def close_stdin(self) -> None:
        self.require_active()
        if self.writing:
            raise ContractViolation("process stdin has a pending writer")
        self.stdin_closed = True
        self._writer.close()


class LinuxLaunchProfile(Enum):
    """The closed enforcing profile of Python under a pinned launch policy."""

    GENERIC_WORKLOAD = "generic-workload"
    CLAUDE_BOOTSTRAP = "claude-bootstrap"

    @property
    def label(self) -> str:
        return {
            LinuxLaunchProfile.GENERIC_WORKLOAD:
                "constructicon-m8-launch//&constructicon-m8-workload (enforce)",
            LinuxLaunchProfile.CLAUDE_BOOTSTRAP: CLAUDE_BOOTSTRAP_LABEL,
        }[self]


@dataclass(frozen=True, kw_only=True)
class LinuxLauncher:
    """A trusted assembly binds exact artifacts before any acquired call."""

    runtime_root: Path
    expected_runtime: Digest
    bubblewrap: Path
    policy: Path
    expected_policy_sha256: str
    limits: ProcessLimits = DEFAULT_PROCESS_LIMITS
    vendor: NativeVendor | None = None
    claude: ClaudeNativeVendor | None = None
    claude_recipe: ClaudeNativeRecipe = ClaudeNativeRecipe.STREAM_JSON
    launch_profile: LinuxLaunchProfile | None = None

    def __post_init__(self) -> None:
        if type(self.claude_recipe) is not ClaudeNativeRecipe:
            raise ContractViolation("a Claude launcher requires a fixed recipe selection")
        if self.claude is None and self.claude_recipe is not ClaudeNativeRecipe.STREAM_JSON:
            raise ContractViolation("the login recipe requires a Claude vendor")
        if self.vendor is not None and self.claude is not None:
            raise ContractViolation("a launcher selects exactly one fixed native recipe")
        if self.launch_profile is not None and type(self.launch_profile) is not LinuxLaunchProfile:
            raise ContractViolation("a launcher requires a closed launch profile selection")
        if self.claude is not None and self.launch_profile is LinuxLaunchProfile.GENERIC_WORKLOAD:
            raise ContractViolation("a Claude native launcher requires its bootstrap profile")
        if self.vendor is not None and self.launch_profile is LinuxLaunchProfile.CLAUDE_BOOTSTRAP:
            raise ContractViolation("a Codex native launcher requires its generic workload profile")

    @property
    def effective_profile(self) -> LinuxLaunchProfile:
        # Keep legacy constructors and dataclasses.replace vendor changes intact;
        # an assembly can explicitly select the policy for a vendor-free worker.
        if self.launch_profile is not None:
            return self.launch_profile
        return (LinuxLaunchProfile.CLAUDE_BOOTSTRAP if self.claude is not None
                else LinuxLaunchProfile.GENERIC_WORKLOAD)

    @property
    def root(self) -> Path:
        return self.runtime_root

    def check_artifacts(self) -> None:
        if sys.platform != "linux" or os.getuid() == 0:
            raise ContractViolation("Linux containment requires a non-root Linux service user")
        for path in (self.bubblewrap, self.policy, self.root):
            require_fixed_artifact(path)
        if self.vendor is not None:
            self.vendor.check()
        if self.claude is not None:
            self.claude.check()
            if runtime_digest(self.claude.tree) != self.claude.expected_tree:
                raise ContractViolation("Claude vendor content differs from the admitted identity")
        if _sha(self.bubblewrap) != BWRAP_SHA256:
            raise ContractViolation("bubblewrap content differs from the supported build")
        if _sha(self.policy) != self.expected_policy_sha256:
            raise ContractViolation("launch policy content changed")
        if runtime_digest(self.root) != self.expected_runtime:
            raise ContractViolation("runtime content differs from the admitted identity")
        if self.claude is not None and any(
            os.path.lexists(self.root / name) for name in (
                "home/claude/.claude/remote/.api_key",
                "home/claude/.claude/remote/.oauth_token",
            )
        ):
            raise ContractViolation("Claude runtime contains an alternate authentication path")
        restriction = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")
        if restriction.read_text().strip() != "1":
            raise ContractViolation("the required AppArmor user-namespace restriction is absent")

    @property
    def revision(self) -> Digest:
        identity = {
            "runtime": self.expected_runtime,
            "bubblewrap": BWRAP_SHA256,
            "recipe": _sha(Path(__file__)),
            "io_contract": digest("process-io-contract", 1, inspect.getsource(ProcessIO)),
            "lifetime": digest("owned-lifetime", 1, inspect.getsource(finish_owned)),
            "codex_stage": _sha(Path(inspect.getfile(CredentialStage))),
            "credential_publication": _sha(Path(inspect.getfile(publish_credential))),
            "policy": self.expected_policy_sha256,
            "launch_profile": self.effective_profile.value,
            "limits": asdict(self.limits),
            "vendor": None if self.vendor is None else [
                str(self.vendor.tree), str(self.vendor.catalog),
            ],
        }
        if self.claude is not None:
            identity["claude"] = self.claude.revision
            identity["claude_recipe"] = {
                "selection": self.claude_recipe.value,
                "command": self.claude_recipe.command(self.claude),
                "policy": self.claude_recipe.policy,
            }
        return digest("linux-launch", 1, identity)

    def argv(
        self, command: tuple[str, ...], *, workspace: Path | None, posture: Posture,
        native_store: NativeStoreMount | ClaudeNativeStoreMount | None = None,
        layout: NativeLayout | ClaudeNativeLayout | None = None,
        pi_peer: PiPeerRoute | None = None,
    ) -> list[str]:
        if sys.platform != "linux":
            raise ContractViolation("contained command construction requires Linux")
        if not command or not command[0].startswith("/") or any("\0" in item for item in command):
            raise ContractViolation("contained command requires a fixed absolute executable")
        if native_store is not None and workspace is not None:
            raise ContractViolation("a native store and worker workspace cannot share a namespace")
        if isinstance(native_store, ClaudeNativeStoreMount):
            if (self.claude is None or not isinstance(layout, ClaudeNativeLayout)
                    or layout.recipe is not self.claude_recipe
                    or command != self.claude_recipe.command(self.claude)):
                raise ContractViolation("a Claude launch requires its exact sealed native recipe")
            if native_store.egress is None:
                raise ContractViolation("the Claude native recipe requires its fixed egress bridge")
        elif ((native_store is None) != (layout is None)
              or isinstance(layout, ClaudeNativeLayout)
              or (native_store is not None and self.claude is not None)
              or (isinstance(layout, NativeLayout)
                  and (layout.catalog_fd is None) != (self.vendor is None))):
            raise ContractViolation("a native store launches with exactly the launcher's layout")
        args = [
            str(self.bubblewrap), "--unshare-user", "--unshare-pid", "--unshare-ipc",
            "--unshare-uts", "--unshare-net", "--new-session", "--die-with-parent",
            "--cap-drop", "ALL", "--uid", str(os.getuid()), "--gid", str(os.getgid()),
            "--clearenv", "--ro-bind", str(self.root), "/", "--proc", "/proc",
            "--dev", "/dev", "--tmpfs", "/tmp", "--dir", "/tmp/home",
            "--setenv", "HOME", "/tmp/home", "--setenv", "PATH", "/usr/bin:/bin",
            "--setenv", "LANG", "C.UTF-8",
        ]
        if workspace is not None:
            args += [
                "--ro-bind" if posture is Posture.READ else "--bind",
                str(workspace), "/workspace",
            ]
        if isinstance(native_store, ClaudeNativeStoreMount):
            assert isinstance(layout, ClaudeNativeLayout) and self.claude is not None
            args += [
                "--perms", "0700", "--dir", CONFIG_ROOT,
                "--perms", "0700", "--dir", STORAGE_PARENT,
                "--perms", "0700", "--dir", SECURE_ROOT,
                "--perms", "0700", "--dir", ANTHROPIC_ROOT,
                # Keep linked file names: Bun realpath uses /proc/self/fd,
                # which appends " (deleted)" to --ro-bind-data's unlinked inode.
                "--tmpfs", ADMIN_ROOT,
                "--perms", "0600", "--file", str(layout.policy_fd), POLICY_MOUNT,
                "--perms", "0600", "--file", str(layout.mcp_fd), MCP_MOUNT,
                "--remount-ro", ADMIN_ROOT,
                "--bind-fd", str(native_store.credential_fd), CREDENTIAL_MOUNT,
                "--ro-bind", str(self.claude.tree), CLAUDE_VENDOR_MOUNT,
            ]
            for name, value in native_environment().items():
                args += ["--setenv", name, value]
        if isinstance(native_store, NativeStoreMount) and isinstance(layout, NativeLayout):
            if native_store.stage_fd is None:
                raise ContractViolation("the Codex credential stage has not been prepared")
            args += [
                "--bind-fd", str(native_store.stage_fd), NATIVE_HOME,
                "--ro-bind-data", str(native_store.configuration_fd), f"{NATIVE_HOME}/config.toml",
                "--ro-bind-data", str(layout.environments_fd), ENVIRONMENTS_MOUNT,
                "--setenv", "CODEX_HOME", NATIVE_HOME,
                "--setenv", "CODEX_CA_CERTIFICATE", TRUST_BUNDLE,
            ]
            if self.vendor is not None and layout.catalog_fd is not None:
                # Checked in ``check_artifacts`` on this launch's probe.
                args += [
                    "--ro-bind", str(self.vendor.tree), VENDOR_MOUNT,
                    "--ro-bind-data", str(layout.catalog_fd), CATALOG_MOUNT,
                ]
        if native_store is not None and native_store.egress is not None:
            native_store.egress.require_current()
            args += ["--ro-bind", str(native_store.egress.path), ZONE_SOCKET]
            # The proxy bridge travels only with the leaf (M8-N4-proxy-bridge.md).
            command = ("/usr/bin/python3", "-I", BRIDGE_SCRIPT, *command)
        if pi_peer is not None:
            if (workspace is None or posture is not Posture.READ or native_store is not None
                    or self.vendor is not None or self.claude is not None
                    or self.effective_profile is not LinuxLaunchProfile.GENERIC_WORKLOAD):
                raise ContractViolation("the Pi peer requires a generic READ workspace launch")
            leaf, (device, inode) = pi_peer.require_current()
            args += ["--ro-bind", str(leaf), "/tmp/pi-peer.sock"]
            command = ("/usr/bin/python3", "-I", BRIDGE_SCRIPT, "--pi-peer",
                       str(device), str(inode), *command)
        args += ["--chdir", "/workspace" if workspace is not None else "/tmp", "--", *command]
        return args

    async def run(
        self,
        command: tuple[str, ...],
        *,
        workspace: Path | None,
        posture: Posture,
        guard_fds: tuple[int, ...],
        stdin: bytes = b"",
        input_kind: Literal["task", "artifact"] = "task",
        timeout_s: float,
    ) -> ProcessResult:
        """The caller holds and validates the acquisition before entering here."""

        limit = self.limits.artifact_bytes if input_kind == "artifact" else self.limits.input_bytes
        return await self._launch(
            command, workspace=workspace, posture=posture, guard_fds=guard_fds,
            stdin=stdin, input_limit=limit, conversation=None, timeout_s=timeout_s,
        )

    async def exchange(
        self, command: tuple[str, ...], *, workspace: Path | None, posture: Posture,
        guard_fds: tuple[int, ...], conversation: Conversation, timeout_s: float,
        native_store: NativeStoreMount | ClaudeNativeStoreMount | None = None,
        pi_peer: PiPeerRoute | None = None,
    ) -> ProcessResult:
        """Exchange bytes within the same owned, networkless process lifetime."""

        return await self._launch(
            command, workspace=workspace, posture=posture, guard_fds=guard_fds,
            stdin=b"", input_limit=self.limits.input_bytes,
            conversation=conversation, timeout_s=timeout_s, native_store=native_store,
            pi_peer=pi_peer,
        )

    async def _launch(
        self, command: tuple[str, ...], *, workspace: Path | None, posture: Posture,
        guard_fds: tuple[int, ...], stdin: bytes, input_limit: int,
        conversation: Conversation | None, timeout_s: float,
        native_store: NativeStoreMount | ClaudeNativeStoreMount | None = None,
        pi_peer: PiPeerRoute | None = None,
    ) -> ProcessResult:

        if isinstance(native_store, NativeStoreMount):
            if native_store.in_use:
                raise ContractViolation("the Codex store mount is already in use")
            object.__setattr__(native_store, "in_use", True)
            object.__setattr__(native_store, "publication", None)
        try:
            return await self._launch_owned(
                command, workspace=workspace, posture=posture, guard_fds=guard_fds,
                stdin=stdin, input_limit=input_limit, conversation=conversation,
                timeout_s=timeout_s, native_store=native_store, pi_peer=pi_peer,
            )
        finally:
            if isinstance(native_store, NativeStoreMount):
                object.__setattr__(native_store, "in_use", False)

    async def _launch_owned(
        self, command: tuple[str, ...], *, workspace: Path | None, posture: Posture,
        guard_fds: tuple[int, ...], stdin: bytes, input_limit: int,
        conversation: Conversation | None, timeout_s: float,
        native_store: NativeStoreMount | ClaudeNativeStoreMount | None = None,
        pi_peer: PiPeerRoute | None = None,
    ) -> ProcessResult:

        started = time.monotonic()
        deadline = asyncio.get_running_loop().time() + timeout_s
        if len(stdin) > input_limit or not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ContractViolation("contained input/deadline exceeds the launch contract")
        try:
            async with asyncio.timeout_at(deadline):
                await self.probe(deadline=deadline)
        except TimeoutError:
            return ProcessResult(125, b"", b"", time.monotonic() - started, timed_out=True)
        # After the probe's custody check, so the catalog sealed is the one checked.
        layout: NativeLayout | ClaudeNativeLayout | None = None
        if isinstance(native_store, ClaudeNativeStoreMount):
            layout = ClaudeNativeLayout.seal(self.claude_recipe)
        elif native_store is not None:
            layout = NativeLayout.seal(self.vendor)
        stage: CredentialStage | None = None
        reaped = False
        try:
            if isinstance(native_store, NativeStoreMount):
                if native_store.store_fd is None:
                    raise ContractViolation("Codex publication requires the pinned store directory")
                if not isinstance(native_store.before_spawn(), BindingCheck):
                    raise ContractViolation("the native store did not complete its binding check")
                stage = CredentialStage(native_store.credential_fd)
                object.__setattr__(native_store, "stage_fd", stage.fd)
                object.__setattr__(native_store, "publication", None)
                guard_fds = (*guard_fds, stage.guard_fd)
            try:
                result = await self._run(
                    command, workspace=workspace, posture=posture, guard_fds=guard_fds,
                    stdin=stdin, deadline=deadline, input_limit=input_limit,
                    conversation=conversation,
                    native_store=native_store, layout=layout,
                    **({"pi_peer": pi_peer} if pi_peer is not None else {}),
                )
                reaped = True
            except (ProcessExchangeError, asyncio.CancelledError) as exc:
                reaped = True
                if stage is not None and isinstance(native_store, NativeStoreMount):
                    try:
                        _publish_stage(stage, native_store)
                    except CredentialPublicationError as publication_error:
                        if isinstance(exc, asyncio.CancelledError):
                            raise exc from publication_error
                        assert native_store.publication is not None
                        raise ProcessPublicationError(
                            exc.result, native_store.publication,
                        ) from publication_error
                raise
            if stage is not None and isinstance(native_store, NativeStoreMount):
                try:
                    _publish_stage(stage, native_store)
                except CredentialPublicationError as exc:
                    assert native_store.publication is not None
                    raise ProcessPublicationError(result, native_store.publication) from exc
        except ProcessExchangeError as exc:
            exc.result = replace(exc.result, elapsed_s=time.monotonic() - started)
            raise
        finally:
            try:
                if stage is not None:
                    stage.close(remove=reaped)
                    assert isinstance(native_store, NativeStoreMount)
                    object.__setattr__(native_store, "stage_fd", None)
            finally:
                if layout is not None:
                    layout.close()
        return replace(result, elapsed_s=time.monotonic() - started)

    async def probe(self, *, deadline: float | None = None) -> None:
        """Benign, mount-free prerequisite proof through the identical recipe.

        An anonymous lifetime fd is not a persistent pre-record allocation.
        No cached boolean can skip the next launch's physical recheck.
        """

        if deadline is None:
            deadline = asyncio.get_running_loop().time() + 10
        # Hashing trusted artifacts must not stall heartbeats. Join the read-only
        # worker before propagating expiry/cancellation; it can never launch work.
        await finish_owned(asyncio.create_task(asyncio.to_thread(self.check_artifacts)))
        if sys.platform != "linux":
            raise ContractViolation("physical launch probes require Linux")
        fd = os.memfd_create("constructicon-availability", os.MFD_CLOEXEC)
        try:
            result = await self._run(
                ("/usr/bin/python3", "-I", "-c", _PROBE), workspace=None,
                posture=Posture.READ, guard_fds=(fd,),
                deadline=deadline,
            )
        finally:
            os.close(fd)
        if result.timed_out:
            raise TimeoutError("the physical Linux launch probe expired")
        if result.returncode or result.bound_exceeded:
            raise ContractViolation("the physical Linux launch probe failed")
        try:
            facts = json.loads(result.stdout)
            correct = (
                facts["profile"] == self.effective_profile.label
                and facts["nested_denied"] and facts["sys_absent"]
                and "NoNewPrivs:\t1" in facts["status"]
                and "CapEff:\t0000000000000000" in facts["status"]
                and all(
                    facts["namespaces"][name] != os.readlink(f"/proc/self/ns/{name}")
                    for name in ("user", "mnt", "pid", "ipc", "uts", "net")
                )
            )
        except (KeyError, ValueError, TypeError) as exc:
            raise ContractViolation("the physical Linux launch probe is malformed") from exc
        if not correct:
            raise ContractViolation("the physical Linux launch probe contradicts containment")

    async def _run(
        self, command: tuple[str, ...], *, workspace: Path | None, posture: Posture,
        guard_fds: tuple[int, ...], stdin: bytes = b"", deadline: float,
        input_limit: int | None = None, conversation: Conversation | None = None,
        native_store: NativeStoreMount | ClaudeNativeStoreMount | None = None,
        layout: NativeLayout | ClaudeNativeLayout | None = None,
        pi_peer: PiPeerRoute | None = None,
    ) -> ProcessResult:
        if sys.platform != "linux":
            raise ContractViolation("contained process ownership requires Linux")
        if not guard_fds or len(set(guard_fds)) != len(guard_fds):
            raise ContractViolation("contained work requires its distinct acquisition guards")
        if asyncio.get_running_loop().time() >= deadline:
            return ProcessResult(125, b"", b"", 0, timed_out=True)
        args = self.argv(
            command, workspace=workspace, posture=posture, native_store=native_store,
            layout=layout,
            **({"pi_peer": pi_peer} if pi_peer is not None else {}),
        )
        # Only bubblewrap consumes these; the supervisor passes them through.
        mount_fds = (() if native_store is None or layout is None
                     else native_store.mount_fds + layout.mount_fds)
        if native_store is not None:
            if native_store.lock_fd not in guard_fds:
                raise ContractViolation("the native store requires its retained supervisor guard")
            if (isinstance(native_store, ClaudeNativeStoreMount)
                    and len(set(mount_fds)) != len(mount_fds)):
                raise ContractViolation("Claude native mount descriptors must be distinct")
            if set(mount_fds) & set(guard_fds):
                raise ContractViolation("a native mount descriptor cannot also be a guard")
            checked = native_store.before_spawn()
            if not isinstance(checked, BindingCheck):
                raise ContractViolation("the native store did not complete its binding check")
        if asyncio.get_running_loop().time() >= deadline:
            return ProcessResult(125, b"", b"", 0, timed_out=True)
        mount_argument = (
            (f"--mount-fds={','.join(str(fd) for fd in mount_fds)}",) if mount_fds else ()
        )
        # asyncio may use another clock origin; the child needs Linux's shared
        # monotonic clock, with only the already-remaining budget transferred.
        child_deadline = time.monotonic() + (deadline - asyncio.get_running_loop().time())
        owner_read, owner_write = os.pipe()
        report_read, report_write = os.pipe()
        os.set_blocking(report_read, False)
        process: asyncio.subprocess.Process | None = None
        started = time.monotonic()
        stdout = bytearray()
        stderr_head = bytearray()
        stderr_tail = bytearray()
        raw_report = b""
        native_ready_consumed = False
        bound: str | None = None
        timed_out = False
        tasks: list[asyncio.Task[None]] = []
        completion: asyncio.Task[None] | None = None
        protocol: asyncio.Task[None] | None = None
        channel: _ProcessIO | None = None
        stopped = asyncio.get_running_loop().create_future()
        stop_reason: str | None = None
        errors: list[BaseException] = []
        cleanup_errors: list[BaseException] = []
        cancellation: asyncio.CancelledError | None = None
        protocol_observed = False

        def close_fd(fd: int) -> None:
            try:
                os.close(fd)
            except OSError as exc:
                cleanup_errors.append(exc)

        def remember(error: BaseException) -> None:
            if not any(error is old for old in errors):
                errors.append(error)

        def observe_protocol() -> None:
            nonlocal protocol_observed
            if protocol is None or not protocol.done() or protocol_observed:
                return
            protocol_observed = True
            try:
                protocol.result()
            except BaseException as exc:
                if stop_reason is not None and isinstance(
                    exc, (_OwnedStop, asyncio.CancelledError),
                ):
                    return
                remember(exc)

        def stop(reason: str = "complete") -> None:
            nonlocal owner_write, stop_reason
            initiating = stop_reason is None
            if initiating:
                observe_protocol()
                stop_reason = reason
            try:
                if channel is not None:
                    channel.invalidate(stopping=True)
            finally:
                if owner_write >= 0:
                    fd, owner_write = owner_write, -1
                    close_fd(fd)
                if initiating and protocol is not None and not protocol.done():
                    protocol.cancel()
                if not stopped.done():
                    stopped.set_result(None)

        async def capture(stream: asyncio.StreamReader, *, output: bool) -> None:
            nonlocal bound
            line_bytes = 0
            while True:
                # Owner shutdown yields EOF here, not permission to discard
                # independent failures: the read transport is never cancelled.
                chunk = await stream.read(8192)
                if not chunk:
                    break
                if output:
                    room = max(0, self.limits.stdout_bytes - len(stdout))
                    stdout.extend(chunk[:room])
                    if len(chunk) > room:
                        bound = bound or "stdout"
                    pieces = chunk.split(b"\n")
                    for index, piece in enumerate(pieces):
                        line_bytes += len(piece)
                        if line_bytes > self.limits.record_bytes:
                            bound = bound or "record"
                        if index < len(pieces) - 1:
                            line_bytes = 0
                    if bound:
                        stop("bound")
                    if channel is not None:
                        channel.changed.set()
                else:
                    half = self.limits.stderr_bytes // 2
                    room = max(0, half - len(stderr_head))
                    stderr_head.extend(chunk[:room])
                    stderr_tail.extend(chunk[room:])
                    del stderr_tail[:max(0, len(stderr_tail) - (self.limits.stderr_bytes - half))]
            if output and channel is not None:
                channel.eof = True
                channel.changed.set()

        async def drain(stream: asyncio.StreamReader, *, output: bool) -> None:
            try:
                await capture(stream, output=output)
            except BaseException as exc:
                remember(exc)
                stop("failure")

        async def converse() -> None:
            assert channel is not None
            try:
                if conversation is not None:
                    await conversation(channel)
                else:
                    # Historical batch delivery may end at peer EOF.
                    with suppress(BrokenPipeError, ConnectionResetError):
                        await channel.write(stdin)
            finally:
                channel.invalidate()

        async def finish() -> None:
            if process is not None:
                await process.wait()
            if tasks:
                results = await asyncio.gather(*tasks, return_exceptions=True)
                failed = [result for result in results if isinstance(result, BaseException)]
                if failed:
                    raise BaseExceptionGroup("contained pipe drain failed", failed)

        try:
            # Shield spawn so cancellation cannot discard a successfully created
            # supervisor handle. Its private pipe also covers owner death here.
            spawn = asyncio.create_task(asyncio.create_subprocess_exec(
                str(self.root / "lib64/ld-linux-x86-64.so.2"),
                "--library-path",
                f"{self.root}/lib/x86_64-linux-gnu:{self.root}/usr/lib/x86_64-linux-gnu",
                str(self.root / "usr/bin/python3.12"), "-I", str(self.root / SUPERVISOR_PATH),
                str(owner_read), ",".join(str(fd) for fd in guard_fds),
                str(child_deadline), f"--report-fd={report_write}", *mount_argument,
                *((f"--native-label={CLAUDE_NATIVE_LABEL}",)
                  if isinstance(native_store, ClaudeNativeStoreMount) else ()),
                *args,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, close_fds=True,
                pass_fds=(owner_read, report_write, *guard_fds, *mount_fds),
                env={"LANG": "C.UTF-8"},
            ))
            try:
                async with asyncio.timeout_at(deadline):
                    process = await asyncio.shield(spawn)
            except TimeoutError:
                timed_out = True
                stop("deadline")
            except asyncio.CancelledError as exc:
                cancellation = cancellation or exc
                stop("cancel")
            while True:
                try:
                    process = await asyncio.shield(spawn)
                    break
                except asyncio.CancelledError as exc:
                    cancellation = cancellation or exc
                    stop()
            assert process.stdin is not None and process.stdout is not None
            assert process.stderr is not None
            channel = _ProcessIO(
                process.stdin, stdout,
                self.limits.input_bytes if input_limit is None else input_limit,
            )
            tasks = [
                asyncio.create_task(drain(process.stdout, output=True)),
                asyncio.create_task(drain(process.stderr, output=False)),
            ]
            if cancellation is not None:
                raise cancellation
            if owner_write >= 0:
                # Refused/expired setup retains its observable exit status.
                with suppress(BrokenPipeError):
                    os.write(owner_write, b"\x01")
            if isinstance(native_store, ClaudeNativeStoreMount) and stop_reason is None:
                # Drain from spawn, but expose neither stdin nor conversation
                # until trusted PID 1 observed the actual final native label.
                try:
                    async with asyncio.timeout_at(deadline):
                        while True:
                            try:
                                ready = os.read(report_read, 1)
                            except BlockingIOError:
                                ready = None
                            if ready is not None:
                                if ready != b"\x01":
                                    # A refusal can publish its exit record
                                    # before readiness. Preserve the consumed
                                    # prefix for the complete cleanup parser.
                                    raw_report = ready
                                    raise ContractViolation("native transition was not affirmed")
                                native_ready_consumed = True
                                break
                            if process.returncode is not None or stop_reason is not None:
                                raise ContractViolation("native transition ended before readiness")
                            await asyncio.sleep(0.01)
                except TimeoutError:
                    timed_out = True
                    stop("deadline")
                if not timed_out and (
                    process.returncode is not None or stop_reason is not None
                    or asyncio.get_running_loop().time() >= deadline
                ):
                    raise ContractViolation("the native transition lost its launch ownership")
            if stop_reason is None:
                protocol = asyncio.create_task(converse())
            completion = asyncio.create_task(finish())
            try:
                async with asyncio.timeout_at(deadline):
                    if protocol is not None:
                        await asyncio.wait((protocol, stopped), return_when=asyncio.FIRST_COMPLETED)
                        observe_protocol()
                        if errors:
                            stop("failure")
                    await asyncio.shield(completion)
            except TimeoutError:
                timed_out = True
                stop("deadline")
        except asyncio.CancelledError as exc:
            cancellation = cancellation or exc
        except BaseException as exc:
            remember(exc)
        finally:
            close_fd(owner_read)
            try:
                stop("cancel" if cancellation is not None else "failure" if errors else "complete")
            except BaseException as exc:
                cleanup_errors.append(exc)
            cleanup = completion or asyncio.create_task(finish())
            try:
                try:
                    await finish_owned(cleanup)
                except asyncio.CancelledError as exc:
                    cancellation = cancellation or exc
                except BaseException as exc:
                    cleanup_errors.append(exc)
                if protocol is not None:
                    async def join_protocol() -> None:
                        await asyncio.gather(protocol, return_exceptions=True)

                    try:
                        await finish_owned(asyncio.create_task(join_protocol()))
                    except asyncio.CancelledError as exc:
                        cancellation = cancellation or exc
                    except BaseException as exc:
                        cleanup_errors.append(exc)
                    observe_protocol()
                with suppress(BlockingIOError):
                    report_bound = (
                        6 if isinstance(native_store, ClaudeNativeStoreMount)
                        and not native_ready_consumed else 5
                    )
                    raw_report += os.read(report_read, report_bound - len(raw_report))
            except BaseException as exc:
                cleanup_errors.append(exc)
            finally:
                close_fd(report_read)
                close_fd(report_write)
        payload_returncode = None
        try:
            if (isinstance(native_store, ClaudeNativeStoreMount)
                    and not native_ready_consumed and raw_report.startswith(b"\x01")):
                # A valid readiness frame may arrive during joined shutdown.
                # It records transport progress only; admission has ended.
                raw_report = raw_report[1:]
            if len(raw_report) == 4:
                payload_returncode = struct.unpack("!i", raw_report)[0]
                if not 0 <= payload_returncode <= 255:
                    raise ContractViolation("invalid private payload exit report")
            elif raw_report:
                raise ContractViolation("malformed private payload exit report")
        except BaseException as exc:
            cleanup_errors.append(exc)
        if cleanup_errors:
            failures = [*errors, *cleanup_errors]
            if cancellation is not None:
                failures.insert(0, cancellation)
            if len(failures) == 1:
                raise failures[0]
            raise BaseExceptionGroup("contained process cleanup failed", failures)
        if cancellation is not None:
            if errors:
                raise cancellation from BaseExceptionGroup("conversation failed", errors)
            raise cancellation
        if process is None:
            assert errors
            raise errors[0]
        assert process is not None and process.returncode is not None
        result = ProcessResult(
            process.returncode, bytes(stdout), bytes(stderr_head + stderr_tail),
            time.monotonic() - started, timed_out or asyncio.get_running_loop().time() >= deadline,
            bound, payload_returncode,
        )
        if errors:
            failure = (
                errors[0] if len(errors) == 1 else BaseExceptionGroup("conversation failed", errors)
            )
            if conversation is not None:
                raise ProcessExchangeError(result) from failure
            raise failure
        return result
