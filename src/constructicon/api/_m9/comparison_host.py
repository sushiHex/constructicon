"""Guest entry for one owner-selected M9 paired diagnostic window."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import stat
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from constructicon.api._m9.comparison_protocol import Exam, output_sha256
from constructicon.api._m9.comparison_supervisor import (
    LIMIT,
    _check_selection,
    _permit_bytes,
    _read_protected,
    custody_path,
    parse_selection,
    prepare_selection,
    run_supervised,
)
from constructicon.core.envelope import utc_now
from constructicon.core.errors import ContractViolation
from constructicon.substrate.executors.codex_host import HostSession
from constructicon.substrate.executors.operator_store import _open_trusted_directory
from constructicon.substrate.executors.qualification import MAX_AUTHORIZATION_BYTES

_INSTALLATION = "/opt/constructicon-m8-controller"
_SERVICE = "m8-service"
_EXECUTE = (
    "import sys; sys.path.insert(0, '/opt/constructicon-m8-controller'); "
    "from constructicon.api._m9.comparison_host import main; "
    "raise SystemExit(main(sys.argv[1:]))"
)


def _retain(parent: int, name: str, raw: bytes, mode: int, gid: int) -> None:
    if sys.platform != "linux":
        raise ValueError("comparison custody requires the Linux host")
    fd = os.open(
        name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=parent,
    )
    with os.fdopen(fd, "wb") as output:
        info = os.fstat(output.fileno())
        if info.st_gid != gid:
            os.fchown(output.fileno(), -1, gid)
        os.fchmod(output.fileno(), mode)
        output.write(raw)
        output.flush()
        os.fsync(output.fileno())
    os.fsync(parent)


def _candidate_file(directory: Path, name: str, limit: int) -> bytes:
    if sys.platform != "linux":
        raise ValueError("comparison preparation requires the Linux host")
    fd = os.open(directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("comparison candidate requires regular files")
        raw = stream.read(limit + 1)
    if not 0 < len(raw) <= limit:
        raise ValueError("comparison candidate exceeds bounds")
    return raw


def _mint(host: HostSession, options: argparse.Namespace) -> dict[str, object]:
    if sys.platform != "linux":
        raise ValueError("comparison preparation requires the Linux host")
    raw = _candidate_file(options.exam.parent, options.exam.name, LIMIT)
    exam = Exam.model_validate_json(raw)
    if exam.canonical_bytes != raw or exam.digest != options.exam_digest:
        raise ValueError("comparison exam differs from the independent frozen digest")
    selection, permits = prepare_selection(
        exam, host, options.window_id, options.not_after, options.subscription_acceptance,
    )
    options.out.mkdir(mode=0o700)
    directory = os.open(options.out, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        _retain(directory, "selection.json", selection.canonical_bytes, 0o600, os.getegid())
        for index, permit in enumerate(permits, 1):
            _retain(
                directory, f"permit-{index:02}.json", _permit_bytes(permit), 0o600, os.getegid(),
            )
    finally:
        os.close(directory)
    return {"status": "candidate-only", "selection_digest": selection.digest,
            "exam_digest": exam.digest, "manifests": selection.manifests}


def _service_argv(host: HostSession, window_id: str, expected: str) -> list[str]:
    return [
        "/usr/bin/sudo", "-n", "-u", _SERVICE, "/usr/bin/env", "-i",
        "PATH=/usr/bin:/bin", "HOME=/home/m8-service", "LANG=C.UTF-8",
        "/usr/bin/python3", "-I", "-S", "-B", "-c", _EXECUTE, "run-placed",
        "--session", str(host.session), "--store-key", host.store_key,
        "--sealed", str(host.sealed), "--qualification", str(host.qualification),
        "--state", str(host.state), "--window-id", window_id, "--selection-digest", expected,
    ]


def _place_run(host: HostSession, options: argparse.Namespace) -> dict[str, object]:
    if sys.platform != "linux":
        raise ValueError("comparison placement requires the Linux host")
    import grp

    # Root is the same trusted operator that owns window custody. This step
    # consumes exactly the candidate digest chosen for this boot and closure.
    custody = custody_path(host, options.window_id)
    expected = options.selection_digest
    raw = _candidate_file(options.candidate, "selection.json", LIMIT)
    filenames = tuple(f"permit-{index:02}.json" for index in range(1, 9))
    permit_bytes = tuple(
        _candidate_file(options.candidate, name, MAX_AUTHORIZATION_BYTES) for name in filenames
    )
    selection, permits = parse_selection(raw, permit_bytes, expected)
    _check_selection(selection, host, custody, permits)
    group = grp.getgrnam(_SERVICE).gr_gid
    parent = _open_trusted_directory(custody.parent)
    try:
        # A lost launch or a new directory name cannot unspend this frozen exam.
        _retain(parent, "paired-exam-" + selection.package.exam.digest.removeprefix("sha256:"),
                (expected + "\n").encode(), 0o600, os.getegid())
        # This directory is never removed by the entry. Existing windows
        # cannot be placed or executed again, even after deleting their permits.
        os.mkdir(custody.name, 0o750, dir_fd=parent)
        os.fsync(parent)
        directory = os.open(
            custody.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent,
        )
    finally:
        os.close(parent)
    try:
        os.fchown(directory, 0, group)
        os.fchmod(directory, 0o750)
        _retain(directory, "closure-required", (expected + "\n").encode(), 0o600, os.getegid())
        for name, raw_permit in zip(filenames, permit_bytes, strict=True):
            _retain(directory, name, raw_permit, 0o640, group)
        # Publish the selected envelope last, after all eight permits exist.
        _retain(directory, "selection.json", raw, 0o640, group)
        remaining = (permits[0].not_after - utc_now()).total_seconds()
        if remaining <= 0:
            raise ValueError("comparison dispatch cutoff has elapsed")
        _retain(directory, "launch-intent", (expected + "\n").encode(), 0o640, group)
        child = subprocess.run(
            _service_argv(host, selection.window_id, expected), check=False, timeout=remaining,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        if child.returncode not in (0, 2) or child.stdout != _joined(expected, child.returncode):
            raise ValueError("comparison service join is unproved")
        # A normal entry exit confirms it joined its tracked dispatch task.
        # Re-read each installed leaf before removal and preserve any drift.
        for name, chosen in zip(filenames, selection.permits, strict=True):
            if output_sha256(_read_protected(custody / name, MAX_AUTHORIZATION_BYTES)) != chosen:
                raise ValueError("comparison closure found a changed permit")
        for name in filenames:
            os.unlink(name, dir_fd=directory)
        os.fsync(directory)
        _retain(
            directory, "permit-closure.json",
            json.dumps({"selection_digest": expected, "entry_returncode": child.returncode},
                       sort_keys=True).encode(),
            0o600, os.getegid(),
        )
    finally:
        os.close(directory)
    return {"status": "withdrawal-and-park-required", "selection_digest": expected,
            "entry_returncode": child.returncode, "permits_removed": 8}


def _joined(expected: str, code: int) -> bytes:
    return f"m9-comparison-dispatch-joined {expected} {code}\n".encode("ascii")


def _run_placed(host: HostSession, options: argparse.Namespace) -> int:
    custody = custody_path(host, options.window_id)
    expected: str = options.selection_digest
    if _read_protected(custody / "launch-intent", 100) != (expected + "\n").encode():
        raise ValueError("comparison launch intent is unproved")
    report = asyncio.run(run_supervised(
        host, custody, expected,
    ))
    code = 0 if report.stop_reason is None else 2
    sys.stdout.buffer.write(_joined(expected, code))
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    subparsers = parser.add_subparsers(dest="stage", required=True)
    for stage in ("mint", "place-run", "run-placed"):
        command = subparsers.add_parser(stage, allow_abbrev=False)
        command.add_argument("--window-id", required=True)
        command.add_argument("--store-key", required=True, choices=("n4-codex-pro",))
        for name in ("session", "sealed", "qualification", "state"):
            command.add_argument("--" + name, required=True, type=Path)
        if stage != "mint":
            command.add_argument("--selection-digest", required=True)
        if stage == "place-run":
            command.add_argument("--candidate", required=True, type=Path)
        if stage == "mint":
            command.add_argument("--exam", required=True, type=Path)
            command.add_argument("--exam-digest", required=True)
            command.add_argument("--out", required=True, type=Path)
            command.add_argument("--not-after", required=True, type=datetime.fromisoformat)
            command.add_argument("--subscription-acceptance", required=True)
    options = parser.parse_args(argv)
    try:
        if (
            sys.platform != "linux"
            or not Path(__file__).resolve().is_relative_to(_INSTALLATION)
        ):
            raise ValueError("comparison entry requires the installed Linux controller")
        import pwd

        service = pwd.getpwnam(_SERVICE)
        expected_uid = 0 if options.stage == "place-run" else service.pw_uid
        if os.geteuid() != expected_uid:
            raise ValueError("comparison entry has the wrong operating system actor")
        host = HostSession(options.session, options.store_key, options.sealed,
                           options.qualification, options.state)
        if options.stage == "run-placed":
            return _run_placed(host, options)
        result = _mint(host, options) if options.stage == "mint" else _place_run(host, options)
    except (ContractViolation, KeyError, OSError, ValueError, sqlite3.DatabaseError,
            subprocess.TimeoutExpired):
        print(json.dumps({"status": "refused", "stage": options.stage,
                          "code": "M9_COMPARISON_WINDOW_UNPROVED"}), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "candidate-only" else 2


if __name__ == "__main__":
    raise SystemExit(main())
