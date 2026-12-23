"""The system object — injection root and one agent-shaped control surface.

Every later skin (MCP first, CLI, HTTP) wraps this object one-to-one and adds
no new concepts. M5 makes the existing machine discoverable and authorable:
SDK bundles and raw Graph JSON converge on the same strict parser, typed
admission boundary, validator, and sealed manifest.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from constructicon.api._metered_native import MeteredNativeOperator, is_metered_route
from constructicon.api.introspection import (
    build_component_description,
    build_system_description,
)
from constructicon.core.address import RunId
from constructicon.core.admission import (
    AdmissionAccepted,
    AdmissionCode,
    AdmissionFault,
    AdmissionRejected,
    AdmissionResult,
)
from constructicon.core.channel import CHANNEL_SEND_EFFECT, Channel
from constructicon.core.component import ComponentDef, PromotionRecord
from constructicon.core.control import ResolutionLock, RunOrigin
from constructicon.core.effect import EffectAdapter
from constructicon.core.errors import AdmissionError, ContractViolation
from constructicon.core.executor import ExecutorProvider
from constructicon.core.grants import EffectiveGrants, ModelSelection, Posture
from constructicon.core.graph import Graph, parse_graph_json
from constructicon.core.identity import (
    Digest,
    canonical_json,
    digest,
    json_value,
    parse_json_value,
)
from constructicon.core.introspection import (
    AdmissionLimits,
    ComponentDescription,
    SystemDescription,
)
from constructicon.core.journal import Journal, JournalBackedChannel
from constructicon.core.manifest import ExecutionManifest
from constructicon.core.native_operator import offered_postures
from constructicon.core.registry import RegistryStore
from constructicon.core.run import AttemptCause, RunState, RunStatus
from constructicon.runtime.authoring import admit_authored_graph
from constructicon.runtime.context import NodeImpl
from constructicon.runtime.registry import (
    CapabilityDescriptor,
    ComponentRegistry,
    InMemoryRegistryStore,
)
from constructicon.runtime.walker import (
    DEFAULT_HEARTBEAT_INTERVAL_S,
    DEFAULT_LEASE_TTL_S,
    RunResult,
    Walker,
)
from constructicon.sdk.types import DefinitionBundle
from constructicon.substrate.effects.channel import ChannelSendEffect
from constructicon.substrate.effects.git import MergeVerifiedEffect
from constructicon.substrate.gates.contained import ContainedGateRunner
from constructicon.substrate.gates.runner import BoundGateRunner, CheckSpec, GateRunner
from constructicon.substrate.git.authority import GitAuthority, GitWorkspaceCapability
from constructicon.substrate.journal.projection import ProjectionResult, project_run
from constructicon.substrate.journal.sqlite import SqliteJournal

DEFAULT_ROOT_GRANTS = EffectiveGrants(
    posture=Posture.READ,
    model_selection=ModelSelection(kind="backend_default"),
    effort=None,
    allowed_tools=(),
    env_allowlist=(),
    network="none",
    timeout_s=600,
)
DEFAULT_ADMISSION_LIMITS = AdmissionLimits()


@dataclass(frozen=True)
class GitWorld:
    """One assembled git authority: splice these into ``Constructicon``."""

    authority: GitAuthority
    workspace: GitWorkspaceCapability
    gates: GateRunner
    capabilities: dict[str, object]
    catalog: dict[str, CapabilityDescriptor]
    effects: dict[str, EffectAdapter]


def git_world(
    *,
    journal: Journal,
    repo_path: Path | str,
    workspaces_root: Path | str,
    target_ref: str = "refs/heads/main",
    checks: tuple[CheckSpec, ...] | None = None,
    changes_must_run: bool = False,
) -> GitWorld:
    authority = GitAuthority(repo_path, workspaces_root)
    workspace = GitWorkspaceCapability(authority, target_ref=target_ref)
    gates = GateRunner(
        journal=journal,
        authority=authority,
        target_ref=target_ref,
        checks=checks,
        changes_must_run=changes_must_run,
    )
    capabilities: dict[str, object] = {
        "git-workspace": workspace,
        "git-gates": gates,
    }
    catalog = {
        "git-workspace": CapabilityDescriptor(
            capability_id="git-workspace",
            kind="workspace",
            revision="1",
            leased=True,
            requires_posture=Posture.WRITE,
        ),
        "git-gates": CapabilityDescriptor(
            capability_id="git-gates",
            kind="gates",
            revision=str(gates.check_set_hash)[:19],
            leased=True,
        ),
    }
    effects: dict[str, EffectAdapter] = {
        "merge_verified": MergeVerifiedEffect(
            journal=journal,
            authority=authority,
        )
    }
    return GitWorld(
        authority=authority,
        workspace=workspace,
        gates=gates,
        capabilities=capabilities,
        catalog=catalog,
        effects=effects,
    )


class Constructicon:
    def __init__(
        self,
        *,
        journal: Journal,
        store: RegistryStore | None = None,
        capabilities: Mapping[str, object] | None = None,
        catalog: Mapping[str, CapabilityDescriptor] | None = None,
        effects: Mapping[str, EffectAdapter] | None = None,
        root_grants: EffectiveGrants = DEFAULT_ROOT_GRANTS,
        admission_limits: AdmissionLimits = DEFAULT_ADMISSION_LIMITS,
        owner_id: str | None = None,
        lease_ttl_s: float = DEFAULT_LEASE_TTL_S,
        heartbeat_interval_s: float = DEFAULT_HEARTBEAT_INTERVAL_S,
    ) -> None:
        self._journal = journal
        if store is None:
            store = journal if isinstance(journal, RegistryStore) else InMemoryRegistryStore()
        self._registry = ComponentRegistry(store=store)
        self.owner_id = owner_id or f"worker-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self._capabilities = dict(capabilities or {})
        self._catalog = dict(catalog or {})
        # A new WRITE process provider cannot lend safety claims to the old
        # host-executed capture/check pipeline. Check the actual resources too:
        # changing a descriptor label does not contain its implementation.
        if any(
            isinstance(resource, ExecutorProvider)
            and Posture.WRITE in offered_postures(resource.identity.profile)
            for resource in self._capabilities.values()
        ) and (
            any(isinstance(resource, (GitWorkspaceCapability, GateRunner, BoundGateRunner))
                for resource in self._capabilities.values())
            or any(descriptor.kind in {"workspace", "gates"}
                   for descriptor in self._catalog.values())
        ):
            raise ValueError(
                "WRITE process providers require contained workspace and gate bindings",
            )
        for capability_id in sorted(self._capabilities.keys() | self._catalog.keys()):
            descriptor = self._catalog.get(capability_id)
            resource = self._capabilities.get(capability_id)
            if isinstance(resource, ContainedGateRunner) and (
                    descriptor is None or descriptor.kind != resource.kind
                    or not descriptor.leased or descriptor.revision != resource.revision
                    or not resource.is_assembled_from(journal)
            ):
                raise ValueError("contained gates require their exact descriptor and journal")
            if isinstance(resource, ContainedGateRunner) and (
                merge := (effects or {}).get("merge_verified")
            ) is not None and (
                not isinstance(merge, MergeVerifiedEffect)
                or not merge.is_assembled_from(journal, resource.authority)
            ):
                raise ValueError(
                    "contained gates and merge effect require the same authority/journal",
                )
            if (
                descriptor is not None and descriptor.kind == "gates.contained"
                and isinstance(resource, (GateRunner, BoundGateRunner))
            ):
                raise ValueError("legacy gates cannot be relabeled as contained")
            if descriptor is None:
                continue
            if descriptor.capability_id != capability_id:
                raise ValueError(
                    f"catalog key {capability_id!r} differs from its descriptor identity "
                    f"{descriptor.capability_id!r}"
                )
            capability = self._capabilities.get(capability_id)
            executor_incoherence = descriptor.executor_incoherence(capability)
            if executor_incoherence is not None:
                raise ValueError(
                    f"capability {capability_id!r} is incoherent with assembly: "
                    f"{executor_incoherence}"
                )
            if capability_id not in self._capabilities and descriptor.channel_profile is None:
                # Non-channel descriptors retain their existing optional/lazy
                # assembly semantics. A sealed channel, by contrast, must have
                # the exact live transport recovery will use.
                continue
            incoherence = descriptor.channel_incoherence(capability)
            if incoherence is not None:
                raise ValueError(
                    f"capability {capability_id!r} is incoherent with assembly: {incoherence}"
                )
            if descriptor.channel_profile is not None and (
                descriptor.channel_profile.durability == "sqlite_wal"
                and (
                    not isinstance(capability, JournalBackedChannel)
                    or not capability.is_assembled_from(journal)
                )
            ):
                raise ValueError(
                    f"capability {capability_id!r} is incoherent with assembly: "
                    "a sqlite_wal channel must use the exact Constructicon journal "
                    "and prove that assembly"
                )
        self._root_grants = root_grants
        self._admission_limits = admission_limits
        assembled_channels = {
            (capability_id, descriptor.revision): capability
            for capability_id, descriptor in self._catalog.items()
            if descriptor.channel_profile is not None
            and isinstance(
                (capability := self._capabilities.get(capability_id)),
                Channel,
            )
        }
        assembled_effects = dict(effects or {})
        channel_send = assembled_effects.get(CHANNEL_SEND_EFFECT)
        if channel_send is None and assembled_channels:
            assembled_effects[CHANNEL_SEND_EFFECT] = ChannelSendEffect(
                journal=journal,
                catalog=assembled_channels,
            )
        elif channel_send is not None and (
            not isinstance(channel_send, ChannelSendEffect)
            or not channel_send.is_assembled_from(journal, assembled_channels)
        ):
            raise ValueError(
                "channel_send must use the exact Constructicon journal and exact channel "
                "transports assembled as capabilities"
            )
        execution_capabilities = dict(self._capabilities)
        if isinstance(journal, SqliteJournal):
            for capability_id, resource in self._capabilities.items():
                if capability_id in self._catalog and is_metered_route(resource):
                    execution_capabilities[capability_id] = MeteredNativeOperator(journal, resource)
        self._walker = Walker(
            registry=self._registry,
            journal=journal,
            capabilities=execution_capabilities,
            catalog=self._catalog,
            effects=assembled_effects,
            owner_id=self.owner_id,
            lease_ttl_s=lease_ttl_s,
            heartbeat_interval_s=heartbeat_interval_s,
        )

    # -- definitions ---------------------------------------------------------

    def _register(
        self,
        definition: ComponentDef | DefinitionBundle,
        impl: NodeImpl | None = None,
    ) -> Digest:
        if isinstance(definition, DefinitionBundle):
            if impl is not None:
                raise TypeError(
                    "register(bundle) already carries its implementation; do not "
                    "supply a second impl"
                )
            impl = definition.implementation
            definition = definition.definition
        return self._registry.register(definition, impl)

    def _promote_version(
        self,
        *,
        component: str,
        version: Digest,
        attestation_id: str,
        actor: str,
        source_run: RunId | None = None,
    ) -> PromotionRecord:
        return self._registry.promote(
            component=component,
            version=version,
            attestation_id=attestation_id,
            actor=actor,
            journal=self._journal,
            source_run=source_run,
        )

    def _promote_initial(
        self,
        *,
        component: str,
        version: Digest,
        actor: str = "bootstrap",
    ) -> PromotionRecord | None:
        return self._registry.promote_initial(
            component=component,
            version=version,
            journal=self._journal,
            actor=actor,
        )

    def _rollback_version(
        self,
        *,
        component: str,
        actor: str,
        expected_stable: Digest | None = None,
    ) -> PromotionRecord:
        return self._registry.rollback(
            component=component,
            journal=self._journal,
            actor=actor,
            expected_stable=expected_stable,
        )

    # -- admission and runs ---------------------------------------------------

    def validate(
        self,
        graph: Graph,
        inputs: dict[str, Any],
        *,
        resolution_lock: ResolutionLock | None = None,
    ) -> ExecutionManifest:
        return admit_authored_graph(
            graph,
            snapshot=self._registry.snapshot(),
            catalog=self._catalog,
            capabilities=self._capabilities,
            root_grants=self._root_grants,
            inputs=inputs,
            limits=self._admission_limits,
            resolution_lock=resolution_lock,
        )

    def admit_graph(
        self,
        proposal: Graph | Mapping[str, Any] | str,
        inputs: Mapping[str, Any],
    ) -> AdmissionResult:
        """Parse and admit architect-authored Graph JSON without auto-repair."""

        try:
            normalized_inputs = json_value(dict(inputs))
        except (TypeError, ValueError) as exc:
            return AdmissionRejected(
                faults=(
                    AdmissionFault(
                        code=AdmissionCode.GRAPH_INPUT_INVALID,
                        message=f"graph inputs are not canonical JSON: {exc}",
                        repair=(
                            "submit a JSON object whose keys match declared graph "
                            "inputs and whose values are JSON-compatible"
                        ),
                    ),
                )
            )
        if not isinstance(normalized_inputs, dict):
            return AdmissionRejected(
                faults=(
                    AdmissionFault(
                        code=AdmissionCode.GRAPH_INPUT_INVALID,
                        message="graph inputs must be a JSON object keyed by port name",
                        repair="submit an object whose keys match declared graph inputs",
                    ),
                )
            )

        graph: Graph | None = None
        proposal_digest: Digest | None = None
        try:
            if isinstance(proposal, Graph):
                graph = proposal
                proposal_digest = digest(
                    "graph-proposal",
                    1,
                    graph.model_dump(mode="json"),
                )
            elif isinstance(proposal, str):
                size = len(proposal.encode("utf-8"))
                if size > self._admission_limits.max_proposal_bytes:
                    return self._proposal_too_large(size)
                parsed_proposal = parse_json_value(proposal)
                proposal_digest = digest("graph-proposal", 1, parsed_proposal)
                graph = parse_graph_json(proposal)
            else:
                normalized_proposal = json_value(dict(proposal))
                rendered = canonical_json(normalized_proposal)
                size = len(rendered.encode("utf-8"))
                if size > self._admission_limits.max_proposal_bytes:
                    return self._proposal_too_large(size)
                proposal_digest = digest("graph-proposal", 1, normalized_proposal)
                graph = Graph.model_validate(normalized_proposal)
        except ValidationError as exc:
            return AdmissionRejected(
                proposal_digest=proposal_digest,
                graph=None,
                faults=self._validation_faults(exc),
            )
        except (TypeError, ValueError) as exc:
            return AdmissionRejected(
                proposal_digest=proposal_digest,
                graph=None,
                faults=(
                    AdmissionFault(
                        code=AdmissionCode.GRAPH_SCHEMA_INVALID_VALUE,
                        message=f"graph proposal is not canonical JSON: {exc}",
                        repair="submit a JSON object matching the published Graph schema",
                    ),
                ),
            )

        assert graph is not None and proposal_digest is not None
        try:
            manifest = self.validate(graph, normalized_inputs)
        except AdmissionError as exc:
            return AdmissionRejected(
                proposal_digest=proposal_digest,
                graph=graph,
                faults=exc.faults,
            )
        return AdmissionAccepted(
            proposal_digest=proposal_digest,
            graph=graph,
            manifest=manifest,
        )

    def _prepare_run(
        self,
        manifest: ExecutionManifest,
        *,
        run_id: RunId,
        inputs: dict[str, Any],
        origin: RunOrigin | None = None,
    ) -> None:
        self._walker.prepare(manifest, run_id=run_id, inputs=inputs, origin=origin)

    async def _recover_cancelled_attempt(self, run_id: RunId, *, expected_event_seq: int) -> None:
        """Finish a recorded cancellation without starting general host recovery."""
        if not self._journal.cancel_requested(run_id):
            raise ContractViolation("run cancellation was not recorded")
        await self._run_prepared(
            run_id, cancellation="abandon", expected_event_seq=expected_event_seq,
            expected_statuses=frozenset({RunStatus.RUNNING}),
        )

    async def _run_prepared(
        self,
        run_id: RunId,
        *,
        cancellation: Literal["cancel", "abandon"] = "cancel",
        expected_event_seq: int | None = None,
        expected_statuses: frozenset[RunStatus] | None = None,
        cause: AttemptCause | None = None,
    ) -> RunResult:
        return await self._walker.run_prepared(
            run_id,
            cancellation=cancellation,
            expected_event_seq=expected_event_seq,
            expected_statuses=expected_statuses,
            cause=cause,
        )

    async def _start_direct(
        self,
        graph: Graph,
        inputs: dict[str, Any],
        *,
        run_id: RunId | None = None,
    ) -> RunResult:
        manifest = self.validate(graph, inputs)
        return await self._walker.start(
            manifest,
            run_id=run_id or RunId(f"run-{uuid.uuid4().hex}"),
            inputs=inputs,
        )

    async def _resume_direct(self, run_id: RunId) -> RunResult:
        return await self._walker.resume(run_id)

    async def _reproduce_direct(
        self,
        source_run_id: RunId,
        *,
        new_run_id: RunId | None = None,
    ) -> RunResult:
        return await self._walker.reproduce(
            source_run_id,
            new_run_id=new_run_id or RunId(f"run-{uuid.uuid4().hex}"),
        )

    def manifest_for_run(self, run_id: RunId) -> ExecutionManifest:
        return self._walker.load_manifest(run_id)

    def inputs_for_run(self, run_id: RunId) -> dict[str, Any]:
        inputs = self._journal.run_inputs(run_id)
        if inputs is None:
            raise ContractViolation(f"run {run_id!r} has no recorded inputs")
        return inputs

    def materialize_run(self, run_id: RunId) -> dict[str, Any]:
        return self._walker.materialize_run(run_id)

    def _request_cancel(self, run_id: RunId) -> None:
        self._journal.request_cancel(run_id)

    def run_state(self, run_id: RunId) -> RunState | None:
        return self._journal.run_state(run_id)

    def project_run(self, run_id: RunId, out_dir: Path) -> ProjectionResult:
        if not isinstance(self._journal, SqliteJournal):
            raise ContractViolation(
                "projections regenerate from the SQLite journal; this system "
                f"was assembled with {type(self._journal).__name__}"
            )
        return project_run(self._journal, run_id, out_dir)

    # -- introspection --------------------------------------------------------

    @property
    def admission_limits(self) -> AdmissionLimits:
        """The same immutable bounds used by admission and its control projections."""
        return self._admission_limits

    def describe(
        self,
        *,
        component_names: Sequence[str] | None = None,
        limit: int = 100,
    ) -> SystemDescription:
        snapshot = self._registry.snapshot()
        return build_system_description(
            registry=self._registry,
            snapshot=snapshot,
            catalog=self._catalog,
            unavailability={
                capability_id: (
                    descriptor.executor_unavailability(self._capabilities[capability_id])
                    if capability_id in self._capabilities
                    else descriptor.executor_unavailability(None)
                    or ("no capability is assembled",)
                )
                for capability_id, descriptor in self._catalog.items()
            },
            root_grants=self._root_grants,
            limits=self._admission_limits,
            component_names=component_names,
            limit=limit,
        )

    def describe_component(
        self,
        name: str,
        *,
        version: Digest | None = None,
    ) -> ComponentDescription:
        snapshot = self._registry.snapshot()
        return build_component_description(
            registry=self._registry,
            snapshot=snapshot,
            name=name,
            version=version,
        )

    def rdeps(self, name: str) -> list[str]:
        return self._registry.rdeps(name)

    def _proposal_too_large(self, observed: int) -> AdmissionRejected:
        return AdmissionRejected(
            faults=(
                AdmissionFault(
                    code=AdmissionCode.GRAPH_PROPOSAL_LIMIT_EXCEEDED,
                    message=(
                        f"graph proposal is {observed} bytes; limit is "
                        f"{self._admission_limits.max_proposal_bytes}"
                    ),
                    repair="submit a smaller graph or reference registered composites",
                    details={
                        "observed": observed,
                        "limit": self._admission_limits.max_proposal_bytes,
                    },
                ),
            )
        )

    def _validation_faults(self, exc: ValidationError) -> tuple[AdmissionFault, ...]:
        faults: list[AdmissionFault] = []
        for error in exc.errors(include_input=False, include_url=False):
            error_type = str(error.get("type", "value_error"))
            code = (
                AdmissionCode.GRAPH_SCHEMA_INVALID_JSON
                if error_type == "json_invalid"
                else AdmissionCode.GRAPH_SCHEMA_INVALID_VALUE
            )
            path = tuple(item for item in error.get("loc", ()) if isinstance(item, (str, int)))
            faults.append(
                AdmissionFault(
                    code=code,
                    message=str(error.get("msg", "Graph schema validation failed")),
                    path=path,
                    repair=("change the value at this path to match the published Graph schema"),
                    details={"error_type": error_type},
                )
            )
        ordered = sorted(
            faults,
            key=lambda fault: (
                tuple(str(item) for item in fault.path),
                fault.code.value,
                fault.message,
            ),
        )
        return tuple(ordered[: self._admission_limits.max_faults])
