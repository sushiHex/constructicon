"""Installed source-review phases for a trusted supervisor. Dispatch remains fenced."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path

from constructicon.api import change_review_source as source
from constructicon.api import source_review_guest as guest
from constructicon.api.change_review_source import SourceReviewInput, SourceReviewReply
from constructicon.api.claude_qualification import CAPABILITY, fixed_grants
from constructicon.api.source_review_assembly import assemble_source_review
from constructicon.api.source_review_observation import require_source_review_observation
from constructicon.core.errors import ContractViolation
from constructicon.core.grants import EffectiveGrants
from constructicon.core.manifest import source_graph_hash_for
from constructicon.core.qualification import QualificationAuthorization
from constructicon.core.run import RunStatus
from constructicon.substrate.executors.claude_host import ClaudeHostSession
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


def observed_pins(route: guest.SourceQualification) -> dict[str, object]:
    return review_pins(
        route.request, fixed_grants(route.provider), str(route.provider.launcher.expected_runtime),
    )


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
        return observed_pins(route) | {"provider_revision": str(route.provider.identity.revision)}

    async def run(
        self, window_id: str, request: SourceReviewInput, permit: QualificationAuthorization,
        *, revision: str, approval_id: str, expires_at: datetime,
    ) -> SourceReviewReply:
        """Reassemble independently and check the supervisor-supplied permit."""
        custody = SourceReviewCustody.recover(self.parent, window_id)
        try:
            route = self._observe(window_id, request)
            if str(route.provider.identity.revision) != revision or permit.revision != revision:
                raise ContractViolation("source review revision changed")
        except BaseException:
            guest.withdraw_source(custody)
            raise
        return await guest.run_qualified(
            route, permit, approval_id=approval_id, expires_at=expires_at,
        )

    async def recover(self, window_id: str, request: SourceReviewInput) -> RunStatus:
        self._check()
        return await guest.recover_source_review(
            request, self.parent, window_id, assemble=partial(assemble_source_review, self.host),
        )
