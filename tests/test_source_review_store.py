"""Exercise withdrawal through the production store and a portable OS double."""

from dataclasses import replace

import pytest

from constructicon.api.source_review_operator import store_pin
from constructicon.api.source_review_store import DedicatedSourceStore, SourceStoreWithdrawal
from constructicon.core.errors import ContractViolation
from constructicon.core.identity import digest
from constructicon.substrate.executors import operator_store
from constructicon.substrate.executors.operator_store import BindingStore
from tests.operator_store_world import StoreWorld


def test_source_store_withdrawal_disables_bound_provider(tmp_path, monkeypatch):
    world = StoreWorld(tmp_path)
    world.exclusive = True
    world.install(monkeypatch)
    store = BindingStore(world.root, world.key, world.sealed)
    dedicated = DedicatedSourceStore(store, 1)
    provider = store_pin(store)
    dedicated.verify(provider)
    with pytest.raises(ContractViolation, match="generation mismatch"):
        DedicatedSourceStore(store, 2).verify(provider)
    with pytest.raises(ContractViolation, match="provider store mismatch"):
        dedicated.verify(store_pin(BindingStore(world.root / "other", world.key, world.sealed)))

    receipt = dedicated.withdraw()

    assert receipt == SourceStoreWithdrawal(
        1,
        str(digest("native-operator-maintenance", 1, {"key": world.key, "generation_floor": 1})),
    )
    assert world.events.count("lock") == 2
    assert world.events.count("replace") == 1
    assert world.holder is None
    with pytest.raises(ContractViolation, match="selection"):
        dedicated.verify(provider)
    assert not world.credential_opens


@pytest.mark.parametrize("fault", ["activation", "floor", "publication", "replacement", "lock"])
def test_source_store_readback_refuses_drift_after_release(tmp_path, monkeypatch, fault):
    world = StoreWorld(tmp_path)
    world.exclusive = True
    world.install(monkeypatch)
    original_open = world._opened

    def opened_after_release(*args):
        if world.events.count("lock") == 1 and world.holder is None:
            if fault == "activation":
                world.activate(1)
            elif fault == "floor":
                world.withdraw(2)
            elif fault == "publication":
                world.write_descriptor(2)
            elif fault == "replacement":
                world.store = replace(world.store, ino=world.store.ino + 1)
            else:
                world.lock_after = 10**9
        return original_open()

    monkeypatch.setattr(operator_store, "_open_bundle", opened_after_release)
    with pytest.raises(ContractViolation):
        DedicatedSourceStore(world.binding(), 1).withdraw()
    assert world.events.count("replace") == 1
    assert world.lock_attempts == 2
    assert world.holder is None
    assert not world.credential_opens


@pytest.mark.parametrize("fault", ["generation", "replacement", "lock"])
def test_source_store_withdrawal_withholds_receipt_on_drift(tmp_path, monkeypatch, fault):
    world = StoreWorld(tmp_path)
    world.install(monkeypatch)
    if fault == "generation":
        world.write_descriptor(2)
    elif fault == "replacement":
        original_open = world._opened

        def replaced(*args):
            opened = original_open()
            if world.events[-2:] == ["replace", "open"]:
                opened.store_identity = replace(
                    opened.store_identity, ino=opened.store_identity.ino + 1
                )
            return opened

        monkeypatch.setattr(operator_store, "_open_bundle", replaced)
    else:
        world.lock_after = 10**9

    with pytest.raises(ContractViolation):
        DedicatedSourceStore(BindingStore(world.root, world.key, world.sealed), 1).withdraw()
    assert not world.credential_opens
