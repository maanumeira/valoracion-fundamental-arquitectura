"""Isolated adapter protocols and fail-closed monthly budget guard (ADR-002, ADR-004)."""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Protocol, TypeVar

from contracts.quantitative import AnnualStatement, CompanyIdentity

T = TypeVar("T")


class BudgetExceededError(RuntimeError):
    """Raised before calling an external LLM when the monthly cap would be breached."""


class QualitativeProviderError(RuntimeError):
    """Raised by a QualitativeLLMPort adapter when the upstream provider fails."""


@dataclass(frozen=True, slots=True)
class UsageRecord:
    """Audit entry persisted for every LLM call attempt (succeeded or failed)."""

    operation: str
    month: str
    recorded_on: date
    estimated_cost_usd: Decimal
    max_input_tokens: int
    max_output_tokens: int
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


def _require_finite_decimal(name: str, value: Decimal) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError(f"{name} must be a finite Decimal")


class MonthlyBudgetGuard:
    """Thread-safe, fail-closed monthly budget guard using reserve-before-call semantics.

    In production this pairs with a PostgreSQL transaction/lock on the usage ledger;
    here ``threading.Lock`` + in-flight reservation enforces the exact same invariant
    without holding the lock during external provider I/O.
    """

    def __init__(self, monthly_cap_usd: Decimal) -> None:
        _require_finite_decimal("monthly_cap_usd", monthly_cap_usd)
        if monthly_cap_usd <= 0:
            raise ValueError("monthly_cap_usd must be strictly positive")
        self._monthly_cap_usd = monthly_cap_usd
        self._lock = threading.Lock()
        self._ledger: list[UsageRecord] = []
        self._in_flight_by_month: dict[str, Decimal] = {}

    def spent_usd(self, month: str | None = None) -> Decimal:
        """Return total recorded spend across all months or for a specific ``YYYY-MM`` month."""
        with self._lock:
            return self._spent_unlocked(month)

    def _spent_unlocked(self, month: str | None) -> Decimal:
        return sum(
            (
                entry.estimated_cost_usd
                for entry in self._ledger
                if month is None or entry.month == month
            ),
            Decimal("0"),
        )

    @property
    def ledger(self) -> tuple[UsageRecord, ...]:
        with self._lock:
            return tuple(self._ledger)

    def execute(
        self,
        *,
        operation: str,
        as_of: date,
        worst_case_cost_usd: Decimal,
        call: Callable[[], T],
        max_input_tokens: int = 4000,
        max_output_tokens: int = 1500,
    ) -> T:
        """Reserve worst-case headroom atomically before invoking the provider and log outcome."""
        _require_finite_decimal("worst_case_cost_usd", worst_case_cost_usd)
        if worst_case_cost_usd < 0:
            raise ValueError("worst_case_cost_usd cannot be negative")
        if max_input_tokens < 0 or max_output_tokens < 0:
            raise ValueError("token ceilings cannot be negative")

        month_key = as_of.strftime("%Y-%m")

        with self._lock:
            committed = self._spent_unlocked(month_key) + self._in_flight_by_month.get(
                month_key, Decimal("0")
            )
            if committed + worst_case_cost_usd > self._monthly_cap_usd:
                raise BudgetExceededError(
                    f"Operation '{operation}' blocked for {month_key}: "
                    f"committed={committed} + worst_case={worst_case_cost_usd} "
                    f"exceeds cap={self._monthly_cap_usd}"
                )
            self._in_flight_by_month[month_key] = (
                self._in_flight_by_month.get(month_key, Decimal("0")) + worst_case_cost_usd
            )

        succeeded = False
        try:
            result = call()
            succeeded = True
            return result
        finally:
            with self._lock:
                remaining = (
                    self._in_flight_by_month.get(month_key, Decimal("0")) - worst_case_cost_usd
                )
                if remaining <= 0:
                    self._in_flight_by_month.pop(month_key, None)
                else:
                    self._in_flight_by_month[month_key] = remaining

                self._ledger.append(
                    UsageRecord(
                        operation=operation,
                        month=month_key,
                        recorded_on=as_of,
                        estimated_cost_usd=worst_case_cost_usd,
                        max_input_tokens=max_input_tokens,
                        max_output_tokens=max_output_tokens,
                        succeeded=succeeded,
                    )
                )
