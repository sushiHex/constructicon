"""Installed, prepare-only custody check. No provider, permit or run."""

from __future__ import annotations

import argparse
import hashlib
import os
import select
import stat
import sys
import time
from pathlib import Path

from constructicon.api.change_review_source import SourceReviewInput
from constructicon.api.source_review_guest import (
    consume_staged,
    prepare_staged,
    read_staged,
    withdraw_source,
)
from constructicon.api.source_review_observation import require_source_review_observation
from constructicon.core.errors import ContractViolation
from constructicon.core.identity import canonical_json
from constructicon.core.native_operator import NativeOperatorStoreIdentityV1
from constructicon.substrate.executors import operator_store as stores
from constructicon.substrate.git.review_custody import SourceReviewCustody
from constructicon.substrate.git.review_document import (
    prepare_document,
    read_review_document,
    verify_review_objects,
)
from constructicon.substrate.git.review_process import git


def recover_and_withdraw(
    parent: Path, window_id: str, staged: Path | None, request: SourceReviewInput,
) -> None:
    """Close a registered preparation even when there is no run journal."""
    custody = SourceReviewCustody.recover(parent, window_id)
    _check_preparation(custody)
    withdraw_source(custody)
    document = _verify_withdrawn(custody, request)
    # Registration is durable before prepare_staged consumes the leaf.
    if staged is not None and any(staged.iterdir()):
        if read_staged(staged, request) != document:
            raise ContractViolation("source staging changed during recovery")
        consume_staged(staged)


def _check_preparation(custody: SourceReviewCustody) -> None:
    if (list(custody.parent.iterdir()) != [custody.directory]
            or any(custody.workspace_root.iterdir()) or any(custody.executor_root.iterdir())
            or {p.name for p in custody.directory.iterdir()} - {
                "git", "w", "e", "registration", "withdrawn",
            }):
        raise ContractViolation("unexpected source preparation state")


def _verify_withdrawn(custody: SourceReviewCustody, request: SourceReviewInput) -> bytes:
    marker = (custody.directory / "withdrawn").lstat()
    if not stat.S_ISREG(marker.st_mode) or marker.st_size or marker.st_nlink != 1:
        raise ContractViolation("invalid preparation withdrawal")
    target = git(custody.authority, "rev-parse", "--verify", "refs/heads/review", max_stdout=41)
    if target != (request.review_commit + "\n").encode("ascii"):
        raise ContractViolation("source preparation target moved")
    document = read_review_document(custody.authority, request.review_commit)
    if (len(document) != request.document_bytes
            or hashlib.sha256(document).hexdigest() != request.document_sha256):
        raise ContractViolation("source preparation mismatch")
    verify_review_objects(custody.authority, document)
    return document


def prepare_and_withdraw(parent: Path, staged: Path, request: SourceReviewInput) -> str:
    """Reserve the parent for one window. Only registered windows can recover."""
    if any(parent.iterdir()):
        raise ContractViolation("source preparation already exists")
    custody = prepare_staged(staged, request, parent)
    recover_and_withdraw(parent, custody.window_id, staged, request)
    return custody.window_id


def _receive(fd: int, size: int, *, timeout: float = 30) -> bytes:
    """Require EOF by one deadline, including when the sender stalls at exactly size."""
    deadline = time.monotonic() + timeout
    data = bytearray()
    while len(data) <= size:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise ContractViolation("source transfer timed out")
        chunk = os.read(fd, size + 1 - len(data))
        if not chunk:
            if len(data) == size:
                return bytes(data)
            break
        data.extend(chunk)
    raise ContractViolation("source transfer length mismatch")


def _check_store(
    opened: stores.OpenedBundle, key: str, sealed: NativeOperatorStoreIdentityV1,
) -> None:
    if (sys.platform != "linux" or os.geteuid() == 0
            or opened.store_identity.uid != os.geteuid()
            or sealed.subscription_mode_adapter_revision != stores.UNQUALIFIED_REVISION
            or sealed.store_conformance_revision != stores.UNQUALIFIED_REVISION
            or stores._descriptor_names(opened) != ("1.json",) or os.listdir(opened.store_fd)):
        raise ContractViolation("expected an empty unqualified preparation store")
    stores._check_descriptor(
        opened, stores._descriptor(stores._read_metadata(opened, "1.json")),
        key=key, generation=1, sealed=sealed,
    )


