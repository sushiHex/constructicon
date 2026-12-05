"""Credential-free composition of the comparison ledger and native READ controller."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Sequence
from pathlib import Path

from constructicon.api._m9.comparison_entry import _prepare
from constructicon.api._m9.comparison_journal import execute_qualified_attempt as _execute
from constructicon.api._m9.comparison_protocol import (
    AttemptEvidence,
    AttemptSpec,
    ComparisonPackage,
)
from constructicon.api._m9.comparison_run import ComparisonReport, run_comparison
from constructicon.core.identity import Digest
from constructicon.substrate._lifetime import finish_owned
from constructicon.substrate.executors.codex import CodexOperatorProvider
from tests.substrate.test_codex_adapter import ScriptedLauncher


async def run_qualified_comparison(
    directory: Path, package: ComparisonPackage, providers: Sequence[CodexOperatorProvider],
    *, expected_manifests: Sequence[Digest],
) -> ComparisonReport:
    """Exercise per-run READ permits through the credential-free wire peer."""
    if any(type(provider.launcher) is not ScriptedLauncher or provider.egress is not None
           for provider in providers):
        raise ValueError("comparison rehearsal requires the scripted native byte peer")
    package = ComparisonPackage.model_validate_json(package.model_dump_json())
    plans = _prepare(package, providers)
    if tuple(plan.manifest for plan in plans) != tuple(expected_manifests):
        raise ValueError("comparison manifests differ from the frozen preflight")
    occupied = (directory / "comparison.sqlite3").resolve()
    for plan in plans:
        for path in (plan.journal, plan.attempt_record):
            if path == occupied or os.path.lexists(path) or not path.parent.is_dir():
                raise FileExistsError("comparison requires fresh attempt custody")

    active: asyncio.Task[AttemptEvidence] | None = None

    async def dispatch(spec: AttemptSpec) -> AttemptEvidence:
        nonlocal active
        active = asyncio.current_task()
        try:
            return await _execute(plans[spec.index - 1], spec)
        except Exception:
            logging.getLogger(__name__).exception("test-only dispatch failed")
            raise

    try:
        return await run_comparison(directory, package, dispatch)
    finally:
        # The generic ledger rejects late evidence immediately. Join its
        # cancelled dispatch before returning control of this provider.
        if active is not None and not active.done():
            await finish_owned(asyncio.create_task(asyncio.wait((active,))))
