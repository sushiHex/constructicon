"""Immutable-world reuse belongs to one owned read, never its connection."""

from __future__ import annotations

import functools
import json
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from copy import deepcopy

import pytest
from tests.conftest import await_attempt_terminal, pipeline_graph
from tests.run_attestations import mint_run_attestation
from tests.run_worlds import create_test_run, start_test_run
from tests.substrate.journal.test_attestation_idempotency import _draft

from constructicon.api.control import ControlPlane
from constructicon.core.address import RunId
from constructicon.core.control import (
    OPERATE_SCOPE,
    READ_SCOPE,
    AuthenticatedActor,
    RunSubmission,
)
from constructicon.core.errors import JournalDamaged
from constructicon.core.identity import Digest
from constructicon.core.run import RunStatus
from constructicon.substrate.journal import _sqlite_base as snapshots
from constructicon.substrate.journal import _sqlite_runs as runs
from constructicon.substrate.journal._sqlite_execution_facts import event_fact_hash, event_fact_key
from constructicon.substrate.journal._sqlite_fact_seals import require_durable_fact_seal
from constructicon.substrate.journal.sqlite import SqliteJournal

ACTOR = AuthenticatedActor(
    actor_id="static:snapshot-proof-producer", auth_method="static",
    scopes=frozenset({READ_SCOPE, OPERATE_SCOPE}),
)
WORLD_FIELDS = (
    "run_id", "manifest_hash", "input_hash", "inputs_json", "created_at",
    "creation_command_id", "origin_json",
)


@pytest.fixture
async def created_worlds(world, journal):
    """A genuine command-backed creation plan and an originless retained world."""
    inputs = {"issue": {"title": "owned read proof", "nested": {"value": "original"}}}
    control = ControlPlane(system=world, store=journal)
    try:
        submission = await control.runs_start(
            ACTOR, proposal=pipeline_graph(), inputs=inputs, idempotency_key="proof-producer",
        )
        assert isinstance(submission, RunSubmission)
        terminal = await await_attempt_terminal(journal, submission.run_id, baseline_event_seq=0)
        assert terminal.kind == "RunSucceeded"
        command = control.commands_status(ACTOR, submission.command.command_id)
        assert command.state == "committed"
    finally:
        await control.shutdown()
    legacy = RunId("run-legacy-snapshot-proof")
    create_test_run(journal, legacy, inputs={"legacy": {"value": "original"}})
    return submission.run_id, legacy


def world_row(connection, run_id):
    row = connection.execute(
        "SELECT r.*, o.origin_json FROM runs AS r"
        " LEFT JOIN run_origins AS o ON o.run_id = r.run_id WHERE r.run_id = ?",
        (run_id,),
    ).fetchone()
    assert row is not None
    return row


def count_uncached(monkeypatch):
    calls = []
    original = runs._validated_run_world_uncached

    def counted(connection, row):
        calls.append((connection, row["run_id"]))
        return original(connection, row)

    monkeypatch.setattr(runs, "_validated_run_world_uncached", counted)
    return calls


def connection_counts(calls, connection):
    return Counter(run_id for observed, run_id in calls if observed is connection)


@pytest.mark.parametrize("order,expected", [("AABB", {"A": 1, "B": 1}),
                                             ("ABA", {"A": 2, "B": 1})])
def test_one_recent_success_is_reused_but_every_distinct_world_is_actually_proven(
    created_worlds, journal, monkeypatch, order, expected,
) -> None:
    identifiers = dict(zip("AB", created_worlds, strict=True))
    calls = count_uncached(monkeypatch)
    with journal._read() as connection:
        proofs = snapshots._read_snapshot_proofs(connection)
        assert proofs is not None and connection.in_transaction
        for label in order:
            actual = runs.validated_run_world(connection, world_row(connection, identifiers[label]))
            assert actual.run_id == identifiers[label]
            if label == "A":
                assert actual.origin is not None and actual.creation_plan is not None
                assert actual.creation_plan.inputs == actual.inputs
            else:
                assert actual.origin is None and actual.creation_plan is None
            # Two distinct successful worlds make this memory bound bind.
            assert len(proofs.worlds) == 1
        assert connection_counts(calls, connection) == Counter({
            identifiers[label]: count for label, count in expected.items()
        })
    assert proofs.active is False and proofs.worlds == {}
    assert snapshots._READ_SNAPSHOT_PROOFS.get() is None


def test_creator_identity_proves_the_world_without_copying_its_graph(
    created_worlds, journal, monkeypatch,
):
    run_id, _ = created_worlds
    calls = count_uncached(monkeypatch)
    with journal._read() as connection:
        row = world_row(connection, run_id)
        with monkeypatch.context() as scalar:
            scalar.setattr(runs, "deepcopy", lambda _: pytest.fail("copied entire creator world"))
            for _ in range(2):
                identity = runs.validated_creator_identity(connection, row)
                assert identity == (run_id, row["manifest_hash"])
        assert runs.validated_run_world(connection, row).run_id == run_id
        assert connection_counts(calls, connection) == {run_id: 1}


