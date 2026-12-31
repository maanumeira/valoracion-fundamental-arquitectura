"""Isolated adapter protocols and fail-closed monthly budget guard (ADR-002, ADR-004)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol, TypeVar

from contracts.quantitative import AnnualStatement, CompanyIdentity

T = TypeVar("T")


class BudgetExceededError(RuntimeError):
    """Raised before calling an external LLM when the monthly cap would be breached."""


@dataclass(frozen=True, slots=True)
class UsageRecord:
    """Audit entry persisted for every LLM call attempt (succeeded or failed)."""

    operation: str
    estimated_cost_usd: Decimal
    succeeded: bool


class MarketDataPort(Protocol):
    """Single boundary for fetching normalized company metadata and financial statements."""

    def fetch_identity(self, isin: str) -> CompanyIdentity: ...

    def fetch_latest_annual_statement(self, isin: str) -> AnnualStatement: ...


class QualitativeLLMPort(Protocol):
    """Single boundary for qualitative synthesis; never receives computed valuation outputs."""

    def synthesize_brief(
        self,
        prompt_context: Mapping[str, str],
    ) -> tuple[Mapping[str, Any], frozenset[str]]: ...


class MonthlyBudgetGuard:
    """Fail-closed in-application budget check before invoking an LLM provider (ADR-004)."""

    def __init__(self, monthly_cap_usd: Decimal) -> None:
        if monthly_cap_usd <= 0:
            raise ValueError("monthly_cap_usd must be positive")
        self._monthly_cap_usd = monthly_cap_usd
        self._ledger: list[UsageRecord] = []

    @property
    def spent_usd(self) -> Decimal:
        return sum((entry.estimated_cost_usd for entry in self._ledger), Decimal("0"))

    @property
    def ledger(self) -> tuple[UsageRecord, ...]:
        return tuple(self._ledger)

    def execute(
        self,
        *,
        operation: str,
        worst_case_cost_usd: Decimal,
        call: Callable[[], T],
    ) -> T:
        """Verify budget headroom atomically before calling the provider and log every attempt."""
        if worst_case_cost_usd < 0:
            raise ValueError("worst_case_cost_usd cannot be negative")

        if self.spent_usd + worst_case_cost_usd > self._monthly_cap_usd:
            raise BudgetExceededError(
                f"Operation '{operation}' blocked: spent={self.spent_usd} + "
                f"worst_case={worst_case_cost_usd} exceeds cap={self._monthly_cap_usd}"
            )

        try:
            result = call()
        except Exception:
            self._ledger.append(
                UsageRecord(
                    operation=operation,
                    estimated_cost_usd=worst_case_cost_usd,
                    succeeded=False,
                )
            )
            raise

        self._ledger.append(
            UsageRecord(
                operation=operation,
                estimated_cost_usd=worst_case_cost_usd,
                succeeded=True,
            )
        )
        return result
