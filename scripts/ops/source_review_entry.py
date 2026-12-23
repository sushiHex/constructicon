"""Run one separately approved source review after the checked READ activation."""

import argparse
import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta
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
from scripts.ops.m9_owner_approval import StandingApproval, private_directory
from scripts.ops.m9_read_window import _retain
from scripts.ops.source_review_remote import RemoteWindow
from scripts.ops.source_review_window import _check, reissue, selection

from constructicon.api.source_review_record import RECORD_LIMIT, SourceReviewRecord
from constructicon.core.native_operator import NativeOperatorStoreIdentityV1
from constructicon.substrate.executors.claude_host import ClaudeHostSession, read_grants


def activated(window, *, claimed=False):
    """Reuse the fixed READ prefix. Never advance into the fixture or mint phases."""
    phase, path = window._prefix()
    require(phase == "fixture"
            and os.path.lexists(window.work / phase / "claim.json") is claimed)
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


# The closed codes of _check. No other exception text leaves checked_inputs.
STANDING = frozenset({"park-requested", *("approval-" + name for name in (
    "expired", "revoked", "suspended", "exhausted"))})


class InputsRefused(commands.Refused):
    """One constant reason, before the source claim. It never holds a private value."""


def checked_inputs(*, repository, record_path, record_sha256, captures, work=None):
    """Judge the operator's own inputs. Read only: no guest contact, claim or file.

    The live entry runs this before it reads the activation. ``--check-only`` runs
    exactly this, before a VM exists. A pass reserves nothing.
    """
    custody, window = record_path.parent, None
    reason = "source-review-requires-lf"
    try:
        check_sources()
        if work is not None:
            reason = "work-unsafe-custody"
            private_directory(work)
            reason = "work-not-loaded"
            window = ReadWindow.load(work)
            reason = "evidence-unsafe-custody"
            private_directory(window.evidence)
        reason = "record-folder-unsafe-custody"
        private_directory(custody)
        reason = "captures-unsafe-custody"
        private_directory(captures)
        reason = "captures-not-empty"
        require(not any(captures.iterdir()))
        reason = "repository-not-absolute"
        require(repository.is_absolute())
        reason = "record-invalid"
        record = SourceReviewRecord.from_bytes(bounded(record_path, RECORD_LIMIT))
        reason = "record-digest"
        require(record.sha256 == record_sha256)
        reason = "approval-active"
        require(not os.path.lexists(custody / "active"))
        reason = "approval-standing"
        pins = record.record
        _check(StandingApproval(record.raw, record.sha256, pins, record.not_after, record_path),
               custody)
        # The permit law needs this reserve too, but only after the source claim.
        reason = "approval-ends-too-soon"
        reserve = timedelta(seconds=pins["grants"]["timeout_s"])
        require(datetime.now(UTC) < record.not_after - reserve)
        reason = "subject-not-derived"
        subject, _ = _derive(repository, pins["before"], pins["after"], pins["path"], framing="v2")
        reason = "subject-differs-from-record"
        require(reissue(subject, record) == record.raw)
    except Exception as error:
        raise InputsRefused(str(error) if str(error) in STANDING else reason) from None
    return window, record, subject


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


async def execute(*, work, repository, record_path, record_sha256, captures, root, installation,
                  dispatch_sha256):
    window, record, subject = checked_inputs(
        work=work, repository=repository, record_path=record_path,
        record_sha256=record_sha256, captures=captures,
    )
    remote, observed = activated(window)
    require(dispatch_pin(remote, observed["controller"], record_sha256, root, installation)
            == dispatch_sha256)
    selected = selection(subject, **observed)
    require(all(record.record[key] == value for key, value in selected.items()))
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


def cleanup(*, work, captures):
    """After operator loss: remove the permit, close the window and withdraw the store.

    The claim and the lost captures supply every input. It never dispatches, and may
    run again with fresh captures. The caller first makes sure that the entry is dead.
    """
    private_directory(work)
    window = ReadWindow.load(work)
    private_directory(window.evidence)
    remote, _ = activated(window, claimed=True)
    lost = parsed(bounded(work / "fixture" / "claim.json", 16384))
    require(lost["route"] == "change-review-source")
    private_directory(Path(lost["captures"]))
    boundary = RemoteWindow(**remote, root=lost["root"], installation=lost["installation"],
                            captures=captures)

    def retained(name):
        # Damaged text still reaches cleanup, which withdraws before it refuses.
        path = Path(lost["captures"]) / name
        return path.read_text("ascii", "replace") if os.path.lexists(path) else None

    boundary.cleanup(retained("window"), retained("permit-sha256"))
    return {"cleaned_up": True, "dispatch_unresolved": boundary.dispatch_unresolved}


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-only", action="store_true",
                      help="judge the inputs that exist before activation, then stop")
    mode.add_argument("--cleanup", action="store_true",
                      help="after operator loss, clean up the claimed window, then stop")
    for name in ("repository", "record-path", "captures", "work"):
        parser.add_argument("--" + name, type=Path)
    for name in ("record-sha256", "root", "installation", "dispatch-sha256"):
        parser.add_argument("--" + name)
    args = vars(parser.parse_args())
    check_only, clean = args.pop("check_only"), args.pop("cleanup")
    needed, optional = tuple(args), ()
    if check_only:
        needed = ("repository", "record_path", "captures", "record_sha256")
        optional = ("work",)
    elif clean:
        needed = ("captures", "work")
    flags = {name: "--" + name.replace("_", "-") for name in args}
    if absent := [flags[name] for name in needed if args[name] is None]:
        parser.error("the following arguments are required: " + ", ".join(absent))
    given = {name: value for name, value in args.items() if value is not None}
    if unused := [flags[name] for name in given if name not in (*needed, *optional)]:
        parser.error("this mode does not judge or use: " + ", ".join(unused))
    try:
        if check_only:
            window, _, _ = checked_inputs(**given)
            result = {"inputs_checked": True, "work_checked": window is not None}
        elif clean:
            result = cleanup(**given)
        else:
            run_id = asyncio.run(execute(**given))
            result = {"run_id": str(run_id), "delivered": True}
    except InputsRefused as refusal:
        sys.exit(f"source-review-refused-before-source-claim: {refusal}; "
                 "an activated store still needs its withdrawal")
    except Exception:
        sys.exit("source-review-incomplete: inspect private evidence and verify withdrawal")
    print(json_bytes(result).decode(), end="")


if __name__ == "__main__":
    main()
