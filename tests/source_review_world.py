"""A synthetic guest for one Claude window, behind the operator's own commands.

``command`` runs the source entry and the cleanup script as the operator does: a
fresh process, ``capture``, its folder and argv. ``operator_process`` replaces only
SSH and SCP there. ``advance`` walks the phases before the review in the test
process, with synthetic guest answers. ``recovery`` also runs there.

Behind them the installed service, placement and store modules run in the test
process. Replaced there: Linux ownership, descriptors and locks, the guest paths,
the size of the installed tree and the generated phase scripts. The model turn is
replaced too: ``_turn`` writes what a settled turn leaves, and no executor, provider
or relay runs. So the walk proves the commands and their order around that turn.
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import traceback
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from multiprocessing.connection import Client, Listener
from pathlib import Path, PurePosixPath
from threading import Thread
from types import SimpleNamespace

import pytest
from scripts import m8_procedure_package as packager
from scripts.ci import m8_host_artifacts as artifacts
from scripts.ops import claude_read_commands as commands
from scripts.ops import claude_read_session as session
from scripts.ops import m9_owner_approval as custody
from scripts.ops import source_review_entry as entry
from scripts.ops.claude_read_window import ReadWindow
from scripts.ops.source_review_remote import RemoteWindow
from scripts.ops.source_review_window import selection

from constructicon.api import source_review_assembly as assembly
from constructicon.api import source_review_guest as guest
from constructicon.api import source_review_observation as observation
from constructicon.api import source_review_operator as operator
from constructicon.api import source_review_placement as placement
from constructicon.api import source_review_preparation as preparation
from constructicon.api import source_review_service as service
from constructicon.api import source_review_store
from constructicon.api.source_review_record import issue
from constructicon.core.errors import ContractViolation
from constructicon.core.identity import canonical_json, digest
from constructicon.core.native_operator import NativeOperatorStoreIdentityV1
from constructicon.substrate.executors import (
    claude_host,
    claude_lane,
    claude_provider,
    operator_store,
    qualification,
)
from constructicon.substrate.executors.linux import runtime_digest
from tests.operator_process import own_folders, stand_in_argv
from tests.operator_store_world import StoreWorld
from tests.test_claude_read_session import binding_record, synthetic_d2_predecessors, write
from tests.test_claude_read_window import release
from tests.test_source_review_delivery import retain_settled_run

ROOT = Path(__file__).resolve().parents[1]
TARGET, ALIAS = "fixture@192.0.2.1", "fixture"
GUEST_ROOT = "/srv/csr1"
STORES, KEY = PurePosixPath("/var/lib/constructicon-m8-claude-stores"), "claude-subscription"
SERVICE = "constructicon.api.source_review_service"
PLACEMENT = "constructicon.api.source_review_placement"
WITHDRAWN = b"withdrawn-checked\n"


class SourceReviewWorld:
    def __init__(self, base, case, reviewed, *, highest):
        """Create the folder and the store. ``install`` replaces what the guest lacks here."""
        self.base = base
        self.published, self.subject = reviewed
        self.config, record, evidence = case
        self.qualification = canonical_json(record).encode()
        evidence.write_bytes(self.qualification)
        self.q = digest(claude_lane.EVIDENCE_DOMAIN, 1, record)
        self.config.vendor_tree.mkdir()
        (self.config.vendor_tree / "claude").write_bytes(b"offline fixture")
        self.bindings = binding_record()
        self.bindings["pins"]["configuration_sha256"] = self.config.configuration_sha256
        self.boot = self.bindings["values"]["EXPECTED_BOOT"]
        self.files = {
            PurePosixPath("/var/lib/constructicon-m8-claude/launch-config.json"):
                base / "launch-config.json",
            PurePosixPath(self.bindings["values"]["AUTH"]) / "sealed.json": base / "sealed.json",
            PurePosixPath(self.bindings["values"]["QUAL"]): evidence,
        }
        self.root = self.local(GUEST_ROOT)
        (self.root / "p").mkdir(mode=0o700, parents=True)
        self.controller = base / "controller"
        self.controller.mkdir()
        (self.controller / "module.py").write_bytes(b"installed = True\n")
        self.store = StoreWorld(base / "store", key=KEY, generation=highest)
        self.store.exclusive = True
        self.outer = base / "launch" / "captures"
        self.outer.mkdir(parents=True, mode=0o700)
        self.installation = self._installed()
        self._nothing_seen()

    def _nothing_seen(self):
        self.actions, self.folders, self.refusals, self.errors = [], [], [], []
        self.backstop, self.ledgers = {}, []

    def keep(self):
        """Save the whole folder and the store, once no more setup is needed."""
        folder = self.base.with_name(self.base.name + "-kept")
        shutil.copytree(self.base, folder)
        self.kept, self.restored = (folder, dict(self.store.metadata), tuple(self.store.names)), 0

    def restore(self):
        """Start again from what ``keep`` saved, at the same path: the receipts name it."""
        folder, metadata, names = self.kept
        self.restored += 1
        self.base.rename(self.base.with_name(f"{self.base.name}-used-{self.restored}"))
        shutil.copytree(folder, self.base)
        self.store.metadata, self.store.names = dict(metadata), list(names)
        self._nothing_seen()

    def local(self, path):
        """Where the fixture keeps one guest path."""
        path = PurePosixPath(path)
        return self.files.get(path) or self.base.joinpath(*path.parts[1:])

    @property
    def selected(self):
        """What the store itself records: its state, that generation, the highest descriptor."""
        record = json.loads(self.store.metadata["active.json"])
        highest = max(int(name.removesuffix(".json")) for name in self.store.names)
        if "generation_floor" in record:
            return "withdrawn", record["generation_floor"], highest
        return "active", record["generation"], highest

    # The installed modules, with only what Windows or an unprivileged test lacks replaced.

    def install(self, patch):
        self.store.install(patch)
        put = patch.setattr
        lock = self.base / "lock"
        lock.touch()

        def opened(*_args):
            return os.open(lock, os.O_RDWR)

        def receive(fd, size, **_options):
            if fd != 0 or len(self.data) != size:
                raise ContractViolation("source transfer length mismatch")
            return self.data

        def permit_bytes(path):
            return (path if isinstance(path, Path) else self.local(path)).read_bytes()

        def publish(_directory, name, raw, _group):
            with (self.root / name).open("xb") as stream:
                stream.write(raw)

        boot = self.base / "boot_id"
        boot.write_bytes(self.boot.encode() + b"\n")
        put(observation, "_BOOT_ID", boot)
        put(observation, "_CONTROLLER", self.controller)
        put(observation, "_open_trusted_directory", opened)
        put(observation, "runtime_digest", lambda _path: self._installed())
        for module in (service, operator):
            put(module, "require_source_review_observation", observation._observe)
        for module in (assembly, claude_host):
            put(module, "sys", SimpleNamespace(platform="linux"))
        put(claude_host, "os", SimpleNamespace(getuid=lambda: 1001))
        put(claude_host, "_sealed_file", lambda path, _uid: (
            NativeOperatorStoreIdentityV1.model_validate_json(path.read_bytes())))
        put(claude_provider, "MAX_SOCKET_PATH_BYTES", 4096)
        put(guest, "run_qualified", self._turn)
        put(operator_store, "_open_trusted_directory", opened)
        for name in ("_service", "_operator_root", "_operator_bundle"):
            put(operator_store, name, lambda *_args: None)
        for module in (operator, qualification):
            put(module, "_read_authorization_bytes", permit_bytes)
        for module in (service, preparation):
            put(module, "_receive", receive)
        put(service, "Path", self.local)
        put(service, "_private_parent", lambda _parent: None)
        put(service, "os", SimpleNamespace(
            path=os.path, geteuid=lambda: 1001, open=opened, close=os.close,
            O_DIRECTORY=0, O_NOFOLLOW=0))
        pin, settle = operator.store_pin, service.settle_source_review
        for module in (operator, source_review_store):
            put(module, "store_pin", lambda binding: pin(
                operator_store.BindingStore(STORES, binding.key, binding.sealed)))
        put(service, "settle_source_review", lambda custody, approval, permit, reply, **options: (
            settle(custody, approval, self._localized(permit), reply, **options)))
        put(placement, "Path", PurePosixPath)
        put(placement, "_service_group", lambda: 1001)
        put(placement, "_publish", publish)
        put(placement, "os", SimpleNamespace(
            geteuid=lambda: 0, close=os.close, fsync=os.fsync,
            stat=lambda name, **_options: (self.root / name).lstat(),
            unlink=lambda name, **_options: (self.root / name).unlink()))
        if os.name == "nt":
            put(custody, "_check_windows_acl", own_folders(custody._check_windows_acl, self.base))
            patch.setitem(sys.modules, "fcntl", SimpleNamespace(
                LOCK_EX=2, LOCK_NB=4, flock=lambda *_args: None))

    @contextlib.contextmanager
    def _root_owned(self):
        def facts(path):
            return SimpleNamespace(st_uid=0, st_mode=os.lstat(path).st_mode & ~0o6222)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(Path, "lstat", facts)
            yield patch

    def _installed(self):
        with self._root_owned():
            return str(runtime_digest(self.controller))

    def _inventory(self, program):
        """Run the received program text itself. Only ownership and modes are replaced."""
        out = io.StringIO()
        with self._root_owned() as patch, contextlib.redirect_stdout(out):
            patch.setattr(sys, "argv", ["-c", str(self.controller)])
            exec(program, {"__name__": "__main__"})
        return 0, out.getvalue().encode(), b""

    def _localized(self, permit):
        return permit.model_copy(update={
            name: str(self.local(getattr(permit, name))) for name in ("journal", "attempt_record")
        })

    async def _turn(self, route, permit, *, approval_id, expires_at, source_authorization):
        """No model. The placed permit must still be the one the installed law derives."""
        try:
            assert source_authorization.is_file()
            assert self._localized(permit) == guest.rehearsal_permit(route, approval_id, expires_at)
            return retain_settled_run(
                route.custody.directory, self._localized(permit), route.request,
            )
        finally:
            guest.withdraw_source(route.custody)

    def _main(self, module, action, argv):
        out, err = io.BytesIO(), io.StringIO()
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sys, "argv", [module.__name__, *argv])
            patch.setattr(module, "sys", SimpleNamespace(
                platform="linux", exit=sys.exit, stderr=err, stdout=SimpleNamespace(buffer=out),
                stdin=SimpleNamespace(fileno=lambda: 0)))
            try:
                code = module.main() or 0
            except SystemExit as stop:
                self.refusals.append((action, stop.code, repr(stop.__context__)))
                return 1, b"", f"{stop.code}\n".encode()
        return code, out.getvalue(), err.getvalue().encode()

    def _answer(self, argv, data):
        """Check the argv the stand-in process received, then act as the guest would."""
        if tuple(argv) in self.backstop:
            return self.backstop[tuple(argv)]()
        assert argv[:-1] == [session.SSH, "-T", *session.ssh_options(ALIAS), TARGET]
        guard, _, command = argv[-1].partition(" && ")
        assert guard == f'test "$(/usr/bin/cat /proc/sys/kernel/random/boot_id)" = {self.boot}'
        words = shlex.split(command)
        if words[0] == "/usr/bin/python3":
            assert words[1:5] == ["-I", "-S", "-B", "-c"] and len(words) == 7
            assert words[6] == "/" + artifacts.CONTROLLER
            self.actions.append("inventory")
            return self._inventory(words[5])
        assert words[:2] == ["/usr/bin/sudo", "-n"]
        user, words = (words[3], words[4:]) if words[2] == "-u" else ("root", words[2:])
        prefix = ["--", *artifacts.controller_command()]
        assert words[:len(prefix)] == prefix
        module, *arguments = words[len(prefix):]
        action = arguments[arguments.index("--action") + 1]
        assert user == ("root" if action in ("withdraw", "place", "remove", "absent")
                        else artifacts.SERVICE)
        if action == "command":
            action = json.loads(arguments[arguments.index("--metadata") + 1])["phase"]
        self.actions.append(action)
        self.data = data
        return self._main({SERVICE: service, PLACEMENT: placement}[module], action, arguments)

    def _serve(self):
        while True:
            with self.listener.accept() as link:
                request = json.loads(link.recv_bytes())
                if request is None:
                    return
                self.folders.append(Path(request["cwd"]))
                try:
                    code, out, err = self._answer(
                        request["argv"], base64.b64decode(request["data"]))
                except BaseException:
                    self.errors.append(traceback.format_exc())
                    code, out, err = 255, b"", b"guest double failed\n"
                link.send_bytes(json.dumps([
                    code, base64.b64encode(out).decode(), base64.b64encode(err).decode(),
                ]).encode())

    def __enter__(self):
        self.listener = Listener(family="AF_PIPE" if os.name == "nt" else "AF_UNIX")
        self.thread = Thread(target=self._serve, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *_exc):
        with Client(self.listener.address) as link:
            link.send_bytes(b"null")
        self.thread.join()
        self.listener.close()
        assert not self.errors, self.errors
        for ledger in self.ledgers:
            entries = [json.loads(line) for line in ledger.read_text("utf-8").splitlines()]
            # Both real programs were tried first and denied. Nothing else was.
            denied = [value for kind, value in entries if kind == "denied"]
            assert len(denied) == 2 and "ssh" in denied[0] and "scp" in denied[1]
            [names] = [value for kind, value in entries if kind == "imported"]
            assert len(names) == 2 and all(
                Path(name).resolve().is_relative_to(ROOT) for name in names)

    # The operator's side.

    def _maintain(self):
        with operator_store.maintain_offline(STORES, KEY, wait_s=0) as held:
            return held.generation_floor

    def _maintenance(self, argv, **options):
        """Synthetic answers for the phases before the review. The store facts are its own."""
        name = Path(options["stdout"].name).stem
        phase, _, part = name.partition("-readback-")
        if not part:
            if not name.endswith("-native"):
                raw = b""
            else:
                phase = name.removesuffix("-native")
                raw = commands.PHASES[phase].stdout
                if phase in ("pre-reload-inventory", "inventory", "withdraw-before"):
                    self.floor = self._maintain()
                elif phase == "publish":
                    self.store.mode = self.store.conformance = self.q
                    self.store.write_descriptor(self.floor + 1)
                    sealed = self.store.sealed_for(self.floor + 1)
                    write(self.base / "sealed.json", sealed.model_dump(mode="json"))
                elif phase == "activate":
                    self.store.activate(self.floor + 1)
        elif part == "inventory":
            raw = session.json_bytes({"highest_generation": self.floor, "withdrawn": True})
        else:
            reload = {"schema_version": 8, "completed": True, "facts": {"phase": "reload"}}
            raw = {
                ("d2-verify", "record"): self.d2,
                ("controller-verify", "verification"): b"{}\n",
                ("launch-verify", "verification"): session.json_bytes({
                    "installed": True, "runtime_digest": str(self.config.runtime_digest),
                    "launch_config_sha256": self.config.configuration_sha256}),
                ("reload", "evidence"): session.json_bytes(reload),
                ("reload-check", "digest"):
                    (str(digest(claude_lane.EVIDENCE_DOMAIN, 1, reload)) + "\n").encode(),
                ("qualify", "evidence"): self.qualification,
                ("qualify-check", "digest"): (str(self.q) + "\n").encode(),
                ("withdraw-before", "stdout"): WITHDRAWN,
                ("publish", "sealed"): (self.base / "sealed.json").read_bytes()
                    if phase == "publish" else b"",
            }.get((phase, part), b"")
        options["stdout"].write(raw)
        return subprocess.CompletedProcess(argv, 0)

    def window(self):
        """Create the real window. No phase has run."""
        scratch = self.base / "d2"
        scratch.mkdir()
        synthetic_d2_predecessors(scratch, self.bindings, scratch)
        self.d2 = (scratch / "d2-lr2.out").read_bytes()
        evidence = self.base / "evidence"
        evidence.mkdir(mode=0o700)
        write(self.base / "bindings.json", self.bindings)
        return ReadWindow.create(self.base / "bindings.json", evidence, self.base / "w",
                                 commands.operator_revision(), TARGET, ALIAS)

    @contextlib.contextmanager
    def unchanged_sources(self):
        """Keep pure results in this process: every phase rechecks all earlier ones.

        The sources and runbooks cannot change here. The operator processes keep none.
        """
        revision, disjoint, checked = commands.operator_revision(), commands.outputs_disjoint, set()

        def disjoint_once(values):
            key = frozenset(values.items())
            if key not in checked:
                disjoint(values)
                checked.add(key)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(commands, "operator_revision", lambda: revision)
            patch.setattr(commands, "outputs_disjoint", disjoint_once)
            patch.setattr(commands, "_fence", lru_cache(commands._fence))
            patch.setattr(commands, "_sources", lru_cache(commands._sources))
            patch.setattr(packager, "section", lru_cache(packager.section))
            yield

    def advance(self, active, last):
        """Release the phases one by one, receipt by receipt, through ``last``."""
        with self.unchanged_sources():
            while True:
                grant = self.base / "grant.json"
                approved = release(active.prepare_next(), grant)
                if active.advance(grant, approved, external=self._maintenance)["phase"] == last:
                    return

    def command(self, name, script, *arguments, lost_after=None):
        """Run one operator script by absolute path in a fresh process, through ``capture``."""
        config = self.outer.parent / (name + ".json")
        ledger = self.outer.parent / (name + ".ledger")
        write(config, {"address": self.listener.address, "base": str(self.base),
                       "ledger": str(ledger), "lost_after": lost_after,
                       "replaced": [session.SSH, session.SCP]})
        self.ledgers.append(ledger)
        return session.capture(name, self.outer, [
            sys.executable, "-I", "-B", str(ROOT / "tests/operator_process.py"), str(config),
            str(ROOT / "scripts/ops" / script), *map(str, arguments),
        ], 300, 8192)

    def limits(self, name):
        """The seconds that this operator process allowed each SSH or SCP command, in order."""
        lines = (self.outer.parent / (name + ".ledger")).read_text("utf-8").splitlines()
        return [value for kind, value in map(json.loads, lines) if kind == "limit"]

    def inputs(self):
        """Issue the record. Return the entry arguments that exist before any window."""
        self.custody, self.captures = self.base / "owner", self.base / "review" / "captures"
        self.custody.mkdir(mode=0o700)
        self.captures.mkdir(mode=0o700, parents=True)
        selected = selection(
            self.subject, claude_host.read_grants(self.config), host_key_alias=ALIAS,
            controller=self.bindings["controller_commit"], runtime=str(self.config.runtime_digest))
        record = self.custody / "record"
        record.write_bytes(issue(selected, not_after=datetime.now(UTC) + timedelta(hours=1)))
        record.chmod(0o600)
        self.record_sha256 = commands.sha(record.read_bytes())
        return ["--repository", self.published / "source", "--record-path", record,
                "--record-sha256", self.record_sha256, "--captures", self.captures]

    def review(self, active):
        """The documented arguments of one live entry."""
        inputs = self.inputs()
        pins = {"boot": self.boot, "generation": receipts(active)[1]}
        return [*inputs, "--work", active.work, "--root", GUEST_ROOT,
                "--installation", self.installation, "--dispatch-sha256",
                entry.dispatch_pin(pins, self.bindings["controller_commit"], self.record_sha256,
                                   GUEST_ROOT, self.installation)]

    def recovery(self, active, name, generation):
        """A new supervisor after operator loss. No public command builds one yet."""
        limits = self.recovery_limits = []

        def run(argv, **options):
            limits.append(options["timeout"])
            return subprocess.run(stand_in_argv(self.listener.address, argv), **options)

        captures = self.base / name / "captures"
        captures.mkdir(mode=0o700, parents=True)
        sealed = NativeOperatorStoreIdentityV1.model_validate_json(
            (active.evidence / "published-sealed.json").read_bytes())
        paths = list(self.files)
        host = claude_host.ClaudeHostSession(
            paths[0], self.config.configuration_sha256, STORES, KEY, paths[1], paths[2],
            PurePosixPath(self.bindings["values"]["ACQ"]))
        return RemoteWindow(
            target=TARGET, alias=ALIAS, root=GUEST_ROOT, host=host, identity=sealed,
            generation=generation, boot=self.boot, installation=self.installation,
            captures=captures, run=run)

    def withdraw_after_activation(self, active):
        """Run ``prepare --cleanup`` and ``advance --cleanup`` as the operator does."""
        status, out, err = self.command(
            "cleanup-prepare", "claude_read_window.py", "prepare", "--work", active.work,
            "--cleanup")
        assert commands.completed_zero(status) and not err
        request = json.loads(out)
        grant = self.base / "cleanup-grant.json"
        approved = release(request, grant)
        self._expect_backstop(Path(request["package"]), request["manifest"])
        return self.command(
            "cleanup-advance", "claude_read_window.py", "advance", "--work", active.work,
            "--cleanup", "--grant", grant, "--grant-sha256", approved)

    def _expect_backstop(self, package, manifest):
        """The six exact commands. The delivered script is checked and read, but never run.

        A stand-in for its child acts on the generation that the script names.
        """
        phase = "withdraw-after"
        _, bindings = commands.package_checked(package, manifest, commands.operator_revision())
        preflight, mkdir, copy, native = session.transport_commands(
            package, manifest, bindings, TARGET, ALIAS, phase)
        delivered = self.base / "home"
        output = {}

        def copied():
            for source in copy[-5:-1]:
                path = Path(re.sub("^/([a-z])/", r"\1:/", source) if os.name == "nt" else source)
                (delivered / path.name).write_bytes(path.read_bytes())
            return 0, b"", b""

        def executed():
            listed = (delivered / "MANIFEST.sha256").read_bytes()
            assert commands.sha(listed) == manifest
            for line in listed.decode().splitlines():
                expected, name = line.split("  ")
                assert commands.sha((delivered / name).read_bytes()) == expected
            script = (delivered / "phase.sh").read_bytes()
            generation = int(re.search(rb"^readonly GENERATION=(\d+)$", script, re.MULTILINE)[1])
            # The generated child withdraws first and compares its floor afterwards.
            matched = self._maintain() == generation
            output["stdout"] = WITHDRAWN if matched else b""
            return (0 if matched else 1), commands.PHASES[phase].stdout if matched else b"", b""

        self.backstop = {
            tuple(preflight): lambda: (0, b"", b""),
            tuple(mkdir): lambda: (delivered.mkdir(), (0, b"", b""))[1],
            tuple(copy): copied, tuple(native): executed,
            **{tuple(session.readback_argv(bindings, phase, part, manifest, TARGET, ALIAS)):
               lambda part=part: (0, output.get(part, b""), b"")
               for part in commands.PHASES[phase].outputs},
        }


def receipts(active):
    """Floor and generation as the checked inventory receipt fixed them, never a constant."""
    values = commands.Bindings.from_file(
        active.work / "inventory" / "next-bindings.json").values
    inventory = json.loads((active.evidence / "inventory.json").read_bytes())
    assert int(values["FLOOR"]) == inventory["highest_generation"]
    return int(values["FLOOR"]), int(values["GENERATION"])
