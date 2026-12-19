"""Operator-store withdrawal evidence for the offline source-review route."""

from dataclasses import dataclass

from constructicon.core.errors import ContractViolation
from constructicon.core.native_operator import operator_binding_digest
from constructicon.substrate.executors.claude_provider import ClaudeOperatorProvider
from constructicon.substrate.executors.operator_store import (
    BindingStore,
    _identity_instance,
    maintain_offline,
)


@dataclass(frozen=True)
class SourceStoreWithdrawal:
    generation_floor: int
    binding_digest: str


@dataclass(frozen=True)
class DedicatedSourceStore:
    """The store reserved exclusively for this offline window.

    The operator must exclude publication and activation for the entire window.
    Maintenance writes withdrawal before it exposes the floor. A subsequent
    drift refusal leaves the reserved store disabled and withholds the receipt.
    """

    binding: BindingStore
    expected_generation: int

    def __post_init__(self) -> None:
        if type(self.expected_generation) is not int or self.expected_generation < 1:
            raise ContractViolation("invalid source store generation")

    def verify(self, provider: ClaudeOperatorProvider) -> None:
        if (
            provider.binding_store is not self.binding
            or provider.identity.store != self.binding.sealed
        ):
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
            return SourceStoreWithdrawal(held.generation_floor, str(check.binding_digest))
