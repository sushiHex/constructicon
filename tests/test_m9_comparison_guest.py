"""Guest root custody tests with physical operations substituted."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from constructicon.api._m9 import comparison_host as guest
from constructicon.api._m9.comparison_protocol import output_sha256
from constructicon.substrate.executors.codex_host import HostSession


def _placement_world(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launch: object,
) -> tuple[HostSession, argparse.Namespace, dict[str, bytes], tuple[str, ...], list[str], str]:
    """Root placement with only its physical custody operations substituted."""
    host = HostSession(tmp_path, "n4-codex-pro", tmp_path, tmp_path, tmp_path, tmp_path)
    selected = b"canonical selection"
    expected = output_sha256(selected)
    cutoff = datetime(2026, 1, 1, tzinfo=UTC)
    events: list[str] = []
    record: dict[str, bytes] = {}
    permits = tuple(f"permit-{number:02}.json" for number in range(1, 9))
    records = {name: name.encode() for name in permits}
    selection = SimpleNamespace(
        window_id="test-window",
        package=SimpleNamespace(exam=SimpleNamespace(digest=output_sha256(b"exam"))),
        permits=tuple(output_sha256(records[name]) for name in permits),
    )
    authorizations = tuple(SimpleNamespace(not_after=cutoff) for _ in permits)

    def retain(parent: int, name: str, raw: bytes, mode: int, group: int) -> None:
        if name in record:
            raise FileExistsError(name)
        record[name] = raw
        events.append(f"retain:{name}")

    def unlink(name: str, **kwargs: object) -> None:
        events.append(f"unlink:{name}")
        del record[name]

    monkeypatch.setattr(guest, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setitem(sys.modules, "grp", SimpleNamespace(
        getgrnam=lambda _name: SimpleNamespace(gr_gid=42),
    ))
    monkeypatch.setattr(guest, "_candidate_file", lambda _path, name, _limit: (
        selected if name == "selection.json" else records[name]
    ))
    monkeypatch.setattr(guest, "parse_selection", lambda *_args: (selection, authorizations))
    monkeypatch.setattr(guest, "_check_selection", lambda *_args: None)
    monkeypatch.setattr(guest, "_open_trusted_directory", lambda _path: 9)
    monkeypatch.setattr(guest, "_retain", retain)
    monkeypatch.setattr(guest, "_read_protected", lambda path, _limit: record[path.name])
    monkeypatch.setattr(guest, "utc_now", lambda: cutoff - timedelta(seconds=90))
    monkeypatch.setattr(guest, "subprocess", SimpleNamespace(
        run=launch, DEVNULL=subprocess.DEVNULL, PIPE=subprocess.PIPE,
    ))
    monkeypatch.setattr(guest, "os", SimpleNamespace(
        getegid=lambda: 0,
        mkdir=lambda leaf, _mode, **_kwargs: events.append(f"mkdir:{leaf}"),
        fsync=lambda _fd: None,
        open=lambda *_args, **_kwargs: 10,
        O_RDONLY=0, O_DIRECTORY=1, O_NOFOLLOW=2,
        close=lambda _fd: None, fchown=lambda *_args: None, fchmod=lambda *_args: None,
        unlink=unlink,
    ))
    options = argparse.Namespace(
        window_id="test-window", selection_digest=expected, candidate=tmp_path / "candidate",
    )
    return host, options, record, permits, events, expected


# The service entry, run as its own process. argparse, `main`'s exit mapping,
# the join line and the refusal record are real. Substituted: the Linux
# platform, the installed path, the service account, the protected
# launch-intent read and the supervised dispatch. sudo, `env -i` and the
# installed `-S` interpreter are not exercised: the child imports from the
# source tree instead of /opt.
_SERVICE_CHILD = """
import os, sys, types, warnings
from pathlib import Path

source, intent, mode, *args = sys.argv[1:]
sys.path.insert(0, source)
from constructicon.api._m9 import comparison_host as guest

guest.sys = types.SimpleNamespace(platform="linux", stdout=sys.stdout, stderr=sys.stderr)
guest._INSTALLATION = str(Path(guest.__file__).resolve().parents[3])
sys.modules["pwd"] = types.SimpleNamespace(
    getpwnam=lambda name: types.SimpleNamespace(pw_uid=4242))
os.geteuid = lambda: 4242
guest._read_protected = lambda path, limit: Path(intent).read_bytes()

async def supervised(host, custody, expected):
    if mode == "warning":
        warnings.warn("synthetic service warning", RuntimeWarning)
    if mode == "refused":
        raise ValueError("synthetic supervision refusal")
    return types.SimpleNamespace(stop_reason="attempt-failed" if mode == "stopped" else None)

