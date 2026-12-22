"""Installed source-review phases for a trusted supervisor. Dispatch requires a root permit."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter

from constructicon.api import change_review_source as source
from constructicon.api import source_review_guest as guest
from constructicon.api._maintenance_source import read_bounded, write_once
from constructicon.api.change_review_source import SourceReviewInput, SourceReviewReply
from constructicon.api.claude_qualification import CAPABILITY, fixed_grants
from constructicon.api.source_review_assembly import assemble_source_review
from constructicon.api.source_review_observation import require_source_review_observation
from constructicon.core.errors import ContractViolation
from constructicon.core.grants import EffectiveGrants
from constructicon.core.identity import canonical_json, digest, parse_json_value
from constructicon.core.manifest import source_graph_hash_for
from constructicon.core.qualification import QualificationAuthorization
from constructicon.core.run import RunStatus
from constructicon.substrate.executors.claude_host import ClaudeHostSession
from constructicon.substrate.executors.claude_provider import source_permit_path
from constructicon.substrate.executors.operator_store import BindingStore
from constructicon.substrate.executors.qualification import _read_authorization_bytes
from constructicon.substrate.git.review_custody import SourceReviewCustody


def review_pins(
    request: SourceReviewInput, grants: EffectiveGrants, runtime: str,
) -> dict[str, object]:
    instruction = source.instruction_for(request)
    return {
        **request.model_dump(mode="json"),
        "instruction_sha256": str(source.instruction_digest(instruction)).removeprefix("sha256:"),
        "source_graph": str(source_graph_hash_for(source.source_graph(grants))),
        "component": str(source.source_definition().content_hash()),
        "guard": str(source.guard_revision()), "actor": source.ACTOR_ID,
        "scope": source.SCOPE.render(), "capability": CAPABILITY,
        "grants": grants.model_dump(mode="json"), "runtime": runtime,
    }


def store_pin(binding: BindingStore) -> str:
    """Compare the same reserved store across processes without returning a locator."""
    return str(digest("source-review-store", 1, {
        "root": str(binding.root), "key": binding.key,
        "sealed": binding.sealed.model_dump(mode="json"),
    }))


def observed_pins(route: guest.SourceQualification) -> dict[str, object]:
    return review_pins(
        route.request, fixed_grants(route.provider), str(route.provider.launcher.expected_runtime),
    )


class SourceRunRefused(ContractViolation):
    """The run stopped during reassembly, before entering the executor."""


@dataclass(frozen=True)
class SourceReviewOperator:
    """Inputs come from protected operator configuration, never the staging area."""

    host: ClaudeHostSession
    parent: Path
    boot: str
    installation: str

    def _check(self) -> None:
        require_source_review_observation(
            expected_boot=self.boot, expected_installation=self.installation,
        )

    def prepare(self, directory: Path, request: SourceReviewInput) -> str:
        self._check()
        return guest.prepare_staged(directory, request, self.parent).window_id

    def _observe(
        self, window_id: str, request: SourceReviewInput,
    ) -> guest.SourceQualification:
        self._check()
        custody = SourceReviewCustody.recover(self.parent, window_id)
        return guest.qualify_source(custody, request, partial(assemble_source_review, self.host))

    def qualify(self, window_id: str, request: SourceReviewInput) -> dict[str, object]:
        """Return observed record fields and the separately bound provider revision."""
        route = self._observe(window_id, request)
        return observed_pins(route) | {
            "provider_revision": route.provider.identity.revision,
            "store_pin": store_pin(route.provider.binding_store),
        }

    async def run(
        self, window_id: str, request: SourceReviewInput, permit: QualificationAuthorization,
        *, revision: str, approval_id: str, expires_at: datetime, expected_store: str,
        source_authorization: Path | None = None,
    ) -> SourceReviewReply:
        """Reassemble independently and check the supervisor-supplied permit."""
        custody = SourceReviewCustody.recover(self.parent, window_id)
        try:
            route = self._observe(window_id, request)
            if store_pin(route.provider.binding_store) != expected_store:
                raise ContractViolation("source review provider store mismatch")
            if str(route.provider.identity.revision) != revision or permit.revision != revision:
                raise ContractViolation("source review revision changed")
        except BaseException as exc:
            guest.withdraw_source(custody)
            if isinstance(exc, Exception):
                raise SourceRunRefused(str(exc)) from exc
            raise
        return await guest.run_qualified(
            route, permit, approval_id=approval_id, expires_at=expires_at,
            source_authorization=source_authorization,
        )

    async def recover(self, window_id: str, request: SourceReviewInput) -> RunStatus:
        self._check()
        return await guest.recover_source_review(
            request, self.parent, window_id, assemble=partial(assemble_source_review, self.host),
        )


# Only the trusted supervisor supplies these bytes. Paths, host configuration
# and provider factories never come from an envelope or the staged document.
class _Phase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    request: SourceReviewInput


class _Prepare(_Phase):
    phase: Literal["prepare"]


class _Window(_Phase):
    phase: Literal["qualify", "recover"]
    window_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class _Run(_Phase):
    phase: Literal["run"]
    window_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    approval_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    expires_at: AwareDatetime
    slot: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    permit_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    revision: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    store_pin: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


_Command = _Prepare | _Window | _Run
_PHASE: TypeAdapter[_Command] = TypeAdapter(_Command)
COMMAND_LIMIT = 8192


async def source_command(
    operator: SourceReviewOperator, raw: bytes, *, staged: Path | None = None,
) -> bytes:
    """Handle one private phase. Only metadata crosses the response channel."""
    if not 0 < len(raw) <= COMMAND_LIMIT:
        raise ContractViolation("invalid source review command size")
    try:
        parse_json_value(raw.decode("utf-8"))
        command = _PHASE.validate_json(raw)
    except (ValueError, RecursionError):
        raise ContractViolation("invalid source review command") from None
    request = command.request
    if isinstance(command, _Prepare):
        if staged is None:
            raise ContractViolation("missing source staging directory")
        return canonical_json({"window_id": operator.prepare(staged, request)}).encode()
    if staged is not None:
        raise ContractViolation("unexpected source staging directory")
    window = command.window_id
    if isinstance(command, _Window):
        if command.phase == "recover":
            status = await operator.recover(window, request)
            return canonical_json({"status": status.value}).encode()
        return canonical_json(operator.qualify(window, request)).encode()

    custody = SourceReviewCustody.recover(operator.parent, window)
    try:
        if command.slot is None:
            data = _read_authorization_bytes(source_permit_path(custody))
        else:
            data = read_bounded(operator.parent / ("selection-" + command.slot), COMMAND_LIMIT)
        if hashlib.sha256(data).hexdigest() != command.permit_sha256:
            raise ContractViolation("source review permit readback mismatch")
        permit = QualificationAuthorization.model_validate_json(data)
        if permit.model_dump_json().encode() != data:
            raise ContractViolation("noncanonical source review permit")
        reply = await operator.run(
            window, request, permit, revision=command.revision,
            approval_id=command.approval_id, expires_at=command.expires_at,
            expected_store=command.store_pin, source_authorization=source_permit_path(custody),
        )
    except BaseException:
        guest.withdraw_source(custody)
        raise
    payload = reply.model_dump_json().encode()
    write_once(custody.directory / "reply.json", payload)
    return canonical_json({
        "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest(),
    }).encode()
