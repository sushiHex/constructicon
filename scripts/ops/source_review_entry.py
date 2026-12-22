"""Run one separately approved source review after the checked READ activation."""

import argparse
import asyncio
import os
import sys
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root), str(root / "src")]

from examples.change_review_commit import _derive
from scripts.ops import claude_read_commands as commands
from scripts.ops.claude_read_commands import bounded, parsed, require, snapshot
from scripts.ops.claude_read_session import json_bytes
from scripts.ops.claude_read_window import ReadWindow
from scripts.ops.m9_owner_approval import private_directory
from scripts.ops.m9_read_window import _retain
from scripts.ops.source_review_remote import RemoteWindow
from scripts.ops.source_review_window import selection

from constructicon.api.source_review_record import RECORD_LIMIT, SourceReviewRecord
from constructicon.core.native_operator import NativeOperatorStoreIdentityV1
from constructicon.substrate.executors.claude_host import ClaudeHostSession, read_grants


def activated(window):
    """Reuse the fixed READ prefix. Never advance into the fixture or mint phases."""
    phase, path = window._prefix()
    require(phase == "fixture" and not os.path.lexists(window.work / phase / "claim.json"))
    bindings = commands.Bindings.from_file(path)
    values = bindings.expanded()
    evidence = window.evidence
    commands.values_checked(values, "activate")
    commands.cleanup_gate(evidence, values)
    commands.qualification_gate(evidence, values, bindings.pins)
    qualification = parsed(snapshot(
        evidence, "qualification.json", values["QUAL_RAW_SHA256"], 4096,
    ))
    seal = NativeOperatorStoreIdentityV1.model_validate(
        parsed(snapshot(evidence, "published-sealed.json", values["SEALED_SHA256"], 8192))
    )
    require(str(seal.store_conformance_revision) ==
            str(seal.subscription_mode_adapter_revision) == values["Q"])
    name = "launch-verify.verification.json"
    commands.readback_receipt(evidence, values, "launch-verify", "verification", name)
    launch = parsed(bounded(evidence / name, 8192))
    require(launch["installed"] is True and launch["launch_config_sha256"] ==
            qualification["launch_config_sha256"] == bindings.pins["configuration_sha256"]
            and launch["runtime_digest"] == qualification["runtime_digest"])
    host = ClaudeHostSession(
        PurePosixPath("/var/lib/constructicon-m8-claude/launch-config.json"),
        launch["launch_config_sha256"], PurePosixPath("/var/lib/constructicon-m8-claude-stores"),
        "claude-subscription", PurePosixPath(values["AUTH"]) / "sealed.json",
        PurePosixPath(values["QUAL"]), PurePosixPath(values["ACQ"]),
    )
    remote = dict(target=window.target, alias=window.alias, host=host, identity=seal,
                  generation=int(values["GENERATION"]), boot=values["EXPECTED_BOOT"])
    grants = read_grants(SimpleNamespace(**qualification["facts"]["qualification"]))
    return remote, dict(controller=bindings.controller_commit, runtime=launch["runtime_digest"],
                        grants=grants, host_key_alias=window.alias)


def check_sources():
    for name in ("api/change_review_source", "core/control", "core/identity"):
        if b"\r" in (commands.ROOT / "src" / "constructicon" / (name + ".py")).read_bytes():
            raise ValueError("source-review-requires-lf")


def claim(window, record_sha256, captures, root, installation):
    # Compete for the very same exclusive successor as ReadWindow.advance.
    # There is deliberately no checked.json. Only cleanup may follow.
    directory = window.work / "fixture"
    directory.mkdir(mode=0o700, exist_ok=True)
    _retain(directory / "claim.json", json_bytes({
        "route": "change-review-source", "record_sha256": record_sha256,
        "captures": str(captures), "root": root, "installation": installation,
    }))


def dispatch_pin(remote, controller, record_sha256, root, installation):
    """Independently selected after controller verification, before any source transfer."""
    return commands.sha(json_bytes({
        "controller": controller, "installation": installation, "root": root,
        "boot": remote["boot"], "generation": remote["generation"],
        "record_sha256": record_sha256,
    }))


async def execute(window, *, repository, record_path, record_sha256, captures, root, installation,
                  dispatch_sha256):
    check_sources()
    private_directory(record_path.parent)
    private_directory(captures)
    record = SourceReviewRecord.from_bytes(bounded(record_path, RECORD_LIMIT))
    require(record.sha256 == record_sha256)
    pins = record.record
    remote, observed = activated(window)
    require(dispatch_pin(remote, observed["controller"], record_sha256, root, installation)
            == dispatch_sha256)
    subject, _ = _derive(repository, pins["before"], pins["after"], pins["path"], framing="v2")
    selected = selection(subject, **observed)
    require(all(pins[key] == value for key, value in selected.items()))
    boundary = RemoteWindow(**remote, root=root, installation=installation, captures=captures)

    def collect(delivery):
        _retain(captures / "delivery.json", json_bytes({
            "approval_id": delivery.approval_id, "window_id": delivery.window_id,
            "usage": delivery.usage.model_dump(mode="json"), "cost_usd": delivery.cost_usd,
            "reply": delivery.reply,
        }))

    claim(window, record_sha256, captures, root, installation)
    return await boundary.execute(
        subject, record_path.parent, record_path=record_path, record_sha256=record_sha256,
        selected=selected, controller=observed["controller"], collect=collect,
    )


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    for name in ("work", "repository", "record-path", "captures"):
        parser.add_argument("--" + name, required=True, type=Path)
    for name in ("record-sha256", "root", "installation", "dispatch-sha256"):
        parser.add_argument("--" + name, required=True)
    args = vars(parser.parse_args())
    try:
        work = args.pop("work")
        private_directory(work)
        window = ReadWindow.load(work)
        private_directory(window.evidence)
        run_id = asyncio.run(execute(window, **args))
    except Exception:
        sys.exit("source-review-incomplete: inspect private evidence and verify withdrawal")
    print(json_bytes({"run_id": str(run_id), "delivered": True}).decode(), end="")


if __name__ == "__main__":
    main()
