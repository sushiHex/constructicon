"""Boot and immutable-controller observations for a trusted source-review window."""

from __future__ import annotations

import os
import re
from pathlib import Path

from constructicon.core.errors import ContractViolation
from constructicon.substrate.executors.linux import runtime_digest
from constructicon.substrate.executors.operator_store import _open_trusted_directory

_BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
_CONTROLLER = Path("/opt/constructicon-m8-controller")
_BOOT = re.compile(rb"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\n")
_INSTALLATION = re.compile(r"sha256:[0-9a-f]{64}")


def require_source_review_observation(*, expected_boot: str, expected_installation: str) -> None:
    """Compare host observations to pins from the trusted supervisor.

    The controller is invoked with the installed tree on the isolated Python
    search path. The digest uses the controller plan's inventory of paths,
    modes, and contents, including the installed wheels.
    """
    if Path(__file__) != _CONTROLLER / "constructicon/api/source_review_observation.py":
        raise ValueError("source-review-observation-controller")
    _observe(expected_boot, expected_installation)


def require_source_review_host(*, expected_boot: str, expected_installation: str) -> None:
    """The trusted supervisor must inspect the controller from its own installation."""
    if Path(__file__).resolve().is_relative_to(_CONTROLLER.resolve()):
        raise ValueError("source-review-observation-origin")
    _observe(expected_boot, expected_installation)


def _observe(expected_boot: str, expected_installation: str) -> None:
    try:
        with _BOOT_ID.open("rb") as stream:
            observed_boot = stream.read(38)
    except OSError:
        raise ValueError("source-review-observation-boot") from None
    if not _BOOT.fullmatch(observed_boot) or observed_boot[:-1].decode("ascii") != expected_boot:
        raise ValueError("source-review-observation-boot")

    if not _INSTALLATION.fullmatch(expected_installation):
        raise ValueError("source-review-observation-controller")
    try:
        directory = _open_trusted_directory(_CONTROLLER)
        try:
            observed_installation = runtime_digest(_CONTROLLER)
        finally:
            os.close(directory)
    except (OSError, ValueError, ContractViolation):
        raise ValueError("source-review-observation-controller") from None
    if str(observed_installation) != expected_installation:
        raise ValueError("source-review-observation-controller")