def test_run_records_prove_the_world_without_copying_or_exposing_it(
    created_worlds, journal, monkeypatch,
):
    run_id, _ = created_worlds
    calls = count_uncached(monkeypatch)
    monkeypatch.setattr(runs, "deepcopy", lambda _: pytest.fail("copied a discarded world"))
    with journal._read() as connection:
        record, seq, kind = runs.run_projection_for_id(connection, run_id, observe=journal._now)
        assert record.run_id == run_id and seq > 0 and kind == "RunSucceeded"
        assert connection_counts(calls, connection) == {run_id: 1}
    assert journal.run_record(run_id) == record
    assert run_id in {item.run_id for item in journal.run_records()}
    assert journal.latest_run_key() is not None


def test_publish_and_hit_copies_protect_nested_inputs_manifest_and_creation_plan(
    created_worlds, journal, monkeypatch,
) -> None:
    run_id, _legacy = created_worlds
    calls = count_uncached(monkeypatch)
    with journal._read() as connection:
        row = world_row(connection, run_id)
        first = runs.validated_run_world(connection, row)
        assert first.creation_plan is not None
        expected_inputs = deepcopy(first.inputs)
        expected_manifest = first.manifest.model_dump(mode="json")
        expected_plan = first.creation_plan.model_dump(mode="json")

        def poison(value):
            value.inputs["issue"]["nested"]["value"] = "consumer mutation"
            value.manifest.source_graph.connections[0].map["poison"] = "$input.issue"
            value.creation_plan.inputs["issue"]["title"] = "plan mutation"
            value.creation_plan.manifest.source_graph.connections[0].map["poison"] = "x.y"

        poison(first)
        poison(runs.run_facts_for_id(connection, run_id)[0])
        projection = connection.execute(
            "SELECT " + runs.RUN_PROJECTION_COLUMNS + runs.RUN_PROJECTION_JOINS
            + " WHERE r.run_id = ?", (run_id,),
        ).fetchone()
        poison(runs.validated_run_fence(connection, projection)[0])
        for _ in range(2):
            subsequent = runs.validated_run_world(connection, row)
            assert subsequent.inputs == expected_inputs
            assert subsequent.manifest.model_dump(mode="json") == expected_manifest
            assert subsequent.creation_plan.model_dump(mode="json") == expected_plan
            poison(subsequent)
        assert connection_counts(calls, connection) == {run_id: 1}


@pytest.mark.parametrize("dependency", ["manifest", "command"])
def test_own_write_invalidates_even_when_all_seven_world_fields_stay_unchanged(
    created_worlds, journal, monkeypatch, dependency,
) -> None:
    run_id, _legacy = created_worlds
    calls = count_uncached(monkeypatch)
    connection = journal._connect()
    try:
        with snapshots.read_snapshot(connection):
            row = world_row(connection, run_id)
            before = tuple(row[name] for name in WORLD_FIELDS)
            proven = runs.validated_run_world(connection, row)
            proofs = snapshots._read_snapshot_proofs(connection)
            assert proofs is not None and len(proofs.worlds) == 1
            if dependency == "manifest":
                old = connection.execute(
                    "SELECT manifest_json FROM manifests WHERE manifest_hash = ?",
                    (row["manifest_hash"],),
                ).fetchone()[0]
                changed = json.loads(old)
                changed["source_graph"]["name"] = "rewritten-dependent-manifest"
                sql = "UPDATE manifests SET manifest_json = ? WHERE manifest_hash = ?"
                key = row["manifest_hash"]
                replacement = json.dumps(changed)
            else:
                assert proven.origin is not None
                key = proven.origin.command_id
                old = connection.execute(
                    "SELECT request_json FROM commands WHERE command_id = ?", (key,),
                ).fetchone()[0]
                sql = "UPDATE commands SET request_json = ? WHERE command_id = ?"
                replacement = "{}"
            connection.execute(sql, (replacement, key))
            assert tuple(world_row(connection, run_id)[name] for name in WORLD_FIELDS) == before
            with pytest.raises(JournalDamaged):
                runs.validated_run_world(connection, row)
            assert proofs.disabled is True and proofs.worlds == {}
            assert snapshots._read_snapshot_proofs(connection) is None

            # Restoring valid bytes cannot re-enable a view that performed DML.
            connection.execute(sql, (old, key))
            assert runs.validated_run_world(connection, row).run_id == run_id
            assert runs.validated_run_world(connection, row).run_id == run_id
            assert connection_counts(calls, connection) == {run_id: 4}
            assert proofs.worlds == {} and proofs.disabled is True
        with snapshots.read_snapshot(connection):
            fresh = snapshots._read_snapshot_proofs(connection)
            assert fresh is not None and fresh is not proofs and fresh.disabled is False
            fresh_row = world_row(connection, run_id)
            assert runs.validated_run_world(connection, fresh_row).run_id == run_id
            assert runs.validated_run_world(connection, fresh_row).run_id == run_id
            assert connection_counts(calls, connection) == {run_id: 5}
    finally:
        connection.close()