guest.run_supervised = supervised
raise SystemExit(guest.main(args))
"""


@pytest.mark.parametrize("mode", ("clean", "stopped", "warning", "refused"))
def test_placement_closes_permits_on_the_actual_service_join(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str,
) -> None:
    """Run the real run-placed entry as a child of the real place-run consumer.

    The join proves only that the service entry exited after joining its
    dispatch: exit 0 or 2 with the exact join line. Placement discards the
    child's stderr by design. A diagnostic, whether from the service or from
    sudo, does not say the dispatch is still running. Vetoing permit closure on
    it would leave a completed window's authority in place.
    """
    seen: list[tuple[int, bytes, bytes]] = []
    intent = tmp_path / "launch-intent"
    real_run = subprocess.run

    def launch(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        assert argv[:6] == ["/usr/bin/sudo", "-n", "-u", "m8-service", "/usr/bin/env", "-i"]
        entry = argv.index("-c")
        assert argv[entry - 4:entry] == ["/usr/bin/python3", "-I", "-S", "-B"]
        assert argv[entry + 2] == "run-placed"
        assert kwargs["stderr"] is subprocess.DEVNULL and kwargs["stdout"] is subprocess.PIPE
        intent.write_bytes(record["launch-intent"])
        # Observe what the child writes; hand the consumer only what it asked for.
        child = real_run(
            [sys.executable, "-I", "-B", "-c", _SERVICE_CHILD,
             str(Path(guest.__file__).resolve().parents[3]), str(intent), mode,
             *argv[entry + 2:]],
            check=False, timeout=kwargs["timeout"], stdin=subprocess.DEVNULL,
            capture_output=True,
        )
        seen.append((child.returncode, child.stdout, child.stderr))
        return subprocess.CompletedProcess(argv, child.returncode, child.stdout, None)

    host, options, record, permits, _, expected = _placement_world(tmp_path, monkeypatch, launch)
    refusal = (b'{"status": "refused", "stage": "run-placed", '
               b'"code": "M9_COMPARISON_WINDOW_UNPROVED"}' + os.linesep.encode())
    if mode == "refused":
        with pytest.raises(ValueError, match="comparison service join is unproved"):
            guest._place_run(host, options)
        assert seen == [(1, b"", refusal)]
        # Nothing is closed: the permits and the closure duty stay for withdrawal.
        assert all(name in record for name in permits) and "permit-closure.json" not in record
        assert "closure-required" in record
        return
    result = guest._place_run(host, options)
    code = 2 if mode == "stopped" else 0
    assert result == {"status": "withdrawal-and-park-required", "selection_digest": expected,
                      "entry_returncode": code, "permits_removed": 8}
    # The wire format is spelled out here, independently of `_joined`.
    joined = f"m9-comparison-dispatch-joined {expected} {code}\n".encode()
    ((status, stdout, stderr),) = seen
    assert (status, stdout) == (code, joined)
    if mode == "warning":
        assert b"RuntimeWarning: synthetic service warning" in stderr
    else:
        assert stderr == b""
    assert all(name not in record for name in permits)
    assert record["permit-closure.json"] == (
        f'{{"entry_returncode": {code}, "selection_digest": "{expected}"}}'.encode())


@pytest.mark.parametrize("outcome", ("joined", "lost-reply", "timeout"))
def test_root_placement_removes_permits_only_after_affirmative_join(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str,
) -> None:
    def launch(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        assert argv[3] == "m8-service"
        assert kwargs["timeout"] == 90
        assert tuple(record[name] for name in permits) == tuple(name.encode() for name in permits)
        assert record["launch-intent"] == (expected + "\n").encode()
        events.append("launch")
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(argv, 90)
        stdout = guest._joined(expected, 2) if outcome == "joined" else b""
        return subprocess.CompletedProcess(argv, 2, stdout, b"")

    host, options, record, permits, events, expected = _placement_world(
        tmp_path, monkeypatch, launch,
    )
    custody = guest.custody_path(host, "test-window")
    if outcome == "joined":
        result = guest._place_run(host, options)
        assert result["status"] == "withdrawal-and-park-required"
        assert result["entry_returncode"] == 2
        assert result["permits_removed"] == 8
        assert "permit-closure.json" in record
        assert all(name not in record for name in permits)
    else:
        failure = subprocess.TimeoutExpired if outcome == "timeout" else ValueError
        with pytest.raises(failure):
            guest._place_run(host, options)
        assert "permit-closure.json" not in record
        assert all(name in record for name in permits)
    assert "closure-required" in record
    assert events[0].startswith("retain:paired-exam-")
    assert events[1] == f"mkdir:{custody.name}"
    with pytest.raises(FileExistsError):
        guest._place_run(host, options)
    assert events.count("launch") == 1
