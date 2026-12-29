"""A write proves the fence it turns, not the history behind it.

Every run mutation used to project the run through a validator that walked the
whole event history and, per run, re-read every event seal in the database. The
cost of appending therefore grew with the run's own length — quadratic in the
one dimension a long-lived run grows in, and the same walk repeated once per run
when a store was opened.

The guarantee is stated here by counting, not by timing: a write projects a
bounded number of events, and that bound does not move when the history behind
it gets longer.
"""

from __future__ import annotations

import sqlite3
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from tests.conftest import FakeClock, pipeline_graph
from tests.durable_seals import reseal_primary_fact
from tests.migrations.test_sqlite_from_v3_to_current import _register_pipeline
from tests.run_worlds import create_test_run, start_test_run
from tests.substrate.journal.test_attestation_idempotency import _draft

from constructicon.core.address import ExecutionPath, RunId, ScopePath
from constructicon.core.effect import EffectReceipt, EffectRequest, idempotency_key, request_hash
from constructicon.core.errors import JournalDamaged
from constructicon.core.manifest import CapabilityLease
from constructicon.core.run import RunLease, RunStatus
from constructicon.core.workspace import lease_id_for
from constructicon.substrate.journal import _sqlite_execution_facts, _sqlite_runs
from constructicon.substrate.journal._sqlite_execution_facts import event_fact_hash, event_fact_key
from constructicon.substrate.journal._sqlite_fact_seals import once_per_value
from constructicon.substrate.journal.sqlite import SqliteJournal


def _running_run(database: Path, clock: FakeClock) -> tuple[SqliteJournal, RunLease]:
    journal = SqliteJournal(database, now_fn=clock.now)
    system, _executor, _effect = _register_pipeline(journal)
    inputs = {"issue": {"title": "cost"}}
    manifest = system.validate(pipeline_graph(), inputs)
    run_id = RunId("run-write-cost")
    journal.create_run(
        run_id,
        manifest_json=manifest.model_dump_json(),
        manifest_hash=manifest.manifest_hash,
        input_hash=manifest.input_hash,
        inputs=inputs,
    )
    lease = journal.claim_run(run_id, owner_id="cost", ttl_s=3600)
    journal.transition_run(
        lease,
        expected=frozenset({RunStatus.PENDING}),
        target=RunStatus.RUNNING,
        event_kind="RunStarted",
    )
    return journal, lease


def _projections_for_one_append(
    monkeypatch: pytest.MonkeyPatch,
    journal: SqliteJournal,
    lease: RunLease,
    kind: str,
) -> int:
    """How many event rows one append projects through the seal validator."""

    original = _sqlite_execution_facts._stored_event_from_row_without_relationship
    counted = 0

    def counting(connection, row):  # type: ignore[no-untyped-def]
        nonlocal counted
        counted += 1
        return original(connection, row)

    monkeypatch.setattr(
        _sqlite_execution_facts,
        "_stored_event_from_row_without_relationship",
        counting,
    )
    try:
        journal.append_event(lease, kind)
    finally:
        monkeypatch.undo()
    return counted


