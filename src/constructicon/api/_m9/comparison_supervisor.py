"""Installed supervisor for the eight enumerated M9 paired-diagnostic READs."""

from __future__ import annotations

import asyncio
import os
import re
import stat
import sys
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from constructicon.api._m9.comparison_entry import _prepare
from constructicon.api._m9.comparison_protocol import (
    MAX_OUTPUT_BYTES,
    AttemptEvidence,
    AttemptSpec,
    ComparisonPackage,
    Exam,
    Sha256,
    output_sha256,
)
from constructicon.api._m9.comparison_read import (
    ACTOR_ID,
    BINDING,
    CAPABILITY,
    bound_read_attempt,
    read_assembly_digest,
    read_grants_digest,
    read_graph,
    require_read_permit,
)
from constructicon.api._m9.comparison_run import ComparisonReport, run_comparison
from constructicon.core.envelope import utc_now
from constructicon.core.identity import Digest, canonical_json
from constructicon.core.manifest import source_graph_hash_for
from constructicon.core.qualification import QualificationAuthorization
from constructicon.substrate._lifetime import finish_owned
from constructicon.substrate.executors.codex import CodexOperatorProvider
from constructicon.substrate.executors.codex_host import READ_GRANTS, HostSession, operator_provider
from constructicon.substrate.executors.operator_store import _open_trusted_directory
from constructicon.substrate.executors.qualification import MAX_AUTHORIZATION_BYTES

LIMIT = 131072
DEADLINE_SECONDS = 180
# The existing operator allowances for positive permit closure, withdrawal and park.
CLEANUP_RESERVE = timedelta(seconds=180 + 320 + 240)
EXPOSURE = (
    "Accept subscription overage for eight application turns, one turn each, at most 120 "
    "executor seconds each. Tokens are observational. Backend requests and money are unknown."
)
_WINDOW = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_BOOT = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_Digests = Annotated[tuple[Sha256, ...], Field(min_length=8, max_length=8)]


class ComparisonSelection(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    consumer: Literal["m9-paired-diagnostic"] = "m9-paired-diagnostic"
    window_id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]
    boot_id: Annotated[str, Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
    installation: Sha256
    not_after: AwareDatetime
    package: ComparisonPackage
    manifests: _Digests
    permits: _Digests

    @property
    def canonical_bytes(self) -> bytes:
        return canonical_json(self).encode()

    @property
    def digest(self) -> str:
        return output_sha256(self.canonical_bytes)


def _boot_id() -> str:
    value = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    if not _BOOT.fullmatch(value):
        raise ValueError("comparison boot identity is unavailable")
    return value


def _installation() -> str:
    here = Path(__file__)
    files = (here, here.with_name("comparison_journal.py"), here.with_name("comparison_host.py"))
    return output_sha256(canonical_json({
        file.name: output_sha256(file.read_bytes()) for file in files
    }).encode())


def custody_path(host: HostSession, window_id: str) -> Path:
    if not _WINDOW.fullmatch(window_id):
        raise ValueError("invalid comparison window identity")
    return host.launch_root / "qualification" / f"m9-comparison-{window_id}"


def state_path(host: HostSession) -> Path:
    if sys.platform != "linux":
        raise ValueError("comparison state requires the Linux host")
    directory = host.state / "paired-diagnostic"
    info = directory.stat(follow_symlinks=False)
    if (
        directory.resolve(strict=True) != directory or info.st_uid != os.getuid()
        or not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700
    ):
        raise ValueError("comparison requires private prepared state")
    return directory


def _check_binding(provider: CodexOperatorProvider) -> None:
    binding = provider.binding_store
    if binding is None:
        raise ValueError("comparison requires the active generation")
    binding.close_candidate(binding.open_candidate())


def _read_protected(path: Path, limit: int) -> bytes:
    if sys.platform != "linux":
        raise ValueError("comparison custody requires the Linux host")
    parent = _open_trusted_directory(path.parent)
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != 0
                or stat.S_IMODE(info.st_mode) != 0o640
            ):
                raise ValueError("comparison custody file is not protected")
            raw = stream.read(limit + 1)
    finally:
        os.close(parent)
    if not 0 < len(raw) <= limit:
        raise ValueError("comparison custody file exceeds bounds")
    return raw


