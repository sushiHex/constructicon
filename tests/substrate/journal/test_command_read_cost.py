"""A bounded command read proves the rows it returns, not the whole store.

Every read on the control store ran the full command-claim inventory first, and
that inventory decodes and phase-proves each retained command in turn. So a
lookup for one key, on the recovery pump's hot loop, paid for every command the
store had ever held — and the bill grew with the store rather than with the
answer.

The law is pinned here by counting, not by timing: a bounded read projects a
number of commands that does not move when the store gets bigger. What it keeps
is the erasure defence, because a bounded read's answer can depend on a row's
absence — that check is wholly in SQL and proves nothing by projecting.
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import cast

import pytest

from constructicon.core.control import (
    OPERATE_SCOPE,
    AuthenticatedActor,
    command_id_for,
    command_request_hash,
)
from constructicon.core.errors import JournalDamaged
from constructicon.core.identity import JsonValue
from constructicon.substrate.journal import _sqlite_base, _sqlite_commands
from constructicon.substrate.journal.sqlite import SqliteJournal

ACTOR = AuthenticatedActor(
    actor_id="static:read-cost",
    auth_method="static",
    scopes=frozenset({OPERATE_SCOPE}),
)


def _claim(journal: SqliteJournal, key: str) -> str:
    request: JsonValue = {"key": key}
    result = journal.claim_command(
        actor=ACTOR,
        operation="runs_cancel",
        idempotency_key=key,
        request_hash=command_request_hash(request),
        request=request,
        owner_id="test:read-cost",
        ttl_s=3600,
    )
    assert result.claim is not None
    journal.store_command_plan(result.claim, {"kind": "cancel", "key": key})
    return result.claim.command_id


def _projections_for_one_lookup(
    monkeypatch: pytest.MonkeyPatch,
    journal: SqliteJournal,
) -> int:
    """How many commands one bounded lookup decodes."""

    original = _sqlite_commands.command_from_row
    counted = 0

    def counting(row: object):  # type: ignore[no-untyped-def]
        nonlocal counted
        counted += 1
        return original(row)  # type: ignore[arg-type]

    monkeypatch.setattr(_sqlite_commands, "command_from_row", counting)
    try:
        journal.latest_command_key(operation="runs_cancel")
    finally:
        monkeypatch.undo()
    return counted


def test_one_bounded_lookup_costs_the_same_however_many_commands_are_stored(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The bound is what matters, not its value: it must not move with N."""

    journal = SqliteJournal(tmp_path / "command-read-cost.db")
    for index in range(4):
        _claim(journal, f"short-{index}")
    early = _projections_for_one_lookup(monkeypatch, journal)

    for index in range(60):
        _claim(journal, f"long-{index}")
    late = _projections_for_one_lookup(monkeypatch, journal)

    assert early == late, (
        f"one lookup decoded {early} commands with a small store and {late} "
        "with a large one; a bounded read is projecting the whole table"
    )
    # And the bound is small: the row this lookup actually returns.
    assert late <= 2


def _hashes_for_one_lookup(
    monkeypatch: pytest.MonkeyPatch,
    journal: SqliteJournal,
) -> int:
    """How many command claim hashes one bounded lookup derives, in SQL or out."""

    original = _sqlite_commands._command_claim_fact_hash_from_values
    counted = 0

    def counting(*values: object):  # type: ignore[no-untyped-def]
        nonlocal counted
        counted += 1
        return original(*values)  # type: ignore[arg-type]

    monkeypatch.setattr(
        _sqlite_commands,
        "_command_claim_fact_hash_from_values",
        counting,
    )
    try:
        journal.latest_command_key(operation="runs_cancel")
    finally:
        monkeypatch.undo()
    return counted