def test_failed_world_proofs_are_never_published_or_reused(created_worlds, journal, monkeypatch):
    damaged_id, good_id = created_worlds
    with sqlite3.connect(journal._db_path) as writer:
        writer.execute("UPDATE runs SET inputs_json = '{}' WHERE run_id = ?", (damaged_id,))
    calls = count_uncached(monkeypatch)
    with journal._read() as connection:
        good = world_row(connection, good_id)
        assert runs.validated_run_world(connection, good).run_id == good_id
        damaged = world_row(connection, damaged_id)
        for _ in range(2):
            with pytest.raises(JournalDamaged):
                runs.validated_run_world(connection, damaged)
        assert runs.validated_run_world(connection, good).run_id == good_id
        assert connection_counts(calls, connection) == {good_id: 1, damaged_id: 2}
        proofs = snapshots._read_snapshot_proofs(connection)
        assert proofs is not None and len(proofs.worlds) == 1
        assert {value.run_id for value in proofs.worlds.values()} == {good_id}


def test_warmed_public_world_read_refuses_dependent_corruption_in_a_fresh_view(
    created_worlds, journal,
) -> None:
    run_id, _legacy = created_worlds
    original = journal.run_inputs(run_id)
    assert original["issue"]["nested"]["value"] == "original"
    with sqlite3.connect(journal._db_path) as writer:
        writer.execute(
            "UPDATE commands SET request_json = '{}' WHERE command_id ="
            " (SELECT creation_command_id FROM runs WHERE run_id = ?)", (run_id,),
        )
    with pytest.raises(JournalDamaged):
        journal.run_inputs(run_id)


def test_external_commit_is_real_while_old_view_and_second_view_remain_distinct(
    journal, monkeypatch,
) -> None:
    run_id = RunId("run-proof-wal-writer")
    create_test_run(journal, run_id)
    worker = start_test_run(journal, run_id, owner_id="wal-proof-worker")
    writer = SqliteJournal(journal._db_path)
    calls = count_uncached(monkeypatch)
    connection = journal._connect()
    try:
        with snapshots.read_snapshot(connection):
            first_proofs = snapshots._read_snapshot_proofs(connection)
            assert first_proofs is not None and connection.in_transaction
            old = runs.run_projection_for_id(connection, run_id, observe=journal._now)
            assert old is not None and old[0].status is RunStatus.RUNNING
            saved_context = copy_context()
            writer.transition_run(
                worker, expected=frozenset({RunStatus.RUNNING}), target=RunStatus.FAILED,
                event_kind="RunFailed", payload={"witness": "external commit"},
            )
            committed = writer.latest_terminal_event(run_id)
            assert committed is not None and committed.kind == "RunFailed"
            assert committed.seq == old[1] + 1
            # Independent fresh connection: prove both the exact row and its
            # positive seal exist before releasing the reader's older WAL view.
            with writer._read() as witness:
                stored = witness.execute(
                    "SELECT * FROM events WHERE run_id = ? AND seq = ?",
                    (run_id, committed.seq),
                ).fetchone()
                assert stored is not None and stored["kind"] == "RunFailed"
                assert json.loads(stored["payload"]) == {"witness": "external commit"}
                seal = require_durable_fact_seal(
                    witness, family="event", fact_key=event_fact_key(run_id, committed.seq),
                    selector=json.dumps(
                        {"event": {"run_id": str(run_id), "seq": committed.seq}},
                        sort_keys=True, separators=(",", ":"),
                    ), fact_hash=event_fact_hash(stored),
                )
                assert seal.fact_key == event_fact_key(run_id, committed.seq)
            again = runs.run_projection_for_id(connection, run_id, observe=journal._now)
            assert again == old
            assert connection_counts(calls, connection) == {run_id: 1}
        assert first_proofs.active is False and first_proofs.worlds == {}

        # Both views use the SAME connection inside this one enclosing call.
        with snapshots.read_snapshot(connection):
            second_proofs = snapshots._read_snapshot_proofs(connection)
            assert second_proofs is not None and second_proofs is not first_proofs
            fresh = runs.run_projection_for_id(connection, run_id, observe=journal._now)
            assert fresh is not None and fresh[0].status is RunStatus.FAILED
            assert fresh[1] == committed.seq
            assert connection_counts(calls, connection) == {run_id: 2}
            assert saved_context.run(snapshots._read_snapshot_proofs, connection) is None
            replayed = saved_context.run(
                runs.validated_run_world, connection, world_row(connection, run_id),
            )
            assert replayed.run_id == run_id
            assert connection_counts(calls, connection) == {run_id: 3}
            assert runs.validated_run_world(connection, world_row(connection, run_id)) == replayed
            assert connection_counts(calls, connection) == {run_id: 3}
    finally:
        connection.close()