def _permit_bytes(permit: QualificationAuthorization) -> bytes:
    return canonical_json(permit).encode()


def _fresh(directory: Path) -> None:
    # The deliberately dedicated state is shared by all candidates on this
    # session. Leaving the reservation behind fences a fresh selection too.
    if next(directory.iterdir(), None) is not None:
        raise FileExistsError("comparison requires fresh attempt custody")


def prepare_selection(
    exam: Exam,
    host: HostSession,
    window_id: str,
    not_after: datetime,
    subscription_acceptance: str,
) -> tuple[ComparisonSelection, tuple[QualificationAuthorization, ...]]:
    """Compile eight candidate permits and exact installed manifest pins without acquiring."""
    custody_path(host, window_id)
    if subscription_acceptance != EXPOSURE:
        raise ValueError("comparison subscription exposure requires exact acceptance")
    now = utc_now()
    if not_after.tzinfo is None or not (
        now + timedelta(seconds=8 * DEADLINE_SECONDS) + CLEANUP_RESERVE
        < not_after <= now + timedelta(hours=1)
    ):
        raise ValueError("comparison cutoff does not reserve time for the eight attempts")
    directory = state_path(host)
    _fresh(directory)
    provider = operator_provider(host)
    _check_binding(provider)
    identity = provider.identity
    model = READ_GRANTS.model_selection.model
    if model is None:
        raise ValueError("comparison requires an explicit model")
    package = ComparisonPackage(
        exam=exam,
        assembly_digest=str(read_assembly_digest()),
        baseline_manifest=str(source_graph_hash_for(read_graph("baseline"))),
        candidate_manifest=str(source_graph_hash_for(read_graph("candidate"))),
        grants_digest=str(read_grants_digest()),
        provider=CAPABILITY,
        model=model,
        configuration_digest=str(identity.configuration_digest),
        generation=str(identity.store.operator_binding_digest),
        deadline_seconds=DEADLINE_SECONDS,
        max_output_bytes=MAX_OUTPUT_BYTES,
        subscription_acceptance=subscription_acceptance,
    )
    permits = tuple(
        QualificationAuthorization(
            authorization_id=f"m9-comparison-{window_id}-{spec.index:02}",
            stage="qualification-read",
            actor_id=ACTOR_ID,
            idempotency_key=bound.idempotency_key,
            scope=bound.scope,
            binding=BINDING,
            source_graph_hash=bound.source_graph_hash,
            capability_id=CAPABILITY,
            revision=identity.revision,
            operator_binding_digest=identity.store.operator_binding_digest,
            journal=str(directory / f"run-{spec.index:02}.sqlite"),
            max_epoch=1,
            not_after=not_after - CLEANUP_RESERVE,
            grants=READ_GRANTS,
            attempt_record=str(directory / f"attempt-{spec.index:02}.json"),
        )
        for spec in package.attempts()
        for bound in (bound_read_attempt(package, spec),)
    )
    providers = tuple(operator_provider(host, permit) for permit in permits)
    plans = _prepare(package, providers)
    selection = ComparisonSelection(
        window_id=window_id, boot_id=_boot_id(), installation=_installation(),
        not_after=not_after, package=package,
        manifests=tuple(str(plan.manifest) for plan in plans),
        permits=tuple(output_sha256(_permit_bytes(permit)) for permit in permits),
    )
    return selection, permits


def _check_selection(
    selection: ComparisonSelection, host: HostSession, custody: Path,
    permits: tuple[QualificationAuthorization, ...],
) -> None:
    if (
        custody_path(host, selection.window_id) != custody
        or selection.boot_id != _boot_id() or selection.installation != _installation()
        or selection.not_after <= utc_now()
        or selection.package.subscription_acceptance != EXPOSURE
        or selection.package.deadline_seconds != DEADLINE_SECONDS
        or selection.package.max_output_bytes != MAX_OUTPUT_BYTES
        or len(set(selection.manifests)) != 8 or len(set(selection.permits)) != 8
        or len(permits) != 8
    ):
        raise ValueError("comparison selection differs from installed and approved scope")
    directory = host.state / "paired-diagnostic"
    if len({permit.revision for permit in permits}) != 1:
        raise ValueError("comparison permits name different capability revisions")
    for spec, permit in zip(selection.package.attempts(), permits, strict=True):
        index = spec.index
        if (
            permit.authorization_id != f"m9-comparison-{selection.window_id}-{index:02}"
            or permit.not_after != selection.not_after - CLEANUP_RESERVE
            or permit.journal != str(directory / f"run-{index:02}.sqlite")
            or permit.attempt_record != str(directory / f"attempt-{index:02}.json")
            or selection.permits[index - 1] != output_sha256(_permit_bytes(permit))
        ):
            raise ValueError("comparison permit differs from enumerated authority")
        require_read_permit(
            bound_read_attempt(selection.package, spec), permit,
            revision=permit.revision, operator_binding_digest=Digest(selection.package.generation),
        )


