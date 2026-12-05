"""Compile comparison admission pins without starting a controller or native turn."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from constructicon.api._m9.comparison_protocol import (
    ComparisonPackage,
)
from constructicon.api._m9.comparison_read import (
    CAPABILITY,
    BoundReadAttempt,
    bound_read_attempt,
    require_read_permit,
)
from constructicon.api.system import DEFAULT_ADMISSION_LIMITS
from constructicon.core.envelope import utc_now
from constructicon.core.identity import Digest
from constructicon.runtime.authoring import admit_authored_graph
from constructicon.runtime.registry import (
    CapabilityDescriptor,
    ComponentRegistry,
    InMemoryRegistryStore,
)
from constructicon.substrate.executors.codex import UNQUALIFIED_PREREQUISITES, CodexOperatorProvider
from constructicon.substrate.executors.codex_host import READ_GRANTS, READ_PROFILE


@dataclass(frozen=True)
class _Prepared:
    bound: BoundReadAttempt
    provider: CodexOperatorProvider
    descriptor: CapabilityDescriptor
    journal: Path
    attempt_record: Path
    manifest: Digest


def _prepare(
    package: ComparisonPackage, providers: Sequence[CodexOperatorProvider],
) -> tuple[_Prepared, ...]:
    attempts = package.attempts()
    if len(providers) != len(attempts):
        raise ValueError("comparison requires eight separately authorized providers")
    paths: set[Path] = set()
    permit_ids: set[str] = set()
    revisions: set[str] = set()
    prepared: list[_Prepared] = []
    for spec, provider in zip(attempts, providers, strict=True):
        bound = bound_read_attempt(package, spec)
        authorization = provider.qualification
        identity = provider.identity
        if (
            type(provider) is not CodexOperatorProvider
            or provider.profile != READ_PROFILE
            or provider.unavailable_reasons != UNQUALIFIED_PREREQUISITES
            or provider.catalog != ()
            or authorization is None
            or authorization.attempt_record is None
            or package.generation != str(identity.store.operator_binding_digest)
            or package.configuration_digest != str(identity.configuration_digest)
        ):
            raise ValueError("comparison requires the pinned READ provider and its run permit")
        require_read_permit(
            bound, authorization, revision=identity.revision,
            operator_binding_digest=identity.store.operator_binding_digest, now=utc_now(),
        )
        journal = Path(authorization.journal)
        attempt = Path(authorization.attempt_record)
        for path in (journal, attempt):
            if path in paths:
                raise ValueError("comparison requires distinct canonical journal and attempt paths")
            paths.add(path)
        if authorization.authorization_id in permit_ids:
            raise ValueError("comparison requires unique run permit identities")
        permit_ids.add(authorization.authorization_id)
        revisions.add(identity.revision)
        descriptor = CapabilityDescriptor(
            capability_id=CAPABILITY, kind="executor", leased=True,
            revision=identity.revision, executor_profile=identity.profile,
        )
        registry = ComponentRegistry(store=InMemoryRegistryStore())
        registry.register(bound.definition, bound.implementation)
        manifest = admit_authored_graph(
            bound.graph, inputs=bound.inputs, snapshot=registry.snapshot(),
            catalog={CAPABILITY: descriptor}, capabilities={CAPABILITY: provider},
            root_grants=READ_GRANTS, limits=DEFAULT_ADMISSION_LIMITS,
        )
        prepared.append(_Prepared(
            bound, provider, descriptor, journal, attempt, manifest.manifest_hash,
        ))
    if len(revisions) != 1 or len({plan.manifest for plan in prepared}) != len(attempts):
        raise ValueError("comparison needs one provider revision and eight distinct manifests")
    return tuple(prepared)


def preflight_qualified_comparison(
    package: ComparisonPackage, providers: Sequence[CodexOperatorProvider],
) -> tuple[Digest, ...]:
    """Compile eight actual manifests without startup, acquisition or dispatch."""
    package = ComparisonPackage.model_validate_json(package.model_dump_json())
    return tuple(plan.manifest for plan in _prepare(package, providers))