def _private_parent(parent: Path) -> None:
    os.close(stores._open_trusted_directory(parent.parent))
    info = parent.lstat()
    if (sys.platform != "linux" or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700 or parent.resolve(strict=True) != parent):
        raise ContractViolation("expected private preparation parent")


def main() -> None:
    """Inspect under a fresh lock, or prepare under the maintenance helper."""
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--boot", required=True)
    parser.add_argument("--installation", required=True)
    parser.add_argument("--parent", type=Path, required=True)
    origin = parser.add_mutually_exclusive_group(required=True)
    origin.add_argument("--staged", type=Path)
    origin.add_argument("--stream", action="store_true")
    origin.add_argument("--inspect", choices=["fresh", "withdrawn"])
    parser.add_argument("--request", required=True)
    parser.add_argument("--identity", required=True)
    parser.add_argument("--recover-window")
    # The maintenance helper supplies these five arguments.
    parser.add_argument("--store-root", type=Path, required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--custody", choices=["maintenance"])
    parser.add_argument("--lock-fd", type=int)
    parser.add_argument("--floor", type=int)
    args = parser.parse_args()
    require_source_review_observation(
        expected_boot=args.boot, expected_installation=args.installation,
    )
    request = SourceReviewInput.model_validate_json(args.request)
    sealed = NativeOperatorStoreIdentityV1.model_validate_json(args.identity)
    _private_parent(args.parent)
    if args.inspect:
        inherited = (args.custody, args.lock_fd, args.floor, args.recover_window)
        if any(v is not None for v in inherited):
            parser.error("inspection must acquire a fresh lock")
        opened = stores._open_offline(args.store_root, args.key, 0, "preparation store busy")
        try:
            _check_store(opened, args.key, sealed)
            if args.inspect == "fresh":
                if (any(args.parent.iterdir())
                        or os.path.lexists(opened.bundle_path / "active.json")):
                    raise ContractViolation("expected a fresh preparation")
            else:
                if stores._current_withdrawal(opened, args.key).generation_floor != 1:
                    raise ContractViolation("preparation withdrawal missing")
                windows = list(args.parent.iterdir())
                if windows:
                    window, = windows
                    custody = SourceReviewCustody.recover(args.parent, window.name)
                    _check_preparation(custody)
                    _verify_withdrawn(custody, request)
                    print(custody.window_id)
        finally:
            stores._close_opened(opened)
        print(args.inspect, sealed.operator_binding_digest)
        return
    if args.floor != 1 or args.custody != "maintenance" or args.lock_fd is None:
        raise ContractViolation("expected generation-one maintenance")
    with stores.inherit_maintenance(
        args.store_root, args.key, args.lock_fd, generation_floor=args.floor, parent=os.getppid(),
    ) as held:
        _check_store(held._opened, args.key, sealed)
        if args.recover_window is not None:
            window_id = args.recover_window
            recover_and_withdraw(args.parent, window_id, args.staged, request)
        elif args.stream:
            if any(args.parent.iterdir()):
                raise ContractViolation("source preparation already exists")
            document = _receive(0, request.document_bytes)
            custody = prepare_document(
                document, args.parent, size=request.document_bytes,
                sha256=request.document_sha256, commit=request.review_commit,
            )
            window_id = custody.window_id
            recover_and_withdraw(args.parent, window_id, None, request)
        else:
            window_id = prepare_and_withdraw(args.parent, args.staged, request)
        held.check()
    if args.stream:
        print(canonical_json({
            "window": window_id, "request": request, "boot": args.boot,
            "installation": args.installation, "binding": sealed.operator_binding_digest,
        }))
    else:
        print(window_id)


if __name__ == "__main__":
    main()