def test_one_append_costs_the_same_at_any_history_length(
    tmp_path: Path,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The bound is what matters, not its value: it must not move with N."""

    journal, lease = _running_run(tmp_path / "write-cost.db", clock)

    for step in range(4):
        journal.append_event(lease, f"Short{step}")
    early = _projections_for_one_append(monkeypatch, journal, lease, "MeasuredEarly")

    for step in range(60):
        journal.append_event(lease, f"Long{step}")
    late = _projections_for_one_append(monkeypatch, journal, lease, "MeasuredLate")

    assert early == late, (
        f"appending projected {early} events with a short history and {late} "
        "with a long one; a write is walking the history behind its fence"
    )
    # And the bound is small: the latest event a status names, and the baseline
    # an attempt relationship would compare against. Never the history.
    assert late <= 4


def test_opening_a_store_costs_the_same_per_run_however_many_runs_it_holds(
    tmp_path: Path,
    clock: FakeClock,
) -> None:
    """Inventory is a whole-store act, so it proves each seal once, not once per run.

    Opening used to run the global event-seal inventory and then repeat an
    equivalent per-run inventory for every retained run, so the work grew with
    runs x events rather than with rows.
    """

    database = tmp_path / "open-cost.db"
    journal, lease = _running_run(database, clock)
    for step in range(3):
        journal.append_event(lease, f"First{step}")

    system, _executor, _effect = _register_pipeline(journal)
    inputs = {"issue": {"title": "second"}}
    manifest = system.validate(pipeline_graph(), inputs)
    for index in range(6):
        other = RunId(f"run-open-cost-{index}")
        journal.create_run(
            other,
            manifest_json=manifest.model_dump_json(),
            manifest_hash=manifest.manifest_hash,
            input_hash=manifest.input_hash,
            inputs=inputs,
        )
        other_lease = journal.claim_run(other, owner_id="cost", ttl_s=3600)
        journal.transition_run(
            other_lease,
            expected=frozenset({RunStatus.PENDING}),
            target=RunStatus.RUNNING,
            event_kind="RunStarted",
        )
        for step in range(3):
            journal.append_event(other_lease, f"Other{step}")
        journal.release_run(other_lease)

    projections = 0
    original = _sqlite_execution_facts._stored_event_from_row_without_relationship

    def counting(connection, row):  # type: ignore[no-untyped-def]
        nonlocal projections
        projections += 1
        return original(connection, row)

    _sqlite_execution_facts._stored_event_from_row_without_relationship = counting
    try:
        SqliteJournal(database, now_fn=clock.now)
    finally:
        _sqlite_execution_facts._stored_event_from_row_without_relationship = original

    # 7 runs x 4 events = 28 rows. Each is proved by the global event inventory
    # and by the resume-provenance inventory, plus a bounded per-run lifecycle
    # read. A per-run re-inventory would multiply this by the number of runs.
    assert projections < 28 * 4, (
        f"opening projected {projections} events for 28 rows; inventory is "
        "repeating itself once per run"
    )


LAND = ExecutionPath(scope=ScopePath(segments=("land",)))


def _run_with_every_fact(journal: SqliteJournal, name: str) -> RunLease:
    """A run like a landing: it leases a workspace, and its effect names its attestation."""

    run_id, path = RunId(name), LAND
    manifest_hash = create_test_run(journal, run_id, inputs={"branch": name}).manifest_hash
    lease = start_test_run(journal, run_id, owner_id="cost")
    journal.record_capability_lease(lease, CapabilityLease(
        lease_id=lease_id_for(run_id, path, "workspace"), acquisition_epoch=lease.epoch,
        run_id=run_id, binding_id="workspace", path=path, state="active", resource_ref=name,
    ))
    proof = journal.mint_attestation(
        lease, _draft().model_copy(update={"manifest_hash": manifest_hash}))
    subject = {"branch": name}
    request = EffectRequest(
        run_id=run_id, manifest_hash=manifest_hash, path=path, kind="announce", subject=subject,
        idempotency_key=idempotency_key(manifest_hash, path, "announce", subject),
        attestation_id=proof.attestation_id,
    )
    journal.record_effect_prepared(lease, request)
    journal.record_effect_outcome(lease, request, EffectReceipt(
        request_hash=request_hash(request), status="committed", external_reference=name,
        observed_state=subject,
    ), "EffectCommitted")
    return lease


def _all_facts(journal: SqliteJournal) -> dict[str, list[object]]:
    """What each run says, as the list of landings asks for it, or why it is refused."""

    said: dict[str, list[object]] = {}
    for name in [f"run-{number}" for number in range(3)]:
        run_id = RunId(name)
        for read in (journal.run_inputs, journal.run_manifest_hash, journal.events,
                     journal.run_state, lambda run: journal.checkpoint(run, LAND)):
            try:
                said.setdefault(name, []).append(read(run_id))
            except JournalDamaged as damaged:
                said.setdefault(name, []).append(str(damaged))
    return said


@pytest.mark.parametrize("work", ("open", "append", "read"))
def test_every_further_run_adds_the_same_work(tmp_path: Path, clock: FakeClock, work: str) -> None:
    """The work may grow with the journal, but not with its square.

    Opening asked the whole store about each effect and each lease. A writer read
    every manifest again for each creator of an attestation. A reader of all runs
    proved the whole store again for each of them.
    """

    journal = SqliteJournal(tmp_path / "linear.db", now_fn=clock.now)
    counts: list[Counter[str]] = []
    for group in range(3):
        for index in range(3):
            lease = _run_with_every_fact(journal, f"run-{group}-{index}")
        calls: Counter[str] = Counter()

        def count(frame, event, _argument, calls=calls):  # type: ignore[no-untyped-def]
            if event == "call" and "_sqlite_" in frame.f_code.co_filename:
                calls[frame.f_code.co_name] += 1

        sys.setprofile(count)
        try:
            if work == "open":
                SqliteJournal(tmp_path / "linear.db", now_fn=clock.now)
            elif work == "read":
                with journal.reading():
                    for run in journal.run_records():
                        assert journal.run_inputs(run.run_id) and journal.events(run.run_id)
            else:
                journal.append_event(lease, f"Measured{group}")
        finally:
            sys.setprofile(None)
        counts.append(calls)

    few, more, most = counts
    assert most["ask"] >= 9  # It did look at all of them (once_per_value).
    assert {
        name: (few[name], more[name], most[name]) for name in most
        if most[name] - more[name] > more[name] - few[name]
    } == {}


def test_append_rereads_creator_facts_without_rehashing_identical_values(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch,
) -> None:
    journal = SqliteJournal(tmp_path / "creator.db", now_fn=clock.now)
    for index in range(9):
        lease = _run_with_every_fact(journal, f"creator-{index}")
    journal.append_event(lease, "Warm")
    reads, hashes = [], []
    read, digest = _sqlite_runs.run_world_fact_hash, _sqlite_runs.durable_fact_hash

    def observed(row):
        reads.append(row["run_id"])
        return read(row)

    def hashed(family, fields):
        if family == _sqlite_runs.RUN_WORLD_FACT_FAMILY:
            hashes.append(fields)
        return digest(family, fields)

    monkeypatch.setattr(_sqlite_runs, "run_world_fact_hash", observed)
    monkeypatch.setattr(_sqlite_runs, "durable_fact_hash", hashed)
    journal.append_event(lease, "Measured")
    assert set(reads) == {f"creator-{index}" for index in range(9)}
    assert not hashes


def test_what_was_right_once_is_read_again(tmp_path: Path, clock: FakeClock) -> None:
    """A pure answer is remembered by the exact values, so damaged ones are another question."""

    path = tmp_path / "again.db"
    lease = _run_with_every_fact(SqliteJournal(path, now_fn=clock.now), "run-0")

    def write(sql: str) -> None:
        with closing(sqlite3.connect(path)) as other, other:
            assert other.execute(sql).rowcount == 1

    for table, column in (("attestations", "attestation_json"), ("manifests", "manifest_json"),
                          ("runs", "inputs_json")):
        journal = SqliteJournal(path, now_fn=clock.now)  # All of it is right, and known.
        write(f"UPDATE {table} SET {column} = {column} || ' '")
        with pytest.raises(JournalDamaged):
            SqliteJournal(path, now_fn=clock.now)
        with pytest.raises(JournalDamaged):
            journal.append_event(lease, "MustNotBeWritten")
        write(f"UPDATE {table} SET {column} = rtrim({column})")


def test_other_values_are_another_question() -> None:
    asked = []

    @once_per_value
    def count(*values: object) -> int:
        asked.append(values)
        return len(values)

    questions = [("1",), (1,), (None,), ("None",), ("a", "b"), ("ab",), ("a", "b", ""), (b"1",),
                 ("a', 'b",), ("\ud800",), ("\\ud800",)]
    assert [count(*each) for each in questions * 2] == [len(each) for each in questions * 2]
    assert asked == questions


def test_all_reads_of_a_block_see_the_same_moment(tmp_path: Path, clock: FakeClock) -> None:
    journal = SqliteJournal(tmp_path / "moment.db", now_fn=clock.now)
    lease = _run_with_every_fact(journal, "run-0")
    before = len(journal.events(lease.run_id))
    with journal.reading():
        assert len(journal.events(lease.run_id)) == before
        journal.append_event(lease, "Meanwhile")
        with journal.reading():
            assert len(journal.events(lease.run_id)) == before
        assert len(journal.events(lease.run_id)) == before
        with ThreadPoolExecutor() as pool:  # Another thread has a view of its own.
            assert len(pool.submit(journal.events, lease.run_id).result()) == before + 1
    assert len(journal.events(lease.run_id)) == before + 1
    with pytest.raises(LookupError), journal.reading():
        raise LookupError
    assert len(journal.events(lease.run_id)) == before + 1


def test_a_manifest_without_a_key_is_no_proof_of_the_others(
    tmp_path: Path, clock: FakeClock,
) -> None:
    """SQLite lets a text key be NULL, and what cannot be read has no identity either."""

    database = tmp_path / "nameless.db"
    journal = SqliteJournal(database, now_fn=clock.now)
    _run_with_every_fact(journal, "run-1")
    assert journal.run_inputs(RunId("run-1")) is not None
    with sqlite3.connect(database) as connection:
        connection.execute("INSERT INTO manifests VALUES (NULL, '{')")
    with pytest.raises(JournalDamaged):
        journal.run_inputs(RunId("run-1"))


FAR_KEY = "sha256:" + "1" * 64


@pytest.mark.parametrize(("damage", "sealed", "reason"), [
    ("INSERT INTO manifests SELECT :far, manifest_json FROM manifests WHERE rowid = 2",
     "manifest", "more than one durable identity"),
    ("UPDATE manifests SET manifest_json = '{' WHERE rowid = 2",
     "manifest", "more than one durable identity"),
    ("DELETE FROM attestations WHERE rowid = 2", None, "missing behind its positive seal"),
    ("UPDATE events SET payload = (SELECT payload FROM events WHERE run_id = 'run-2'"
     " AND kind = 'EffectCommitted') WHERE run_id = 'run-1' AND seq = 1",
     "event", "duplicate current outcome events"),
    ("UPDATE effects SET receipt_json = NULL, receipted_at = NULL, outcome_run_id = NULL,"
     " outcome_event_seq = NULL WHERE run_id = 'run-1'", None, "prepared lifecycle has terminal"),
    ("UPDATE effects SET outcome_event_seq = 1 WHERE run_id = 'run-1'",
     None, "contradicts its exact outcome event"),
    ("UPDATE runs SET inputs_json = '{}' WHERE run_id = 'run-2'", None, "contradicts its positive"),
])
def test_one_damaged_fact_among_several_runs_is_refused_for_its_own_reason(
    tmp_path: Path, clock: FakeClock, damage: str, sealed: str | None, reason: str,
) -> None:
    """What a pass over the store has proven once must not hide what it could not prove."""

    database = tmp_path / "damaged.db"
    journal = SqliteJournal(database, now_fn=clock.now)
    leases = [_run_with_every_fact(journal, f"run-{index}") for index in range(3)]
    SqliteJournal(database, now_fn=clock.now)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert connection.execute(damage, {"far": FAR_KEY}).rowcount == 1
        if sealed == "manifest":
            row = connection.execute(
                "SELECT * FROM manifests WHERE manifest_hash = :far OR manifest_json = '{'",
                {"far": FAR_KEY},
            ).fetchone()
            connection.execute("INSERT OR IGNORE INTO durable_fact_seals VALUES"
                               " ('manifest', :key, :key, :key)", {"key": row["manifest_hash"]})
            reseal_primary_fact(connection, family="manifest", fact_key=row["manifest_hash"],
                                fact=_sqlite_runs.manifest_fact_hash(row))
        elif sealed == "event":
            row = connection.execute(
                "SELECT * FROM events WHERE run_id = 'run-1' AND seq = 1").fetchone()
            reseal_primary_fact(connection, family="event", fact=event_fact_hash(row),
                                fact_key=event_fact_key(row["run_id"], row["seq"]))

    alone = _all_facts(journal)
    with journal.reading():
        assert _all_facts(journal) == alone
    with pytest.raises(JournalDamaged, match=reason):
        SqliteJournal(database, now_fn=clock.now)
    if sealed == "manifest":
        with pytest.raises(JournalDamaged, match=reason):
            journal.append_event(leases[0], "MustNotBeWritten")
