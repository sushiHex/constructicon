"""Local supervisor for the installed offline source guest."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from constructicon.api import change_review_source as source
from constructicon.api import source_review_guest as guest
from constructicon.core.address import GitSha, RunId
from constructicon.core.run import RunStatus
from constructicon.substrate.executors.claude_provider import ClaudeOperatorProvider
from constructicon.substrate.git.review_custody import SourceReviewCustody
from examples.change_review_commit import ReviewSubject
from examples.source_review_approval import OfflineApproval
from examples.source_review_rehearsal import SimulatedUsage, _counter, _verified_document, _write


@dataclass(frozen=True)
class SimulatedDelivery:
    subject: ReviewSubject
    approval_id: str
    usage: SimulatedUsage
    reply: str = field(repr=False)
    simulated: Literal[True] = field(default=True, init=False)
    cost_usd: None = field(default=None, init=False)


def _request(subject: ReviewSubject) -> source.SourceReviewInput:
    return source.SourceReviewInput(
        review_commit=subject.review_commit, document_sha256=subject.document_sha256,
        document_bytes=subject.document_bytes,
    )


async def recover_source_review(
    subject: ReviewSubject, parent: Path, window_id: str, *,
    assemble: Callable[[SourceReviewCustody, GitSha], ClaudeOperatorProvider],
) -> RunStatus:
    return await guest.recover_source_review(
        _request(subject), parent, window_id, assemble=assemble,
    )


async def run_source_review(
    subject: ReviewSubject, parent: Path, *, approval: OfflineApproval,
    assemble: Callable[[SourceReviewCustody, GitSha], ClaudeOperatorProvider],
    collect: Callable[[SimulatedDelivery], None],
    transfer: Callable[[bytes], Path] | None = None,
) -> RunId:
    request = _request(subject)
    instruction = source.instruction_for(request)
    approval.claim(subject, instruction, datetime.now(UTC))
    document = _verified_document(subject)
    if transfer is None:
        with TemporaryDirectory(dir=parent) as temporary:
            directory = Path(temporary)
            fd = os.open(directory / "review.txt", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(document)
            custody = guest.prepare_staged(directory, request, parent)
    else:
        custody = guest.prepare_staged(transfer(document), request, parent)
    try:
        route = guest.qualify_source(custody, request, assemble)
        approval.require_review(subject, source.instruction_for(route.request), datetime.now(UTC))
        permit = guest.rehearsal_permit(route, approval.approval_id, approval.expires_at)
    except Exception:
        guest.withdraw_source(custody)
        raise
    reply = await guest.run_qualified(
        route, permit, approval_id=approval.approval_id, expires_at=approval.expires_at,
    )
    _deliver(subject, custody, approval.approval_id, reply, collect)
    return permit.run_id


def _deliver(subject, custody, approval_id, reply, collect):
    usage = SimulatedUsage(
        custody.window_id, "success",
        _counter(reply.usage.input_tokens) if reply.usage else None,
        _counter(reply.usage.output_tokens) if reply.usage else None,
    )
    _write(custody, "usage.json", json.dumps(asdict(usage)))
    collect(SimulatedDelivery(subject, approval_id, usage, reply.reply))