def parse_selection(
    raw: bytes, permit_bytes: tuple[bytes, ...], expected_selection: str,
) -> tuple[ComparisonSelection, tuple[QualificationAuthorization, ...]]:
    """Validate archived selected records without re-opening live authority."""
    if not 0 < len(raw) <= LIMIT or output_sha256(raw) != expected_selection:
        raise ValueError("comparison selection digest changed")
    selection = ComparisonSelection.model_validate_json(raw)
    if selection.canonical_bytes != raw:
        raise ValueError("comparison selection is not canonical")
    permits = []
    for raw, expected in zip(permit_bytes, selection.permits, strict=True):
        if not 0 < len(raw) <= MAX_AUTHORIZATION_BYTES or output_sha256(raw) != expected:
            raise ValueError("comparison permit digest changed")
        permit = QualificationAuthorization.model_validate_json(raw)
        if _permit_bytes(permit) != raw:
            raise ValueError("comparison permit is not canonical")
        permits.append(permit)
    return selection, tuple(permits)


def load_selection(
    host: HostSession, custody: Path, expected_selection: str,
) -> tuple[ComparisonSelection, tuple[QualificationAuthorization, ...]]:
    raw = _read_protected(custody / "selection.json", LIMIT)
    selection, authorizations = parse_selection(raw, tuple(
        _read_protected(custody / f"permit-{index:02}.json", MAX_AUTHORIZATION_BYTES)
        for index in range(1, 9)
    ), expected_selection)
    _check_selection(selection, host, custody, authorizations)
    return selection, authorizations


async def run_supervised(
    host: HostSession, custody: Path, expected_selection: str,
) -> ComparisonReport:
    """Execute only the placed selection, stopping after the first failed attempt."""
    from constructicon.api._m9.comparison_journal import execute_qualified_attempt

    directory = state_path(host)
    _fresh(directory)
    selection, permits = load_selection(host, custody, expected_selection)
    now = utc_now()
    if not now + timedelta(seconds=8 * DEADLINE_SECONDS) < permits[0].not_after:
        raise ValueError("comparison cutoff does not reserve time for the eight attempts")
    providers = tuple(operator_provider(host, permit) for permit in permits)
    plans = _prepare(selection.package, providers)
    if tuple(str(plan.manifest) for plan in plans) != selection.manifests:
        raise ValueError("comparison manifests differ from the frozen preflight")
    active: asyncio.Task[AttemptEvidence] | None = None

    async def dispatch(spec: AttemptSpec) -> AttemptEvidence:
        active_plan = plans[spec.index - 1]
        # No later attempt can proceed after revocation, a boot or generation
        # change, installation drift, custody loss or expiry.
        load_selection(host, custody, expected_selection)
        permit = permits[spec.index - 1]
        if not utc_now() + timedelta(seconds=spec.deadline_seconds) < permit.not_after:
            raise ValueError("comparison attempt cannot fit in the selection cutoff")
        provider = operator_provider(host, permit)
        if provider.identity != active_plan.provider.identity:
            raise ValueError("comparison provider identity changed after preflight")
        _check_binding(provider)
        return await execute_qualified_attempt(replace(active_plan, provider=provider), spec)

    async def tracked_dispatch(spec: AttemptSpec) -> AttemptEvidence:
        nonlocal active
        active = asyncio.current_task()
        return await dispatch(spec)

    try:
        return await run_comparison(directory, selection.package, tracked_dispatch)
    finally:
        if active is not None and not active.done():
            await finish_owned(asyncio.create_task(asyncio.wait((active,))))
