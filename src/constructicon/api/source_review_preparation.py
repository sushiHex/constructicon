"""Installed, prepare-only custody check. No provider, permit or run."""

from __future__ import annotations

import argparse
import hashlib
import os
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
from constructicon.core.native_operator import NativeOperatorStoreIdentityV1
from constructicon.substrate.executors import operator_store as stores
from constructicon.substrate.git.review_custody import SourceReviewCustody
from constructicon.substrate.git.review_document import read_review_document, verify_review_objects
from constructicon.substrate.git.review_process import git


def recover_and_withdraw(
    parent: Path, window_id: str, staged: Path, request: SourceReviewInput,
) -> None:
    """Close a registered preparation even when there is no run journal."""
    custody = SourceReviewCustody.recover(parent, window_id)
    if (list(parent.iterdir()) != [custody.directory]
            or {p.name for p in custody.directory.iterdir()} - {
                "git", "w", "e", "registration", "withdrawn",
            }):
        raise ContractViolation("unexpected source preparation state")
    withdraw_source(custody)
    target = git(custody.authority, "rev-parse", "--verify", "refs/heads/review", max_stdout=41)
    if target != (request.review_commit + "\n").encode("ascii"):
        raise ContractViolation("source preparation target moved")
    document = read_review_document(custody.authority, request.review_commit)
    if (len(document) != request.document_bytes
            or hashlib.sha256(document).hexdigest() != request.document_sha256):
        raise ContractViolation("source preparation mismatch")
    verify_review_objects(custody.authority, document)
    # Registration is durable before prepare_staged consumes the leaf.
    if any(staged.iterdir()):
        if read_staged(staged, request) != document:
            raise ContractViolation("source staging changed during recovery")
        consume_staged(staged)


def prepare_and_withdraw(parent: Path, staged: Path, request: SourceReviewInput) -> str:
    """Reserve the parent for one window. Only registered windows can recover."""
    if any(parent.iterdir()):
        raise ContractViolation("source preparation already exists")
    custody = prepare_staged(staged, request, parent)
    recover_and_withdraw(parent, custody.window_id, staged, request)
    return custody.window_id


def main() -> None:
    """Run as the maintenance helper's service child with supervisor-pinned inputs."""
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--boot", required=True)
    parser.add_argument("--installation", required=True)
    parser.add_argument("--parent", type=Path, required=True)
    parser.add_argument("--staged", type=Path, required=True)
    parser.add_argument("--request", required=True)
    parser.add_argument("--identity", required=True)
    parser.add_argument("--recover-window")
    # The maintenance helper supplies these five arguments.
    parser.add_argument("--store-root", type=Path, required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--custody", choices=["maintenance"], required=True)
    parser.add_argument("--lock-fd", type=int, required=True)
    parser.add_argument("--floor", type=int, required=True)
    args = parser.parse_args()
    require_source_review_observation(
        expected_boot=args.boot, expected_installation=args.installation,
    )
    request = SourceReviewInput.model_validate_json(args.request)
    sealed = NativeOperatorStoreIdentityV1.model_validate_json(args.identity)
    if (os.geteuid() == 0 or args.floor != 1
            or sealed.subscription_mode_adapter_revision != stores.UNQUALIFIED_REVISION
            or sealed.store_conformance_revision != stores.UNQUALIFIED_REVISION):
        raise ContractViolation("expected an unqualified preparation store")
    with stores.inherit_maintenance(
        args.store_root, args.key, args.lock_fd, generation_floor=args.floor, parent=os.getppid(),
    ) as held:
        opened = held._opened
        stores._check_descriptor(
            opened, stores._descriptor(stores._read_metadata(opened, "1.json")),
            key=args.key, generation=1, sealed=sealed,
        )
        if opened.store_identity.uid != os.geteuid() or os.listdir(opened.store_fd):
            raise ContractViolation("expected an empty preparation store")
        if args.recover_window is None:
            window_id = prepare_and_withdraw(args.parent, args.staged, request)
        else:
            window_id = args.recover_window
            recover_and_withdraw(args.parent, window_id, args.staged, request)
        held.check()
    print(window_id)


if __name__ == "__main__":
    main()
