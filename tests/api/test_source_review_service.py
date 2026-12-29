"""The service's own stderr, observed from its entry down to a real run host."""

import asyncio
import hashlib
import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from constructicon.api import source_review_guest as guest
from constructicon.api import source_review_operator as operator
from constructicon.api import source_review_service as service
from constructicon.api.system import Constructicon
from constructicon.core.errors import ContractViolation
from constructicon.substrate.executors import claude_provider as native
from constructicon.substrate.git.review_custody import SourceReviewCustody
from constructicon.substrate.journal.sqlite import SqliteJournal
from tests.api.test_source_review_guest import REQUEST, staged
from tests.substrate.source_review_fixture import assemble_source_review
from tests.substrate.test_claude_provider import _reserved_store
from tests.substrate.test_claude_provider import assembled as assembled
from tests.substrate.test_claude_provider import provider as provider


@pytest.mark.parametrize("failure", ["worker", "initial-scan", "later-scan"])
async def test_source_review_service_run_host_failure_leaves_one_closed_line(
    assembled, tmp_path, monkeypatch, capsys, failure,
):
    _reserved_store(assembled, tmp_path, monkeypatch)
    monkeypatch.setattr(operator, "require_source_review_observation", lambda **_: None)
    monkeypatch.setattr(operator, "assemble_source_review", lambda host, custody, commit: (
        assemble_source_review(host, custody, commit, scripted=True)[0]))
    for module in (operator, native.qualification):
        monkeypatch.setattr(module, "_read_authorization_bytes", Path.read_bytes)
    parent = tmp_path / "guest"
    parent.mkdir(mode=0o700)
    phases = operator.SourceReviewOperator(assembled, parent, "boot", "install")
    window = phases.prepare(staged(tmp_path)[0], REQUEST)
    pins = phases.qualify(window, REQUEST)
    custody = SourceReviewCustody.recover(parent, window)
    approval, expires = "a" * 64, datetime.now(UTC) + timedelta(minutes=10)
    permit = guest.rehearsal_permit(phases._observe(window, REQUEST), approval, expires)
    placed = permit.model_dump_json().encode()
    native.source_permit_path(custody).write_bytes(placed)
    envelope = json.dumps({
        "phase": "run", "window_id": window, "request": REQUEST.model_dump(mode="json"),
        "approval_id": approval, "expires_at": expires.isoformat(),
        "permit_sha256": hashlib.sha256(placed).hexdigest(),
        "revision": pins["provider_revision"], "store_pin": pins["store_pin"],
    })

    attempts = []

    async def broken(self, run_id, **_options):
        attempts.append(run_id)
        if failure == "worker":
            raise ContractViolation("private run host detail")
        await asyncio.Event().wait()

    latest_run_key = SqliteJournal.latest_run_key
    scan_failures = []

    def scan(self, **options):
        if failure == "initial-scan" or (failure == "later-scan" and attempts):
            scan_failures.append(failure)
            raise ContractViolation("private recovery scan detail")
        return latest_run_key(self, **options)

    monkeypatch.setattr(SqliteJournal, "latest_run_key", scan)

    # Bound the test and record if the service needs that deadline to exit.
    drive = guest._drive
    timed_out = False

    async def bounded_drive(**options):
        nonlocal timed_out
        try:
            return await drive(**options | {"timeout_s": 2})
        except TimeoutError:
            timed_out = True
            raise

    monkeypatch.setattr(guest, "_drive", bounded_drive)
    monkeypatch.setattr(Constructicon, "_run_prepared", broken)
    # Skip only the Linux host checks that precede the phase.
    monkeypatch.setattr(service, "_execute", lambda args: service._service(phases, args))
    argv = ["service", "--action", "command", "--generation", "1", "--metadata", envelope]
    for name in ("root", "boot", "installation", "store-root", "key", "identity"):
        argv.extend(["--" + name, "fixture"])
    monkeypatch.setattr(sys, "argv", argv)

    capsys.readouterr()
    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:
        # The service process has no log handler. Pytest's own would hide the stderr text.
        patch.setattr(logging.getLogger(), "handlers", [])
        with pytest.raises(SystemExit) as stop:
            pool.submit(service.main).result()
    assert attempts == ([] if failure == "initial-scan" else [permit.run_id])
    assert scan_failures == ([] if failure == "worker" else [failure])
    # The interpreter prints a string exit code as the last line and exits with 1.
    assert f"{capsys.readouterr().err}{stop.value.code}\n" == "source-review-command-failed\n"
    assert not timed_out