def test_nested_connection_and_exception_exit_never_alias_the_owning_proof(
    created_worlds, journal, monkeypatch,
) -> None:
    run_id, _legacy = created_worlds
    calls = count_uncached(monkeypatch)
    with journal._read() as outer:
        outer_proofs = snapshots._read_snapshot_proofs(outer)
        assert outer_proofs is not None
        assert runs.validated_run_world(outer, world_row(outer, run_id)).run_id == run_id
        with pytest.raises(RuntimeError, match="leave inner view"), journal._read() as inner:
            inner_proofs = snapshots._read_snapshot_proofs(inner)
            assert inner_proofs is not None and inner_proofs is not outer_proofs
            assert snapshots._read_snapshot_proofs(outer) is None
            assert runs.validated_run_world(inner, world_row(inner, run_id)).run_id == run_id
            assert runs.validated_run_world(outer, world_row(outer, run_id)).run_id == run_id
            saved_inner = copy_context()
            raise RuntimeError("leave inner view")
        assert inner_proofs.active is False and inner_proofs.worlds == {}
        assert saved_inner.run(snapshots._read_snapshot_proofs, inner) is None
        assert snapshots._read_snapshot_proofs(outer) is outer_proofs
        assert runs.validated_run_world(outer, world_row(outer, run_id)).run_id == run_id
        assert connection_counts(calls, outer) == {run_id: 2}
        assert connection_counts(calls, inner) == {run_id: 1}
    assert outer_proofs.active is False and outer_proofs.worlds == {}
    assert snapshots._READ_SNAPSHOT_PROOFS.get() is None


def test_a_copied_context_on_another_thread_cannot_hit_or_touch_the_owned_connection(
    created_worlds, journal, monkeypatch,
) -> None:
    run_id, _legacy = created_worlds
    calls = count_uncached(monkeypatch)
    with journal._read() as connection:
        row = world_row(connection, run_id)
        assert runs.validated_run_world(connection, row).run_id == run_id
        inherited = copy_context()

        def in_other_thread():
            try:
                proof = snapshots._read_snapshot_proofs(connection)
            except Exception as exc:
                return "accessor touched foreign connection", exc
            try:
                outcome = runs.validated_run_world(connection, row)
            except Exception as exc:
                outcome = exc
            return proof, outcome

        with ThreadPoolExecutor(max_workers=1) as executor:
            proof, outcome = executor.submit(inherited.run, in_other_thread).result(timeout=5)
        assert proof is None
        assert isinstance(outcome, sqlite3.ProgrammingError)
        assert connection_counts(calls, connection) == {run_id: 2}
        assert runs.validated_run_world(connection, row).run_id == run_id
        assert connection_counts(calls, connection) == {run_id: 2}


def test_a_write_transaction_never_owns_world_reuse(created_worlds, journal, monkeypatch) -> None:
    run_id, _legacy = created_worlds
    calls = count_uncached(monkeypatch)
    with journal._txn() as connection:
        assert connection.in_transaction
        assert snapshots._read_snapshot_proofs(connection) is None
        row = world_row(connection, run_id)
        assert runs.validated_run_world(connection, row).run_id == run_id
        assert runs.validated_run_world(connection, row).run_id == run_id
        assert connection_counts(calls, connection) == {run_id: 2}


def test_complete_open_audit_still_refuses_a_corrupt_nonworld_fact(created_worlds, journal) -> None:
    run_id, _legacy = created_worlds
    produced = next(event for event in journal.events(run_id) if event.kind == "NodeCompleted")
    with sqlite3.connect(journal._db_path) as writer:
        writer.execute(
            "UPDATE events SET payload = ? WHERE run_id = ? AND seq = ?",
            (json.dumps({"rewritten": True}), run_id, produced.seq),
        )
    with pytest.raises(JournalDamaged):
        SqliteJournal(journal._db_path)


@pytest.fixture
def manifest_worlds(journal):
    """Three runs whose retained manifests are distinct texts."""
    identifiers = [RunId(f"run-manifest-identity-{label}") for label in "ABC"]
    for label, run_id in zip("ABC", identifiers, strict=True):
        create_test_run(journal, run_id, inputs={"label": label})
    with journal._read() as connection:
        texts = [row[0] for row in connection.execute("SELECT manifest_json FROM manifests")]
    assert len(set(texts)) == 3
    return identifiers


def count_identities(monkeypatch):
    calls = Counter()
    original = runs._manifest_identity

    def counted(raw):
        calls[raw] += 1
        return original(raw)

    monkeypatch.setattr(runs, "_manifest_identity", counted)
    return calls


