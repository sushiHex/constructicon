"""One installed service phase. The operator supplies pinned host configuration."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import re
import sys
from dataclasses import asdict
from pathlib import Path

from constructicon.api._maintenance_source import read_bounded
from constructicon.api.change_review_source import (
    REPLY_MAX_BYTES,
    SourceReviewInput,
    SourceReviewReply,
)
from constructicon.api.source_review_delivery import settle_source_review
from constructicon.api.source_review_guest import withdraw_source
from constructicon.api.source_review_observation import require_source_review_observation
from constructicon.api.source_review_operator import (
    COMMAND_LIMIT,
    SourceReviewOperator,
    SourceRunRefused,
    source_command,
)
from constructicon.api.source_review_placement import ROOT_PATTERN
from constructicon.api.source_review_preparation import _private_parent, _receive
from constructicon.api.source_review_store import DedicatedSourceStore
from constructicon.core.errors import ContractViolation
from constructicon.core.identity import canonical_json
from constructicon.core.native_operator import NativeOperatorStoreIdentityV1
from constructicon.core.qualification import QualificationAuthorization
from constructicon.substrate.executors import operator_store as stores
from constructicon.substrate.executors.claude_host import ClaudeHostSession
from constructicon.substrate.executors.claude_provider import source_permit_path
from constructicon.substrate.git.review_custody import SourceReviewCustody
from constructicon.substrate.git.review_document import prepare_document

REPLY_LIMIT = 6 * REPLY_MAX_BYTES + COMMAND_LIMIT


def _service(operator: SourceReviewOperator, args: argparse.Namespace) -> bytes:
    if args.action == "prepare":
        if args.window is None:
            raise ContractViolation("missing source window")
        request = SourceReviewInput.model_validate_json(args.metadata)
        document = _receive(0, request.document_bytes)
        custody = prepare_document(
            document, operator.parent, size=request.document_bytes,
            sha256=request.document_sha256, commit=request.review_commit,
            window_id=args.window,
        )
        return canonical_json({"window_id": custody.window_id}).encode()
    if args.action == "command":
        return asyncio.run(source_command(operator, args.metadata.encode()))
    custody = SourceReviewCustody.recover(operator.parent, args.window)
    if os.path.lexists(source_permit_path(custody)):
        raise ContractViolation("source permit still present")
    if args.action == "close":
        withdraw_source(custody)
        return b"ok"
    if args.action != "collect" or not 0 < args.size <= COMMAND_LIMIT:
        raise ContractViolation("invalid source collection")
    raw = _receive(0, args.size)
    permit = QualificationAuthorization.model_validate_json(raw)
    payload = read_bounded(custody.directory / "reply.json", REPLY_LIMIT)
    if hashlib.sha256(payload).hexdigest() != args.metadata:
        raise ContractViolation("unexpected retained source reply")
    reply = SourceReviewReply.model_validate_json(payload)
    usage = settle_source_review(custody, permit.authorization_id, permit, reply, replay=True)
    return canonical_json({
        "window_id": custody.window_id, "approval": permit.authorization_id,
        "reply": reply.model_dump(mode="json"), "usage": usage.model_dump(mode="json"),
    }).encode()


def main() -> None:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    for name in ("root", "boot", "installation", "store-root", "key", "identity"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--generation", required=True, type=int)
    parser.add_argument("--action", required=True, choices=(
        "prepare", "command", "close", "collect", "verify", "withdraw",
    ))
    parser.add_argument("--window")
    parser.add_argument("--metadata")
    parser.add_argument("--size", type=int)
    parser.add_argument("--configuration", type=Path)
    parser.add_argument("--configuration-sha256")
    parser.add_argument("--sealed", type=Path)
    parser.add_argument("--qualification", type=Path)
    args = parser.parse_args()
    try:
        _execute(args)
    except Exception as exc:
        # Never reflect vendor data, paths, request values or validation text.
        reasons = {
            "invalid source host": "host",
            "source-review-observation-controller": "controller",
            "source-review-observation-boot": "boot",
            "source store generation mismatch": "generation",
            "source review store generation mismatch": "generation",
            "source review provider store mismatch": "provider-store",
            "source permit still present": "permit-present",
            "unexpected retained source reply": "reply-digest",
            "native store retained lock is held": "store-busy",
        }
        reason = reasons.get(str(exc), "busy" if isinstance(exc, BlockingIOError) else "failed")
        if isinstance(exc, SourceRunRefused):
            sys.exit(f"source-review-before-dispatch-{reason}")
        sys.exit(f"source-review-{args.action}-{reason}")


def _execute(args: argparse.Namespace) -> None:
    if sys.platform != "linux" or not re.fullmatch(ROOT_PATTERN, args.root):
        raise ContractViolation("invalid source host")
    require_source_review_observation(
        expected_boot=args.boot, expected_installation=args.installation,
    )
    binding = stores.BindingStore(
        Path(args.store_root), args.key,
        NativeOperatorStoreIdentityV1.model_validate_json(args.identity),
    )
    store = DedicatedSourceStore(binding, args.generation)
    if args.action == "withdraw":
        uid = stores._operator_root(binding.root, stores._service("m8-service"))
        stores._operator_bundle(binding.root, binding.key, uid)
        # Check the physical identity and generation before mutating the reserved
        # store. The operator excludes publication across both lock acquisitions.
        opened = stores._open_offline(binding.root, binding.key, 150, "source store busy")
        try:
            store.check_generation(opened)
        finally:
            stores._close_opened(opened)
        result = canonical_json(asdict(store.withdraw())).encode()
    else:
        if os.geteuid() == 0:
            raise ContractViolation("expected source service")
        import fcntl

        parent = Path(args.root) / "p"
        _private_parent(parent)
        # Serialize close against a still-running child after transport loss.
        fd = os.open(parent, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.action == "verify":
                store.verify(args.metadata)
                result = b"ok"
            else:
                host = ClaudeHostSession(
                    args.configuration, args.configuration_sha256, binding.root, binding.key,
                    args.sealed, args.qualification, parent,
                )
                operator = SourceReviewOperator(host, parent, args.boot, args.installation)
                result = _service(operator, args)
        finally:
            os.close(fd)
    sys.stdout.buffer.write(result)


if __name__ == "__main__":
    main()
