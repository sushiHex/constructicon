"""One preparation on an exclusively reserved, unqualified guest fixture.

The supervisor supplies a verified installation digest and binding from fresh
provisioning. This transport neither selects a subject nor grants disclosure.
No retry, activation, qualification or provider. Retain custody on any failure.
"""

from __future__ import annotations

import re
import shlex
from pathlib import PurePosixPath

from scripts.ci import m8_host_artifacts as artifacts
from scripts.ops import claude_read_session as session
from scripts.ops.claude_read_commands import completed_zero, require, sha
from scripts.ops.m9_owner_approval import private_directory

from constructicon.api.change_review_source import SourceReviewInput
from constructicon.core.identity import canonical_json
from constructicon.core.native_operator import NativeOperatorStoreIdentityV1
from constructicon.substrate.git.review_document import expected_review_objects

# Run before importing anything from the installation, including the root helper.
# The locked controller plan contains only directories and regular files.
_INVENTORY = """
import hashlib, json, stat, sys
from pathlib import Path
root = Path(sys.argv[1])
for parent in root.parents:
    s = parent.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid or s.st_mode & 0o022:
        sys.exit(1)
entries = []
for path in [root, *sorted(root.rglob('*'))]:
    s = path.lstat()
    if s.st_uid or s.st_mode & 0o6222:
        sys.exit(1)
    if stat.S_ISDIR(s.st_mode):
        content = 'directory'
    elif stat.S_ISREG(s.st_mode):
        with path.open('rb') as f:
            content = 'sha256:' + hashlib.file_digest(f, 'sha256').hexdigest()
    else:
        sys.exit(1)
    entries.append((path.relative_to(root).as_posix(), stat.S_IMODE(s.st_mode), content))
body = json.dumps(entries, separators=(',', ':'), ensure_ascii=False)
print('sha256:' + hashlib.sha256(chr(0).join(('constructicon', 'linux-runtime-root',
      '1', body)).encode()).hexdigest())
"""


def transfer_and_withdraw(
    document, request, *, boot, installation, identity, root, target, alias, captures,
    run,
):
    """Use the fixed store and private parent under a trusted provisioning root."""
    session._target(target, alias)
    private_directory(captures)
    require(type(request) is SourceReviewInput and type(identity) is NativeOperatorStoreIdentityV1)
    request = SourceReviewInput.model_validate_json(request.model_dump_json())
    identity = NativeOperatorStoreIdentityV1.model_validate_json(identity.model_dump_json())
    require(
        callable(run) and type(document) is bytes and len(document) == request.document_bytes
        and sha(document) == request.document_sha256
        and expected_review_objects(document)[1] == request.review_commit
        and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", boot)
        and re.fullmatch(r"sha256:[0-9a-f]{64}", installation)
        and re.fullmatch(r"/var/lib/constructicon-source-review-[a-z0-9_-]{1,64}", root)
    )
    service = artifacts.SERVICE
    root = PurePosixPath(root)
    ssh = [session.SSH, "-T", *session.ssh_options(alias), target]
    guard = 'test "$(/usr/bin/cat /proc/sys/kernel/random/boot_id)" = ' + boot + " && "
    controller = artifacts.controller_command()
    store = ["--store-root", str(root / "stores"), "--key", "source-review-fixture"]
    child = [
        *controller, "constructicon.api.source_review_preparation",
        "--parent", str(root / "private"), "--boot", boot, "--installation", installation,
        "--request", request.model_dump_json(), "--identity", identity.model_dump_json(),
    ]

    def call(name, command, data=None):
        status, out, err = session.capture(
            name, captures, [*ssh, guard + shlex.join(command)], 120, run=run, input_bytes=data,
        )
        require(completed_zero(status) and not err)
        return out

    def inspect_store(state):
        out = call(state, [
            "/usr/bin/sudo", "-n", "-u", service, "--", *child, "--inspect", state, *store,
        ])
        expected = f"{state} {identity.operator_binding_digest}\n".encode("ascii")
        if state == "withdrawn" and re.fullmatch(rb"[0-9a-f]{32}\n", out[:33]):
            require(out[33:] == expected)
            return out[:32].decode("ascii")
        require(out == expected)
        return None

    observed = call("controller", [
        "/usr/bin/python3", "-I", "-S", "-B", "-c", _INVENTORY, "/" + artifacts.CONTROLLER,
    ])
    require(observed == (installation + "\n").encode("ascii"))
    inspect_store("fresh")
    try:
        receipt = call("prepare", [
            "/usr/bin/sudo", "-n", "--", *controller,
            "constructicon.substrate.executors.operator_store",
            "maintain", *store, "--service", service, "--", *child, "--stream",
        ], document)
    finally:
        # Read only. A second maintenance would manufacture the evidence.
        window = inspect_store("withdrawn")
    require(window is not None)
    expected = canonical_json({
        "window": window, "request": request, "boot": boot,
        "installation": installation, "binding": identity.operator_binding_digest,
    })
    require(receipt == (expected + "\n").encode("ascii"))
    return window