def test_one_snapshot_computes_each_manifest_identity_once(
    manifest_worlds, journal, monkeypatch,
) -> None:
    a, b, c = manifest_worlds
    calls = count_identities(monkeypatch)
    with journal._read() as connection:
        proofs = snapshots._read_snapshot_proofs(connection)
        # A, B, A evicts and re-proves A's world; C then meets every manifest.
        for run_id in (a, b, a, c, a):
            proven = runs.validated_run_world(connection, world_row(connection, run_id))
            assert proven.run_id == run_id
        assert calls and set(calls.values()) == {1}
        assert len(proofs.manifest_identities) == len(calls)
    assert proofs.manifest_identities == {}


def test_no_manifest_identity_survives_its_snapshot(manifest_worlds, journal, monkeypatch) -> None:
    a, b, _c = manifest_worlds
    calls = count_identities(monkeypatch)
    with journal._read() as connection:
        proofs = snapshots._read_snapshot_proofs(connection)
        runs.validated_run_world(connection, world_row(connection, a))
        warmed = sum(calls.values())
        assert warmed and proofs.manifest_identities
    assert proofs.manifest_identities == {}
    with journal._read() as connection:
        runs.validated_run_world(connection, world_row(connection, a))
    assert sum(calls.values()) == 2 * warmed

    # An unrelated manifest corrupted between views is refused as it always was.
    with sqlite3.connect(journal._db_path) as writer:
        writer.execute(
            "UPDATE manifests SET manifest_json = '{' WHERE manifest_hash ="
            " (SELECT manifest_hash FROM runs WHERE run_id = ?)", (b,),
        )
    with journal._read() as connection, pytest.raises(
        JournalDamaged, match="more than one durable identity",
    ):
        runs.validated_run_world(connection, world_row(connection, a))


def test_own_dml_and_write_transactions_never_use_remembered_identities(
    manifest_worlds, journal, monkeypatch,
) -> None:
    a, b, _c = manifest_worlds
    calls = count_identities(monkeypatch)
    connection = journal._connect()
    try:
        with snapshots.read_snapshot(connection):
            proofs = snapshots._read_snapshot_proofs(connection)
            runs.validated_run_world(connection, world_row(connection, a))
            warmed = sum(calls.values())
            assert warmed and proofs.manifest_identities
            # Same bytes, but connection-local DML ends all reuse in this view.
            connection.execute(
                "UPDATE manifests SET manifest_json = manifest_json WHERE manifest_hash ="
                " (SELECT manifest_hash FROM runs WHERE run_id = ?)", (b,),
            )
            for round_ in (2, 3):
                runs.validated_run_world(connection, world_row(connection, a))
                assert sum(calls.values()) == round_ * warmed
            assert proofs.disabled is True and proofs.manifest_identities == {}
    finally:
        connection.close()
    calls.clear()
    with journal._txn() as connection:
        for round_ in (1, 2):
            runs.validated_run_world(connection, world_row(connection, a))
            assert sum(calls.values()) == round_ * warmed


class RecordingConnection(sqlite3.Connection):
    """Exposes the SQL functions a projector registers on this connection."""

    def create_function(self, name, narg, func, **kwargs):
        self.__dict__.setdefault("functions", {})[name] = func
        return super().create_function(name, narg, func, **kwargs)


def test_unencodable_or_non_text_manifest_values_bypass_a_warm_memo(
    manifest_worlds, journal, monkeypatch,
) -> None:
    a, b, _c = manifest_worlds
    real = runs._manifest_identity
    monkeypatch.setattr(sqlite3, "connect", functools.partial(sqlite3.connect,
                                                              factory=RecordingConnection))
    with journal._read() as connection:
        proofs = snapshots._read_snapshot_proofs(connection)
        row = world_row(connection, a)
        valid = connection.execute(
            "SELECT manifest_json FROM manifests WHERE manifest_hash = ?", (row["manifest_hash"],),
        ).fetchone()[0]
        runs.validated_run_world(connection, row)
        warm = dict(proofs.manifest_identities)
        assert warm
        identity = connection.functions["constructicon_manifest_identity"]
        calls = count_identities(monkeypatch)
        for raw in (valid.encode("utf-8"), 7, None, valid[:-1] + "\ud800" + valid[-1:],
                    valid.replace('"', '"\ud800', 1)):
            assert identity(raw) == real(raw)
        assert len(calls) == 5 and proofs.manifest_identities == warm
    # A stored non-text unrelated manifest is refused exactly as before.
    with sqlite3.connect(journal._db_path) as writer:
        writer.execute(
            "UPDATE manifests SET manifest_json = CAST(manifest_json AS BLOB) WHERE manifest_hash ="
            " (SELECT manifest_hash FROM runs WHERE run_id = ?)", (b,),
        )
    with journal._read() as connection, pytest.raises(
        JournalDamaged, match="more than one durable identity",
    ):
        runs.validated_run_world(connection, world_row(connection, a))


def manifest_key_and_text(journal, run_id):
    with journal._read() as connection:
        return tuple(connection.execute(
            "SELECT m.manifest_hash, m.manifest_json FROM manifests AS m"
            " JOIN runs AS r ON r.manifest_hash = m.manifest_hash WHERE r.run_id = ?", (run_id,),
        ).fetchone())


