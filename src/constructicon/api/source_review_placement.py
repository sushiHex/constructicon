"""Root custody for a single digest-bound source-review permit."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import stat
import sys
from pathlib import Path

from constructicon.core.errors import ContractViolation
from constructicon.core.qualification import QualificationAuthorization
from constructicon.substrate.executors import operator_store, qualification

ROOT_PATTERN = r"/srv/csr[a-z0-9]{1,4}"
_SERVICE = "m8-service"


def _service_group() -> int:
    if sys.platform != "linux":
        raise ContractViolation("source-review-placement-platform")
    import pwd

    account = pwd.getpwnam(_SERVICE)
    if account.pw_uid == 0 or account.pw_gid == 0:
        raise ContractViolation("source-review-placement-service")
    return account.pw_gid


def _permit(raw: bytes, window: Path, expected: str) -> None:
    if (
        not 0 < len(raw) <= qualification.MAX_AUTHORIZATION_BYTES
        or hashlib.sha256(raw).hexdigest() != expected
    ):
        raise ContractViolation("source-review-placement-digest")
    permit = QualificationAuthorization.model_validate_json(raw)
    if (
        permit.model_dump_json().encode() != raw
        or permit.stage != "qualification-read"
        or permit.journal != str(window / "review.sqlite")
        or permit.attempt_record != str(window / "attempt.json")
    ):
        raise ContractViolation("source-review-placement-permit")


def _publish(directory: int, name: str, raw: bytes, group: int) -> None:
    if sys.platform != "linux":
        raise ContractViolation("source-review-placement-platform")
    # An interruption before linking leaves no entry. An interruption after
    # linking leaves the exact permit, which the remove operation can reconcile.
    fd = os.open(".", os.O_TMPFILE | os.O_WRONLY | os.O_CLOEXEC, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb", closefd=False) as output:
            output.write(raw)
            output.flush()
        os.fchown(fd, 0, group)
        os.fchmod(fd, 0o640)
        os.fsync(fd)
        os.link(f"/proc/self/fd/{fd}", name, dst_dir_fd=directory, follow_symlinks=True)
    finally:
        os.close(fd)
    os.fsync(directory)


def _exists(directory: int, path: Path) -> bool:
    try:
        info = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode):
        raise ContractViolation("source-review-placement-entry")
    return True


def _withdraw(
    directory: int, path: Path, tombstone: Path, expected: str, *, remove: bool,
) -> None:
    present = _exists(directory, path)
    withdrawn = _exists(directory, tombstone)
    record = expected.encode("ascii")
    if withdrawn and qualification._read_authorization_bytes(tombstone) != record:
        raise ContractViolation("source-review-placement-withdrawal")
    if not remove:
        if present or not withdrawn:
            raise ContractViolation("source-review-placement-absence")
        os.fsync(directory)
        return
    if present:
        raw = qualification._read_authorization_bytes(path)
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ContractViolation("source-review-placement-digest")
    if not withdrawn:
        _publish(directory, tombstone.name, record, 0)
    elif present:
        os.fsync(directory)
    if present:
        os.unlink(path.name, dir_fd=directory)
    os.fsync(directory)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--root", required=True)
    parser.add_argument("--window", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--service", choices=(_SERVICE,), required=True)
    parser.add_argument("--action", choices=("place", "remove", "absent"), required=True)
    parser.add_argument("--size", type=int)
    args = parser.parse_args(argv)
    if (
        sys.platform != "linux" or os.geteuid() != 0
        or (args.size is None) == (args.action == "place")
        or (args.size is not None and not 0 < args.size <= qualification.MAX_AUTHORIZATION_BYTES)
        or not re.fullmatch(ROOT_PATTERN, args.root)
        or not re.fullmatch(r"[0-9a-f]{32}", args.window)
        or not re.fullmatch(r"[0-9a-f]{64}", args.sha256)
    ):
        print("source-review-placement-arguments", file=sys.stderr)
        return 1

    import fcntl

    root = Path(args.root)
    path = root / ("source-permit-" + args.window)
    tombstone = root / ("source-withdrawn-" + args.window)
    try:
        if args.action == "place":
            from constructicon.api.source_review_preparation import _receive

            raw = _receive(sys.stdin.fileno(), args.size)
            _permit(raw, root / "p" / args.window, args.sha256)
        directory = operator_store._open_trusted_directory(root)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.action == "place":
                if _exists(directory, tombstone):
                    raise ContractViolation("source-review-placement-withdrawn")
                _publish(directory, path.name, raw, _service_group())
                if qualification._read_authorization_bytes(path) != raw:
                    raise ContractViolation("source-review-placement-readback")
            else:
                _withdraw(directory, path, tombstone, args.sha256, remove=args.action == "remove")
        finally:
            os.close(directory)
    except (ContractViolation, OSError, KeyError, ValueError, RecursionError):
        print("source-review-placement-" + args.action, file=sys.stderr)
        return 1
    sys.stdout.buffer.write(b"ok\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
