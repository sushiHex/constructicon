"""Guest root custody tests with physical operations substituted."""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from constructicon.api._m9 import comparison_host as guest
from constructicon.api._m9.comparison_protocol import output_sha256
from constructicon.substrate.executors.codex_host import HostSession


@pytest.mark.parametrize("outcome", ("joined", "lost-reply", "timeout"))
def test_root_placement_removes_permits_only_after_affirmative_join(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str,
) -> None:
    host = HostSession(tmp_path, "n4-codex-pro", tmp_path, tmp_path, tmp_path, tmp_path)
    custody = guest.custody_path(host, "test-window")
    selected = b"canonical selection"
    expected = output_sha256(selected)
    candidate = tmp_path / "candidate"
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

    def launch(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        assert argv[3] == "m8-service"
        assert kwargs["timeout"] == 90
        assert tuple(record[name] for name in permits) == tuple(records.values())
        assert record["launch-intent"] == (expected + "\n").encode()
        events.append("launch")
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(argv, 90)
        stdout = guest._joined(expected, 2) if outcome == "joined" else b""
        return subprocess.CompletedProcess(argv, 2, stdout)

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
        window_id="test-window", selection_digest=expected, candidate=candidate,
    )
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