def retained(journal, key):
    with journal._read() as connection:
        return runs.retained_manifest(connection, manifest_hash=Digest(key), fact="probe manifest")


def test_a_manifest_under_a_wrong_key_is_found_by_its_content_and_refused(
    manifest_worlds, journal,
) -> None:
    a, _b, _c = manifest_worlds
    key, _text = manifest_key_and_text(journal, a)
    with sqlite3.connect(journal._db_path) as writer:
        writer.execute("UPDATE manifests SET manifest_hash = ? WHERE"
                       " manifest_hash = ?", ("sha256:" + "0" * 64, key))
    # Without the content-identity match this would be the missing-row refusal.
    with pytest.raises(JournalDamaged, match="probe manifest is not a valid durable manifest"):
        retained(journal, key)


def test_a_row_at_its_key_with_another_manifests_text_is_selected_and_refused(
    manifest_worlds, journal,
) -> None:
    a, b, _c = manifest_worlds
    key, _text = manifest_key_and_text(journal, a)
    _other_key, other_text = manifest_key_and_text(journal, b)
    with sqlite3.connect(journal._db_path) as writer:
        writer.execute("UPDATE manifests SET manifest_json = ? WHERE manifest_hash = ?",
                       (other_text, key))
    # Without the relational-key match this would be the missing-row refusal.
    with pytest.raises(JournalDamaged, match="probe manifest is not a valid durable manifest"):
        retained(journal, key)


def test_a_relocated_copy_of_a_manifest_is_a_second_durable_identity(
    manifest_worlds, journal,
) -> None:
    a, _b, _c = manifest_worlds
    key, text = manifest_key_and_text(journal, a)
    assert retained(journal, key)[1] == text
    with sqlite3.connect(journal._db_path) as writer:
        writer.execute("INSERT INTO manifests (manifest_hash, manifest_json) VALUES (?, ?)",
                       ("sha256:" + "1" * 64, text))
    with pytest.raises(JournalDamaged, match="probe manifest has more than one durable identity"):
        retained(journal, key)


def test_a_failed_manifest_identity_is_never_remembered(
    manifest_worlds, journal, monkeypatch,
) -> None:
    a, _b, _c = manifest_worlds
    monkeypatch.setattr(sqlite3, "connect", functools.partial(sqlite3.connect,
                                                              factory=RecordingConnection))
    with journal._read() as connection:
        proofs = snapshots._read_snapshot_proofs(connection)
        runs.validated_run_world(connection, world_row(connection, a))
        warm = dict(proofs.manifest_identities)
        identity = connection.functions["constructicon_manifest_identity"]
        calls = count_identities(monkeypatch)
        for _ in range(3):
            assert identity("{") is None
        assert calls == Counter({"{": 3})
        assert proofs.manifest_identities == warm


def visible_store(connection):
    """Every manifest row and every schema object, main and TEMP alike."""
    return (
        connection.execute("SELECT rowid, * FROM manifests ORDER BY rowid").fetchall(),
        connection.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name").fetchall(),
        connection.execute("SELECT type, name FROM sqlite_temp_master ORDER BY name").fetchall(),
    )


def write_through_blob(connection, rowid):
    with connection.blobopen("manifests", "manifest_json", rowid) as blob:
        blob.write(b"X")


REWRITE = "UPDATE manifests SET manifest_json = 'rewritten' WHERE rowid = ?"


@pytest.mark.parametrize("write", [
    pytest.param(lambda c, rowid: c.execute(REWRITE, (rowid,)), id="update"),
    # Left undrained: a pending RETURNING write is invisible to the change counter.
    pytest.param(lambda c, rowid: c.execute(REWRITE + " RETURNING rowid", (rowid,)),
                 id="returning"),
    pytest.param(lambda c, _: c.execute("CREATE TEMP TABLE manifests (manifest_json TEXT)"),
                 id="temp-shadow"),
    pytest.param(write_through_blob, id="blob"),
    pytest.param(lambda c, _: c.execute("DROP TABLE manifests"), id="drop"),
])
def test_every_write_inside_a_journal_read_is_refused_by_sqlite(
    manifest_worlds, journal, write,
) -> None:
    with journal._read() as connection:
        rowid = connection.execute("SELECT min(rowid) FROM manifests").fetchone()[0]
        before = visible_store(connection)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            write(connection, rowid)
        assert visible_store(connection) == before


def test_the_open_time_audit_runs_on_a_query_only_connection(
    manifest_worlds, journal, monkeypatch,
) -> None:
    seen = []
    audit = SqliteJournal._validate_v7_fact_inventory

    def recording(connection, **kwargs):
        seen.append(connection.execute("PRAGMA query_only").fetchone()[0])
        return audit(connection, **kwargs)

    monkeypatch.setattr(SqliteJournal, "_validate_v7_fact_inventory", staticmethod(recording))
    SqliteJournal(journal._db_path)
    assert seen == [1]


