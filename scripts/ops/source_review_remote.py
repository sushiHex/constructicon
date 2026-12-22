"""One reserved SSH target. No provisioning, login, start, retry or park."""

import re
import secrets
import shlex
from contextlib import contextmanager
from pathlib import PurePosixPath
from types import SimpleNamespace

from examples.source_review_consumer import SourceReviewDelivery
from scripts.ci import m8_host_artifacts as artifacts
from scripts.ops import claude_read_session as session
from scripts.ops.claude_read_commands import completed_zero, parsed, require, sha
from scripts.ops.m9_owner_approval import private_directory
from scripts.ops.m9_read_window import _retain
from scripts.ops.source_review_transfer import _INVENTORY
from scripts.ops.source_review_window import supervise

from constructicon.api.change_review_source import SourceReviewReply
from constructicon.api.source_review_operator import COMMAND_LIMIT, store_pin
from constructicon.api.source_review_placement import ROOT_PATTERN
from constructicon.api.source_review_service import REPLY_LIMIT
from constructicon.api.source_review_store import SourceStoreWithdrawal
from constructicon.core.identity import digest
from constructicon.core.metering import MeteringAttempt


class RemoteWindow:
    """Trusted inputs come from the reviewed installation and reserved store."""

    def __init__(self, *, target, alias, root, host, identity, generation, boot,
                 installation, captures, run=None):
        session._target(target, alias)
        private_directory(captures)
        require(
            re.fullmatch(ROOT_PATTERN, root)
            and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", boot)
            and re.fullmatch(r"sha256:[0-9a-f]{64}", installation)
            and type(generation) is int and generation > 0
        )
        self.ssh = [session.SSH, "-T", *session.ssh_options(alias), target]
        self.alias, self.boot, self.installation = alias, boot, installation
        self.captures, self.run = captures, run
        self.parent = PurePosixPath(root) / "p"
        self.host, self.generation = host, generation
        self.binding = SimpleNamespace(root=host.store_root, key=host.store_key, sealed=identity)
        self.uncertain = self.pending = self.dispatch_unresolved = False

    def _call(self, name, argv, data=None, *, limit=COMMAND_LIMIT, timeout=120):
        guard = 'test "$(/usr/bin/cat /proc/sys/kernel/random/boot_id)" = ' + self.boot
        status, out, err = session.capture(
            name, self.captures, [*self.ssh, guard + " && " + shlex.join(argv)],
            timeout, limit, run=self.run, input_bytes=data,
        )
        if (name == "run" and status == {"completed": True, "returncode": 1, "timed_out": False}
                and not out and re.fullmatch(rb"source-review-before-dispatch-[a-z-]+\n", err)):
            self.dispatch_unresolved = False
            raise ValueError(err.decode("ascii").strip())
        require(completed_zero(status) and not err)
        return out

    def _inventory(self, name):
        result = self._call(name, [
            "/usr/bin/python3", "-I", "-S", "-B", "-c", _INVENTORY,
            "/" + artifacts.CONTROLLER,
        ])
        require(result == (self.installation + "\n").encode())

    def observe(self, boot, installation, alias):
        require((boot, installation, alias) == (self.boot, self.installation, self.alias))
        self._inventory("controller")

    def _service(self, name, action, *extra, data=None, **bounds):
        sudo = ["/usr/bin/sudo", "-n"]
        if action != "withdraw":
            sudo += ["-u", artifacts.SERVICE]
        else:
            self._inventory(name + "-controller")
        return self._call(name, [
            *sudo, "--", *artifacts.controller_command(), "constructicon.api.source_review_service",
            "--action", action, "--root", str(self.parent.parent), "--boot", self.boot,
            "--installation", self.installation, "--store-root", str(self.binding.root),
            "--key", self.binding.key, "--generation", str(self.generation),
            "--identity", self.binding.sealed.model_dump_json(), *extra,
        ], data, **bounds)

    def transfer(self, document, request, alias):
        require(alias == self.alias and sha(document) == request.document_sha256
                and len(document) == request.document_bytes)
        return document

    async def command(self, raw, *, staged=None):
        fields = parsed(raw)
        phase = fields["phase"]
        if phase == "prepare":
            self.window = secrets.token_hex(16)
            _retain(self.captures / "window", self.window.encode())
            self.uncertain = True
            return self._service(
                phase, phase, "--window", self.window,
                "--metadata", session.json_bytes(fields["request"]).decode(),
                data=staged,
            )
        require(phase in ("qualify", "run", "recover") and staged is None)
        if phase == "run":
            self.dispatch_unresolved = True
            fields.pop("slot")  # The slot stays on the operator. Read the placed permit directly.
        host = self.host
        response = self._service(
            phase, "command", "--metadata", session.json_bytes(fields).decode(),
            "--configuration", str(host.configuration),
            "--configuration-sha256", host.configuration_sha256,
            "--sealed", str(host.sealed), "--qualification", str(host.qualification),
            timeout=600 if phase == "run" else 240,
        )

        if phase == "run":
            result = parsed(response)
            require(set(result) == {"bytes", "sha256"} and type(result["bytes"]) is int
                    and 0 < result["bytes"] <= REPLY_LIMIT
                    and re.fullmatch("[a-f0-9]{64}", result["sha256"]))
            self.dispatch_unresolved = False
        return response

    def register(self, window):
        require(window == self.window)
        return self.parent / window

    def verify(self, observed):
        require(observed == store_pin(self.binding))
        require(self._service("verify", "verify", "--metadata", observed) == b"ok")

    def _permit(self, action, window, expected, data=None):
        self._inventory(action + "-controller")
        out = self._call(action, [
            "/usr/bin/sudo", "-n", "--", *artifacts.controller_command(),
            "constructicon.api.source_review_placement", "--action", action,
            "--root", str(self.parent.parent), "--window", window, "--sha256", expected,
            "--service", artifacts.SERVICE,
            *(["--size", str(len(data))] if data is not None else []),
        ], data)
        require(out == b"ok\n")

    def remove(self, window, expected):
        self._permit("remove", window, expected)
        self._permit("absent", window, expected)

    @contextmanager
    def place(self, window, data):
        expected = sha(data)
        _retain(self.captures / "permit-sha256", expected.encode())
        self.pending = True
        try:
            self._permit("place", window, expected, data)
            yield
        finally:
            self.remove(window, expected)
            self.pending = False

    def close(self, window):
        require(self._service("close", "close", "--window", window) == b"ok")
        self.uncertain = self.pending or self.dispatch_unresolved

    def cleanup(self, window=None, expected=None):
        """Fresh capture directory after operator loss. Never issue or dispatch."""
        require(not any(self.captures.iterdir()))
        self.uncertain = True
        # Closing a placed window proves withdrawal, never prior dispatch status.
        self.dispatch_unresolved = self.dispatch_unresolved or expected is not None
        try:
            if window is None:
                require(expected is None)
            else:
                require(re.fullmatch("[a-f0-9]{32}", window))
                if expected is not None:
                    require(re.fullmatch("[a-f0-9]{64}", expected))
                    self.remove(window, expected)
                self.close(window)
        finally:
            receipt = self.withdraw()
        return receipt

    def withdraw(self):
        receipt = parsed(self._service("withdraw", "withdraw", timeout=210))
        expected = str(digest("native-operator-maintenance", 1, {
            "key": self.binding.key, "generation_floor": self.generation,
        }))
        require(session.json_bytes(receipt) == session.json_bytes({
            "generation_floor": self.generation, "binding_digest": expected,
        }))
        return SourceStoreWithdrawal(**receipt)

    def payload(self, window, result, permit):
        data = permit.model_dump_json().encode()
        value = parsed(self._service(
            "collect", "collect", "--window", window, "--size", str(len(data)),
            "--metadata", result["sha256"], data=data, limit=REPLY_LIMIT + 65536,
        ))
        require(set(value) == {"window_id", "approval", "reply", "usage"}
                and value["window_id"] == window and value["approval"] == permit.authorization_id)
        self.usage = MeteringAttempt.model_validate_json(session.json_bytes(value["usage"]))
        reply = SourceReviewReply.model_validate_json(session.json_bytes(value["reply"]))
        require(self.usage.intent.run_id == permit.run_id
                and self.usage.intent.revision == permit.revision
                and self.usage.intent.source == reply.metering_source
                and self.usage.outcome is not None and self.usage.outcome.result == "success")
        return reply.model_dump_json().encode()

    def deliver(self, subject, record, permit, reply, collect):
        collect(SourceReviewDelivery(subject, record.sha256, self.window, self.usage, reply.reply))

    async def execute(self, subject, parent, *, record_path, record_sha256, selected,
                      controller, collect):
        require(self.alias == selected["host_key_alias"] and not any(self.captures.iterdir()))
        return await supervise(
            subject, parent, record_path=record_path, record_sha256=record_sha256,
            selected=selected, controller=controller, installation=self.installation,
            boot=self.boot, boundary=self, collect=collect,
        )