def test_one_bounded_lookup_rehashes_the_same_however_many_commands_are_stored(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The other half of the same bill: the whole-table re-hash, done in SQL."""

    journal = SqliteJournal(tmp_path / "command-read-hash.db")
    for index in range(4):
        _claim(journal, f"short-{index}")
    early = _hashes_for_one_lookup(monkeypatch, journal)

    for index in range(60):
        _claim(journal, f"long-{index}")
    late = _hashes_for_one_lookup(monkeypatch, journal)

    assert early == late, (
        f"one lookup hashed {early} claims with a small store and {late} with a "
        "large one; a bounded read is re-hashing the whole table"
    )
    assert late <= 2


def test_a_bounded_lookup_still_refuses_an_erased_command(
    tmp_path: Path,
) -> None:
    """The cheap half of the inventory is the half that had to stay.

    Erasing the newest command of an operation would otherwise hand the next
    key derivation an older one, and a spent key could be spent again. The seal
    the erased row leaves behind is what says so, and finding it is a join.
    """

    database = tmp_path / "command-read-erasure.db"
    journal = SqliteJournal(database)
    _claim(journal, "kept")
    erased = _claim(journal, "erased")

    with journal._txn() as connection:
        connection.execute("DELETE FROM commands WHERE command_id = ?", (erased,))

    with pytest.raises(JournalDamaged, match="missing or precedes its sealed phase"):
        journal.latest_command_key(operation="runs_cancel")


# One lookup by id selects by two keys: the relational `command_id` column and
# the identity derived from the row's own (actor, operation, key). A row whose
# identity cannot be derived at all is selected by every lookup, because nothing
# can say it is not the command asked for. These pin what that selection feeds.

# The selector `command_for_id` used before it asked the derived identity once.
# Kept verbatim as the reference the current selector must agree with.
_REFERENCE_SELECTOR = (
    "SELECT * FROM commands WHERE command_id = ?"
    " OR constructicon_command_id(actor_id, operation, idempotency_key) = ?"
    " OR constructicon_command_id(actor_id, operation, idempotency_key) IS NULL"
)


def _make_underivable(database: Path, command_id: str) -> None:
    """Store the key as a BLOB: TEXT affinity keeps it, the UDF refuses it."""

    with closing(sqlite3.connect(database)) as connection, connection:
        changed = connection.execute(
            "UPDATE commands SET idempotency_key = CAST(idempotency_key AS BLOB)"
            " WHERE command_id = ?",
            (command_id,),
        ).rowcount
    assert changed == 1


def _rekey(database: Path, command_id: str, wrong: str) -> None:
    with closing(sqlite3.connect(database)) as connection, connection:
        changed = connection.execute(
            "UPDATE commands SET command_id = ? WHERE command_id = ?",
            (wrong, command_id),
        ).rowcount
    assert changed == 1


def _derived_ids(journal: SqliteJournal) -> dict[str, str | None]:
    """Each stored row's relational key, mapped to its derived identity."""

    with closing(journal._connect()) as connection:
        return {
            row["command_id"]: row["derived"]
            for row in connection.execute(
                "SELECT command_id, constructicon_command_id("
                "actor_id, operation, idempotency_key) AS derived FROM commands"
            )
        }


def test_an_underivable_row_makes_every_lookup_by_id_refuse(
    tmp_path: Path,
) -> None:
    """A healthy id finds two candidates; any other id finds the unknowable row."""

    database = tmp_path / "command-underivable.db"
    journal = SqliteJournal(database)
    healthy = _claim(journal, "healthy")
    damaged = _claim(journal, "damaged")
    assert journal.command(healthy) is not None

    _make_underivable(database, damaged)
    derived = _derived_ids(journal)
    assert derived == {healthy: healthy, damaged: None}

    with pytest.raises(JournalDamaged, match="has contradictory durable selectors"):
        journal.command(healthy)
    # For its own key, and for a key no row has, it is the only candidate. The
    # lookup may answer neither "found" nor "absent": the row's proof refuses.
    unprovable = re.escape(f"command row {damaged!r} is not a valid durable record")
    for command_id in (damaged, command_id_for(ACTOR.actor_id, "runs_cancel", "absent")):
        with pytest.raises(JournalDamaged, match=unprovable):
            journal.command(command_id)


def test_a_row_under_a_wrong_relational_key_is_still_found_by_its_identity(
    tmp_path: Path,
) -> None:
    """Rewriting the column hides nothing: the identity still selects the row."""

    database = tmp_path / "command-rekeyed.db"
    journal = SqliteJournal(database)
    original = _claim(journal, "rekeyed")
    wrong = command_id_for(ACTOR.actor_id, "runs_cancel", "never-claimed")
    _rekey(database, original, wrong)
    assert _derived_ids(journal) == {wrong: original}

    # Selected, then refused by the row's own proof, naming the stored key.
    with pytest.raises(
        JournalDamaged,
        match=re.escape(f"command row {wrong!r} is not a valid durable record"),
    ) as refused:
        journal.command(original)
    assert str(refused.value.__cause__) == (
        "command id contradicts its canonical identity"
    )


def test_an_id_no_row_has_is_absent_in_a_healthy_store(
    tmp_path: Path,
) -> None:
    journal = SqliteJournal(tmp_path / "command-absent.db")
    present = _claim(journal, "present")
    absent = command_id_for(ACTOR.actor_id, "runs_cancel", "absent")
    assert _derived_ids(journal) == {present: present}

    assert journal.command(absent) is None


def _derivations_for_one_lookup(
    monkeypatch: pytest.MonkeyPatch,
    journal: SqliteJournal,
    command_id: str,
) -> int:
    """How often one lookup asks SQLite to derive a command identity.

    The UDF is bound when a connection opens, so the counter replaces the
    module function `_connect` registers, before the lookup connects.
    """

    original = _sqlite_base._sqlite_command_id
    counted = 0

    def counting(*values: object) -> str | None:
        nonlocal counted
        counted += 1
        return original(*values)

    monkeypatch.setattr(_sqlite_base, "_sqlite_command_id", counting)
    try:
        journal.command(command_id)
    finally:
        monkeypatch.undo()
    return counted


def test_one_lookup_derives_each_non_matching_identity_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A row that matches neither key costs one derivation, not two."""

    journal = SqliteJournal(tmp_path / "command-derivations.db")
    ids = [_claim(journal, f"row-{index}") for index in range(12)]
    absent = command_id_for(ACTOR.actor_id, "runs_cancel", "absent")
    assert sorted(_derived_ids(journal)) == sorted(ids)

    # Every stored row fails to match an id that no row has.
    assert _derivations_for_one_lookup(monkeypatch, journal, absent) == len(ids)
    # And every row but the one the column matches.
    assert _derivations_for_one_lookup(monkeypatch, journal, ids[5]) == len(ids) - 1


class _RecordingConnection:
    """Delegates to a connection and keeps every statement it was asked."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self.statements: list[tuple[str, tuple[object, ...]]] = []

    def execute(
        self, sql: str, parameters: tuple[object, ...] = ()
    ) -> sqlite3.Cursor:
        self.statements.append((sql, tuple(parameters)))
        return self._connection.execute(sql, parameters)

    def __getattr__(self, name: str) -> object:
        return getattr(self._connection, name)


def _current_selector(journal: SqliteJournal, absent: str) -> tuple[str, int]:
    """The statement `command_for_id` selects with, and how many binds it takes."""

    with closing(journal._connect()) as connection:
        recording = _RecordingConnection(connection)
        found = _sqlite_commands.command_for_id(
            cast(sqlite3.Connection, recording), absent
        )
    assert found is None
    sql, parameters = recording.statements[0]
    assert sql.startswith("SELECT * FROM commands WHERE ")
    assert sql.endswith(" LIMIT 2")
    assert parameters and all(value == absent for value in parameters)
    return sql.removesuffix(" LIMIT 2"), len(parameters)


def _selected(
    connection: sqlite3.Connection,
    sql: str,
    binds: int,
    value: str | None,
) -> set[int]:
    return {
        row["rowid"]
        for row in connection.execute(
            sql.replace("SELECT *", "SELECT rowid", 1), (value,) * binds
        )
    }


def test_the_id_selector_selects_what_the_reference_selector_selected(
    tmp_path: Path,
) -> None:
    """Same rows for five kinds of parameter, the NULL parameter included."""

    database = tmp_path / "command-selector.db"
    journal = SqliteJournal(database)
    healthy = [_claim(journal, f"healthy-{index}") for index in range(3)]
    damaged = _claim(journal, "damaged")
    rekeyed = _claim(journal, "rekeyed")
    absent = command_id_for(ACTOR.actor_id, "runs_cancel", "absent")
    wrong = command_id_for(ACTOR.actor_id, "runs_cancel", "never-claimed")
    sql, binds = _current_selector(journal, absent)

    _make_underivable(database, damaged)
    _rekey(database, rekeyed, wrong)
    assert _derived_ids(journal) == {
        **{command_id: command_id for command_id in healthy},
        damaged: None,
        wrong: rekeyed,
    }

    with closing(journal._connect()) as connection:
        connection.row_factory = sqlite3.Row
        for value in (healthy[1], absent, None, rekeyed, wrong):
            reference = _selected(connection, _REFERENCE_SELECTOR, 2, value)
            current = _selected(connection, sql, binds, value)
            assert current == reference, value
            # Never vacuous: the underivable row is in every reference set.
            assert reference