def test_a_write_transaction_still_writes_after_a_journal_read(manifest_worlds, journal) -> None:
    with journal._read() as connection:
        rowid = connection.execute("SELECT min(rowid) FROM manifests").fetchone()[0]
    with journal._txn() as connection:
        connection.execute(REWRITE, (rowid,))
    with journal._read() as connection:
        assert connection.execute(
            "SELECT manifest_json FROM manifests WHERE rowid = ?", (rowid,)
        ).fetchone()[0] == "rewritten"


@pytest.fixture
def attested_creators(journal):
    """Two run-backed attestation creators, so the creator prefilter has real work."""
    creators = [RunId(f"run-attestation-creator-{label}") for label in "AB"]
    for run_id in creators:
        assert mint_run_attestation(journal, run_id, _draft()).created_by_run == run_id
    return creators


def count_creator_proofs(monkeypatch):
    calls = []
    original = runs.validated_creator_identity

    def counted(connection, row):
        calls.append(row["creator_id"])
        return original(connection, row)

    monkeypatch.setattr(runs, "validated_creator_identity", counted)
    return calls


def current_creators(connection):
    return {row[0] for row in connection.execute(
        "SELECT constructicon_attestation_current_creator_id(attestation_json) FROM attestations"
    ) if row[0] is not None}


def damaged_creator_manifest(connection, run_id):
    """The creator's manifest key, its exact text, and a rewritten replacement."""
    key, old = connection.execute(
        "SELECT m.manifest_hash, m.manifest_json FROM manifests AS m"
        " JOIN runs AS r ON r.manifest_hash = m.manifest_hash WHERE r.run_id = ?", (run_id,),
    ).fetchone()
    changed = json.loads(old)
    changed["source_graph"]["name"] = "rewritten-creator-manifest"
    return key, old, json.dumps(changed)


REWRITE_MANIFEST = "UPDATE manifests SET manifest_json = ? WHERE manifest_hash = ?"


def damage_externally(journal, run_id):
    with sqlite3.connect(journal._db_path) as writer:
        key, _old, replacement = damaged_creator_manifest(writer, run_id)
        writer.execute(REWRITE_MANIFEST, (replacement, key))


class RegistrationCounter(sqlite3.Connection):
    """Counts every SQL function registration on this connection."""

    def create_function(self, name, narg, func, **kwargs):
        self.__dict__.setdefault("registered", Counter())[name] += 1
        return super().create_function(name, narg, func, **kwargs)


def test_one_snapshot_proves_each_creator_once_across_guard_registrations(
    attested_creators, journal, monkeypatch,
) -> None:
    monkeypatch.setattr(sqlite3, "connect", functools.partial(sqlite3.connect,
                                                              factory=RegistrationCounter))
    proved = count_creator_proofs(monkeypatch)
    uncached = count_uncached(monkeypatch)
    with journal._read() as connection:
        for _ in range(2):
            runs.register_run_origin_guard(connection)
        assert current_creators(connection) == set(attested_creators)
        # Two creators alternate in the one-world memo, so only the flag saves work.
        assert connection_counts(uncached, connection) == Counter(attested_creators)
        assert Counter(proved) == Counter(attested_creators)
        proofs = snapshots._read_snapshot_proofs(connection)
        assert proofs is not None and proofs.creators_proven is True
        for name in ("constructicon_attestation_current_creator_id",
                     "constructicon_attestation_pre_v10", "constructicon_run_world_seal_hash"):
            assert connection.registered[name] == 2
    assert proofs.active is False and proofs.creators_proven is False


def test_every_snapshot_proves_every_creator_again(attested_creators, journal, monkeypatch):
    proved = count_creator_proofs(monkeypatch)
    for round_ in (1, 2):
        with journal._read() as connection:
            assert snapshots._read_snapshot_proofs(connection).creators_proven is False
            runs.register_run_origin_guard(connection)
            runs.register_run_origin_guard(connection)
            assert len(current_creators(connection)) >= 1
        assert Counter(proved) == Counter({run_id: round_ for run_id in attested_creators})


def test_own_write_makes_the_next_registration_prove_and_refuse_a_damaged_creator(
    attested_creators, journal, monkeypatch,
) -> None:
    proved = count_creator_proofs(monkeypatch)
    connection = journal._connect()
    try:
        with snapshots.read_snapshot(connection):
            runs.register_run_origin_guard(connection)
            assert len(current_creators(connection)) >= 1
            assert len(proved) == len(attested_creators)
            proofs = snapshots._read_snapshot_proofs(connection)
            assert proofs is not None and proofs.creators_proven is True
            key, old, replacement = damaged_creator_manifest(connection, attested_creators[0])
            connection.execute(REWRITE_MANIFEST, (replacement, key))
            with pytest.raises(JournalDamaged):
                runs.register_run_origin_guard(connection)
            assert proofs.disabled is True and proofs.creators_proven is False

            # Restoring valid bytes cannot re-enable a view that performed DML.
            connection.execute(REWRITE_MANIFEST, (old, key))
            for _ in range(2):
                before = len(proved)
                runs.register_run_origin_guard(connection)
                assert len(proved) == before + len(attested_creators)
            assert proofs.creators_proven is False
    finally:
        connection.close()


