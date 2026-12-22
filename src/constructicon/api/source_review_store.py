"""Operator-store withdrawal evidence for the source-review route."""

from __future__ import annotations

from dataclasses import dataclass

from constructicon.api.source_review_operator import store_pin
from constructicon.core.errors import ContractViolation
from constructicon.core.native_operator import operator_binding_digest
from constructicon.substrate.executors import operator_store
from constructicon.substrate.executors.operator_store import (
    BindingStore,
    _anchor_is_current,
    _close_opened,
    _current_withdrawal,
    _identity_instance,
    _open_offline,
    _require_same_objects,
    maintain_offline,
)


@dataclass(frozen=True)
class SourceStoreWithdrawal:
    generation_floor: int
    binding_digest: str


@dataclass(frozen=True)
class DedicatedSourceStore:
    """The store reserved exclusively for this window.

    The operator must exclude publication and activation for the entire window.
    Maintenance writes withdrawal before it exposes the floor. The receipt
    requires an independent read under a new lock after maintenance exits.
    """

    binding: BindingStore
    expected_generation: int

    def __post_init__(self) -> None:
        if type(self.expected_generation) is not int or self.expected_generation < 1:
            raise ContractViolation("invalid source store generation")

    def verify(self, observed: str) -> None:
        if observed != store_pin(self.binding):
            raise ContractViolation("source review provider store mismatch")
        opened = self.binding.open_candidate()
        try:
            expected = operator_binding_digest(
                self.binding.key, self.expected_generation,
                _identity_instance(opened.store_identity),
            )
            if expected != self.binding.sealed.operator_binding_digest:
                raise ContractViolation("source review store generation mismatch")
        finally:
            self.binding.close_candidate(opened)

    def withdraw(self, *, wait_s: float = 0) -> SourceStoreWithdrawal:
        with maintain_offline(self.binding.root, self.binding.key, wait_s=wait_s) as held:
            check = held.check()
            if held.generation_floor != self.expected_generation:
                raise ContractViolation("source store withdrawal generation mismatch")
            original = held._opened

        refusal = "source store withdrawal readback unavailable"
        current = _open_offline(self.binding.root, self.binding.key, wait_s, refusal)
        try:
            _require_same_objects(current, original)
            _anchor_is_current(current, self.binding.key, after_reboot=False)
            self.check_generation(current)
            withdrawal = _current_withdrawal(current, self.binding.key)
            if withdrawal.generation_floor != self.expected_generation:
                raise ContractViolation("source store withdrawal generation mismatch")
        except (OSError, ValueError) as exc:
            raise ContractViolation(refusal) from exc
        finally:
            _close_opened(current)
        return SourceStoreWithdrawal(withdrawal.generation_floor, str(check.binding_digest))

    def check_generation(self, opened: operator_store.OpenedBundle) -> None:
        name = f"{self.expected_generation}.json"
        names = operator_store._descriptor_names(opened)
        if not names or names[-1] != name:
            raise ContractViolation("source store generation mismatch")
        descriptor = operator_store._descriptor(operator_store._read_metadata(opened, name))
        operator_store._check_descriptor(
            opened, descriptor, key=self.binding.key, generation=self.expected_generation,
            sealed=self.binding.sealed,
        )
