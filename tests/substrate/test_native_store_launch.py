"""The native mount is one narrow, positively checked launcher input."""

import asyncio
import os
from types import SimpleNamespace

import pytest

from constructicon.core.errors import ContractViolation
from constructicon.core.grants import Posture
from constructicon.core.identity import digest
from constructicon.substrate.executors import linux


@pytest.fixture(autouse=True)
def platform_facts(monkeypatch):
    """Only the Linux platform facts; argv and spawn gating remain real."""
    def empty_nonblocking_pipe(fd, maximum):
        raise BlockingIOError

    monkeypatch.setattr(linux, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(linux, "os", SimpleNamespace(**{
        **vars(os), "getuid": lambda: 1000, "getgid": lambda: 1000,
        "set_blocking": lambda fd, blocking: None, "read": empty_nonblocking_pipe,
    }))
    # A memfd needs Linux; the layout's own content is pinned in test_native_layout.
    monkeypatch.setattr(linux.NativeLayout, "seal", classmethod(
        lambda cls, vendor: cls(os.open(os.devnull, os.O_RDONLY), None)))


CONFIGURATION_FD, CREDENTIAL_FD, ENVIRONMENTS_FD, STAGE_FD, STORE_FD = range(741, 746)
LAYOUT = linux.NativeLayout(environments_fd=ENVIRONMENTS_FD, catalog_fd=None)


def mount(check, lock_fd=731, *, configuration_fd=CONFIGURATION_FD, credential_fd=CREDENTIAL_FD,
          stage_fd=STAGE_FD):
    factory = getattr(linux, "NativeStoreMount", None)
    assert factory is not None, "the launcher has no native-store boundary"
    return factory(
        lock_fd=lock_fd, configuration_fd=configuration_fd, credential_fd=credential_fd,
        before_spawn=check, stage_fd=stage_fd, store_fd=STORE_FD,
    )


def positive():
    from constructicon.substrate.executors.operator_store import BindingCheck

    return BindingCheck(binding_digest=digest("test-binding", 1, "public"))


def launcher(tmp_path):
    return linux.LinuxLauncher(
        runtime_root=tmp_path / "runtime", expected_runtime=digest("runtime", 1, "test"),
        bubblewrap=tmp_path / "bwrap", policy=tmp_path / "policy",
        expected_policy_sha256="0" * 64,
    )


def test_the_native_layout_binds_its_descriptors_into_a_disposable_codex_home(
    tmp_path, monkeypatch,
):
    """Only the disposable stage and sealed inputs cross into the native home."""

    monkeypatch.setattr(linux, "sys", SimpleNamespace(platform="linux"))
    argv = launcher(tmp_path).argv(
        ("/usr/bin/python3",), workspace=None, posture=Posture.READ, native_store=mount(positive),
        layout=LAYOUT,
    )
    assert "/tmp/home/.codex" in argv, "the native layout is missing"
    assert "--bind-fd" in argv, "the staged home descriptor bind is missing"
    start = argv.index("--bind-fd")
    assert argv[start:start + 15] == [
        "--bind-fd", str(STAGE_FD), "/tmp/home/.codex",
        "--ro-bind-data", str(CONFIGURATION_FD), "/tmp/home/.codex/config.toml",
        "--ro-bind-data", str(ENVIRONMENTS_FD), "/tmp/home/.codex/environments.toml",
        "--setenv", "CODEX_HOME", "/tmp/home/.codex",
        # The zone's one trust store, admitted with the runtime image (#77, S3).
        "--setenv", "CODEX_CA_CERTIFICATE", "/etc/ssl/certs/ca-certificates.crt",
    ]
    # No path-based store mount remains, and the home itself stays disposable.
    assert "--bind" not in argv and "/vendor-store" not in argv
    assert {str(CREDENTIAL_FD), str(STORE_FD)}.isdisjoint(argv)
    assert argv.count("--bind-fd") == 1 and argv.count("--ro-bind-data") == 2
    assert argv[argv.index("HOME") + 1] == "/tmp/home"
    assert argv.index("--tmpfs") < start, "the codex home must sit inside the fresh tmpfs"
    assert "--unshare-net" in argv


def test_a_worker_launch_gets_no_codex_home(tmp_path, monkeypatch):
    monkeypatch.setattr(linux, "sys", SimpleNamespace(platform="linux"))
    argv = launcher(tmp_path).argv(
        ("/usr/bin/python3",), workspace=tmp_path / "workspace", posture=Posture.WRITE,
    )
    assert "/tmp/home/.codex" not in argv and "CODEX_HOME" not in argv
    assert "CODEX_CA_CERTIFICATE" not in argv
    assert "--bind-fd" not in argv and "--ro-bind-data" not in argv


def test_native_store_and_worker_workspace_are_mutually_exclusive(tmp_path, monkeypatch):
    monkeypatch.setattr(linux, "sys", SimpleNamespace(platform="linux"))
    caught = None
    try:
        launcher(tmp_path).argv(
            ("/usr/bin/python3",), workspace=tmp_path / "workspace", posture=Posture.READ,
            native_store=mount(positive), layout=LAYOUT,
        )
    except ContractViolation as exc:
        caught = exc
    assert caught is not None, "one namespace received both store and workspace"


@pytest.mark.parametrize("fds", [
    {"configuration_fd": 731}, {"credential_fd": 731},
    {"configuration_fd": CREDENTIAL_FD}, {"credential_fd": -1}, {"configuration_fd": True},
])
def test_the_native_layout_requires_three_distinct_descriptors(fds):
    with pytest.raises(ContractViolation, match="three distinct descriptors"):
        mount(positive, **fds)


def test_distinct_descriptors_are_the_accepting_twin():
    assert mount(positive).mount_fds == (CONFIGURATION_FD, STAGE_FD)


@pytest.mark.parametrize("result", ["positive", "missing", "refused", "missing-after-stage"])
async def test_only_a_positive_post_probe_check_reaches_spawn(tmp_path, monkeypatch, result):
    events = []
    instance = launcher(tmp_path)
    monkeypatch.setattr(linux, "sys", SimpleNamespace(platform="linux"))

    async def probe(self, **kwargs):
        events.append("probe")
        await asyncio.sleep(0)
        events.append("probe-complete")

    def verify():
        events.append("binding-check")
        assert events[:2] == ["probe", "probe-complete"]
        if result == "refused":
            raise ContractViolation("binding changed")
        return (positive() if result == "positive" or (
            result == "missing-after-stage" and events.count("binding-check") == 1
        ) else None)

    async def spawn(*args, **kwargs):
        events.append("spawn")
        raise OSError("test stops at spawn; no process is created")

    async def conversation(io):
        pytest.fail("the spawn observation never creates a channel")

    monkeypatch.setattr(linux.LinuxLauncher, "probe", probe)
    monkeypatch.setattr(linux, "CredentialStage", lambda fd: SimpleNamespace(
        fd=STAGE_FD, guard_fd=7441, close=lambda **kwargs: None,
    ))
    monkeypatch.setattr(linux.asyncio, "create_subprocess_exec", spawn)
    with (tmp_path / "guard").open("wb") as guard:
        caught = None
        try:
            await instance.exchange(
                ("/usr/bin/python3",), workspace=None, posture=Posture.READ,
                guard_fds=(guard.fileno(),), conversation=conversation, timeout_s=5,
                native_store=mount(verify, guard.fileno()),
            )
        except (ContractViolation, OSError):
            caught = True
        assert caught
        assert os.fstat(guard.fileno())
    expected = ["probe", "probe-complete", "binding-check"]
    if result == "positive":
        expected += ["binding-check", "spawn"]
    elif result == "missing-after-stage":
        expected += ["binding-check"]
    assert events == expected


async def test_a_native_mount_without_its_retained_lock_never_reaches_the_check(
    tmp_path, monkeypatch,
):
    monkeypatch.setattr(linux, "sys", SimpleNamespace(platform="linux"))
    called = []

    def verify():
        called.append("checked without physical custody")
        return positive()

    async def spawn(*args, **kwargs):
        raise OSError("test stops at spawn; no process is created")

    monkeypatch.setattr(linux.asyncio, "create_subprocess_exec", spawn)

    with (tmp_path / "guard").open("wb") as guard:
        caught = None
        try:
            await launcher(tmp_path)._run(
                ("/usr/bin/python3",), workspace=None, posture=Posture.READ,
                guard_fds=(guard.fileno(),), deadline=asyncio.get_running_loop().time() + 5,
                native_store=mount(verify, guard.fileno() + 999), layout=LAYOUT,
            )
        except (ContractViolation, OSError) as exc:
            caught = exc
        assert caught is not None
    assert called == []


async def test_a_mount_descriptor_that_is_also_a_guard_never_reaches_the_check(
    tmp_path, monkeypatch,
):
    """A guard reaches only the supervisor; a mount descriptor reaches bwrap."""

    monkeypatch.setattr(linux, "sys", SimpleNamespace(platform="linux"))
    called = []

    def verify():
        called.append("checked")
        return positive()

    async def spawn(*args, **kwargs):
        raise OSError("test stops at spawn; no process is created")

    monkeypatch.setattr(linux.asyncio, "create_subprocess_exec", spawn)
    caught = None
    with (tmp_path / "guard").open("wb") as guard:
        store = mount(verify, guard.fileno(), stage_fd=guard.fileno() + 1)
        try:
            await launcher(tmp_path)._run(
                ("/usr/bin/python3",), workspace=None, posture=Posture.READ,
                guard_fds=(guard.fileno(), guard.fileno() + 1),
                deadline=asyncio.get_running_loop().time() + 5, native_store=store, layout=LAYOUT,
            )
        except (ContractViolation, OSError) as exc:
            caught = exc
    assert isinstance(caught, ContractViolation) and "cannot also be a guard" in str(caught)
    assert called == []


@pytest.mark.parametrize("native", [True, False], ids=["native", "worker"])
async def test_the_supervisor_alone_is_told_which_descriptors_bwrap_receives(
    tmp_path, monkeypatch, native,
):
    monkeypatch.setattr(linux, "sys", SimpleNamespace(platform="linux"))
    spawned = []

    async def spawn(*args, **kwargs):
        spawned.append((args, kwargs))
        raise OSError("test stops at spawn; no process is created")

    monkeypatch.setattr(linux.asyncio, "create_subprocess_exec", spawn)
    with (tmp_path / "guard").open("wb") as guard, pytest.raises((ContractViolation, OSError)):
        await launcher(tmp_path)._run(
            ("/usr/bin/python3",), workspace=None, posture=Posture.READ,
            guard_fds=(guard.fileno(),), deadline=asyncio.get_running_loop().time() + 5,
            native_store=mount(positive, guard.fileno()) if native else None,
            layout=LAYOUT if native else None,
        )
    ((args, kwargs),) = spawned
    marker = f"--mount-fds={CONFIGURATION_FD},{STAGE_FD},{ENVIRONMENTS_FD}"
    if native:
        # The flag follows the report descriptor and precedes bwrap's own argv.
        report = next(index for index, item in enumerate(args) if item.startswith("--report-fd="))
        assert args[report + 1] == marker
        assert args[report + 2].endswith("bwrap")
        assert {CONFIGURATION_FD, STAGE_FD, ENVIRONMENTS_FD} <= set(kwargs["pass_fds"])
        assert {CREDENTIAL_FD, STORE_FD}.isdisjoint(kwargs["pass_fds"])
    else:
        assert not any(str(item).startswith("--mount-fds=") for item in args)
        assert CONFIGURATION_FD not in kwargs["pass_fds"]


def test_sealed_native_data_refuses_off_linux(monkeypatch):
    monkeypatch.setattr(linux, "sys", SimpleNamespace(platform="win32"))
    with pytest.raises(ContractViolation, match="requires Linux"):
        linux.sealed_data_fd(b"model = 'x'\n")


@pytest.mark.parametrize("completion", ["normal", "protocol", "cancelled", "teardown-error"])
async def test_stage_publication_follows_process_teardown(tmp_path, monkeypatch, completion):
    events = []
    store = mount(positive)
    result = linux.ProcessResult(0, b"", b"", 0)

    async def probe(self, **kwargs):
        pass

    async def run(self, *args, **kwargs):
        events.append("run")
        if completion == "teardown-error":
            raise OSError("reap failed")
        if completion == "protocol":
            raise linux.ProcessExchangeError(result)
        if completion == "cancelled":
            raise asyncio.CancelledError
        return result

    monkeypatch.setattr(linux.LinuxLauncher, "probe", probe)
    monkeypatch.setattr(linux.LinuxLauncher, "_run", run)
    monkeypatch.setattr(linux, "CredentialStage", lambda fd: SimpleNamespace(
        fd=STAGE_FD, guard_fd=7441, close=lambda *, remove: events.append(("remove", remove)),
    ))
    monkeypatch.setattr(linux, "_publish_stage", lambda stage, mount: events.append("publish"))
    launch = launcher(tmp_path)._launch(
        ("fixture",), workspace=None, posture=Posture.READ, guard_fds=(store.lock_fd,),
        stdin=b"", input_limit=1, conversation=None, timeout_s=5, native_store=store,
    )
    if completion == "normal":
        assert (await launch).returncode == 0
    else:
        error = {"teardown-error": OSError, "protocol": linux.ProcessExchangeError,
                 "cancelled": asyncio.CancelledError}[completion]
        with pytest.raises(error):
            await launch
    assert events == (["run", ("remove", False)] if completion == "teardown-error"
                      else ["run", "publish", ("remove", True)])
    assert store.stage_fd is None and not store.in_use