def test_a_failed_creator_prefilter_is_never_remembered(attested_creators, journal, monkeypatch):
    damage_externally(journal, attested_creators[0])
    proved = count_creator_proofs(monkeypatch)
    with journal._read() as connection:
        for round_ in (1, 2):
            with pytest.raises(JournalDamaged):
                runs.register_run_origin_guard(connection)
            assert len(proved) == round_
        assert len(current_creators(connection)) >= 1
        assert snapshots._read_snapshot_proofs(connection).creators_proven is False


def test_a_write_transaction_proves_creators_on_every_registration(
    attested_creators, journal, monkeypatch,
) -> None:
    proved = count_creator_proofs(monkeypatch)
    with journal._txn() as connection:
        assert snapshots._read_snapshot_proofs(connection) is None
        runs.register_run_origin_guard(connection)
        runs.register_run_origin_guard(connection)
        assert len(current_creators(connection)) >= 1
    assert Counter(proved) == Counter({run_id: 2 for run_id in attested_creators})


def test_locked_point_lookup_proves_each_creator_once_per_lookup(
    attested_creators, journal, monkeypatch,
) -> None:
    target, other = attested_creators
    calls = count_uncached(monkeypatch)
    with journal._txn() as connection:
        assert snapshots._read_snapshot_proofs(connection) is None
        first = runs.run_facts_for_id(connection, target)
        assert first is not None and first[0].run_id == target
        assert connection_counts(calls, connection) == Counter(attested_creators)
        first[0].inputs["caller-mutation"] = True
        second = runs.run_facts_for_id(connection, target)
        assert second is not None and second[0].run_id == target
        assert "caller-mutation" not in second[0].inputs
        assert connection_counts(calls, connection) == Counter({target: 2, other: 2})

    with journal._txn() as connection:
        fresh = runs.run_facts_for_id(connection, target)
        assert fresh == second
        assert connection_counts(calls, connection) == Counter(attested_creators)
        assert connection.execute(
            "DELETE FROM durable_fact_seals WHERE family = 'run_world' AND fact_key = ?",
            (other,),
        ).rowcount == 1
        with pytest.raises(JournalDamaged, match=other):
            runs.run_facts_for_id(connection, target)


@pytest.mark.parametrize(("change", "reason"), [
    ("manifest_seal", "manifest"),
    ("rollback", "lost its creator proof transaction"),
])
def test_point_lookup_refuses_a_changed_creator_proof_transaction(
    attested_creators, journal, monkeypatch, change, reason,
) -> None:
    target = attested_creators[0]
    register = runs.register_run_origin_guard

    def register_then_change(connection, *, retain_creator=None):
        creator = register(connection, retain_creator=retain_creator)
        assert creator is not None and creator[1].run_id == target
        if change == "rollback":
            connection.rollback()
        else:
            assert connection.execute(
                "DELETE FROM durable_fact_seals WHERE family = 'manifest' AND fact_key = ?",
                (str(creator[1].manifest.manifest_hash),),
            ).rowcount == 1
        return creator

    monkeypatch.setattr(runs, "register_run_origin_guard", register_then_change)
    with pytest.raises(JournalDamaged, match=reason), journal._txn() as connection:
        runs.run_facts_for_id(connection, target)


def test_creator_proof_does_not_replace_worker_event_fence(attested_creators, journal) -> None:
    target = attested_creators[0]
    lease = start_test_run(journal, target, owner_id="creator-event-fence")
    assert journal.append_event(lease, "BeforeDamage").seq == 2
    with journal._txn() as connection:
        assert connection.execute(
            "DELETE FROM events WHERE run_id = ? AND seq = 1",
            (target,),
        ).rowcount == 1
    with pytest.raises(JournalDamaged, match=r"event sequence history.*allocation fence"):
        journal.append_event(lease, "MustNotBeWritten")
    with journal._read() as connection:
        assert connection.execute(
            "SELECT next_event_seq FROM runs WHERE run_id = ?", (target,),
        ).fetchone()[0] == 2


def test_an_external_write_between_snapshots_is_refused_by_the_next_one(
    attested_creators, journal,
) -> None:
    # Both views use the SAME connection, so nothing may outlive the first view.
    connection = journal._connect()
    try:
        with snapshots.read_snapshot(connection):
            runs.register_run_origin_guard(connection)
            assert len(current_creators(connection)) >= 1
            assert snapshots._read_snapshot_proofs(connection).creators_proven is True
        damage_externally(journal, attested_creators[0])
        with snapshots.read_snapshot(connection), pytest.raises(JournalDamaged):
            runs.register_run_origin_guard(connection)
    finally:
        connection.close()
