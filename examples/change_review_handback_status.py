"""Check a pinned operator handback report against a retained batch reply."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from constructicon.core.control import ChannelReplyResult, MeteringSummary
from constructicon.core.identity import Digest, parse_json_value
from constructicon.core.run import RunStatus

MAX_HANDBACK_BYTES = 65_536
_COUNTS = ("intent_only", "unavailable", "partial", "observed")


class _NativeWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    run_id: str = Field(pattern=r"^run-[0-9a-f]{32}$")
    accepted_read_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    approval_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    approval_slot: int | None
    summary_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    instruction_digest: Digest
    window: str = Field(pattern=r"^[0-9a-f]{32}$")
    metering: MeteringSummary


class _BatchRoot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    run_id: str
    status: RunStatus
    metering: MeteringSummary


class HandbackReport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1]
    file_id: str
    request_id: Digest
    binding_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reply_command: ChannelReplyResult
    wait_status: Literal["settled", "timed_out"]
    partial: bool
    batch_root: _BatchRoot
    native_window: _NativeWindow
    usage_relation: Literal["separate_not_attributed"]


def read_handback(path: Path, pin: str) -> HandbackReport:
    if re.fullmatch(r"[0-9a-f]{64}", pin) is None:
        raise ValueError("batch_handback_pin_invalid")
    try:
        if not path.is_file():
            raise ValueError("batch_handback_file_invalid")
        with path.open("rb") as stream:
            raw = stream.read(MAX_HANDBACK_BYTES + 1)
    except OSError as error:
        raise ValueError("batch_handback_file_invalid") from error
    if len(raw) > MAX_HANDBACK_BYTES:
        raise ValueError("batch_handback_file_invalid")
    if hashlib.sha256(raw).hexdigest() != pin:
        raise ValueError("batch_handback_pin_mismatch")
    try:
        encoded = raw.decode("utf-8")
        value = parse_json_value(encoded)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise ValueError("batch_handback_report_invalid")
        report = HandbackReport.model_validate_json(encoded)
    except (ValueError, RecursionError) as error:
        raise ValueError("batch_handback_report_invalid") from error
    metering = report.native_window.metering
    if (
        report.partial != (report.wait_status == "timed_out")
        or len({group.source for group in metering.groups}) != len(metering.groups)
        or sum(sum(getattr(group, name) for name in _COUNTS) for group in metering.groups)
        != metering.attempt_count
    ):
        raise ValueError("batch_handback_report_invalid")
    return report
