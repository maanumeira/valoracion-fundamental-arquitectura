"""Deterministic quantitative engine contracts (ADR-001).

This module is strictly isolated from the AI layer and from external I/O:
- Uses exact ``Decimal`` arithmetic for all financial ratios.
- Rejects non-finite values (NaN, Infinity) fail-closed.
- Returns frozen (immutable) snapshots.
- Never imports qualitative modules, network clients, or LLM SDKs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

ENGINE_VERSION = "demo-deterministic-1"
_FOUR_DP = Decimal("0.0001")
_TWO_DP = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class CompanyIdentity:
    """Minimal identifying metadata shared safely across layers."""

    isin: str
    ticker: str
    name: str
    sector: str
    country: str


@dataclass(frozen=True, slots=True)
class AnnualStatement:
    """Normalized annual financial statement provided by an isolated market-data adapter."""

    fiscal_year: int
    revenue: Decimal
    operating_income: Decimal
    net_income: Decimal
    free_cash_flow: Decimal
    total_debt: Decimal
    cash_and_equivalents: Decimal
    shares_outstanding: Decimal
    currency: str


@dataclass(frozen=True, slots=True)
class QuantitativeSnapshot:
    """Immutable deterministic metrics derived exclusively from financial statements."""

    identity: CompanyIdentity
    as_of: date
    fiscal_year: int
    currency: str
    operating_margin: Decimal
    net_margin: Decimal
    fcf_margin: Decimal
    net_debt: Decimal
    fcf_per_share: Decimal
    engine_version: str = ENGINE_VERSION


def _require_finite(name: str, value: Decimal) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError(f"{name} must be a finite Decimal")


def _quantize(value: Decimal, precision: Decimal) -> Decimal:
    return value.quantize(precision, rounding=ROUND_HALF_UP)


def compute_quantitative_snapshot(
    identity: CompanyIdentity,
    statement: AnnualStatement,
    as_of: date,
) -> QuantitativeSnapshot:
    """Compute reproducible financial ratios purely from normalized accounting inputs."""
    for field_name, field_value in (
        ("revenue", statement.revenue),
        ("operating_income", statement.operating_income),
        ("net_income", statement.net_income),
        ("free_cash_flow", statement.free_cash_flow),
        ("total_debt", statement.total_debt),
        ("cash_and_equivalents", statement.cash_and_equivalents),
        ("shares_outstanding", statement.shares_outstanding),
    ):
        _require_finite(field_name, field_value)

    if statement.revenue <= 0:
        raise ValueError("revenue must be strictly positive")
    if statement.shares_outstanding <= 0:
        raise ValueError("shares_outstanding must be strictly positive")
    if not isinstance(statement.currency, str) or not statement.currency.strip():
        raise ValueError("currency must be a non-empty string")
    currency = statement.currency.strip()

    operating_margin = _quantize(statement.operating_income / statement.revenue, _FOUR_DP)
    net_margin = _quantize(statement.net_income / statement.revenue, _FOUR_DP)
    fcf_margin = _quantize(statement.free_cash_flow / statement.revenue, _FOUR_DP)
    net_debt = _quantize(statement.total_debt - statement.cash_and_equivalents, _TWO_DP)
    fcf_per_share = _quantize(
        statement.free_cash_flow / statement.shares_outstanding,
        _TWO_DP,
    )

    return QuantitativeSnapshot(
        identity=identity,
        as_of=as_of,
        fiscal_year=statement.fiscal_year,
        currency=currency,
        operating_margin=operating_margin,
        net_margin=net_margin,
        fcf_margin=fcf_margin,
        net_debt=net_debt,
        fcf_per_share=fcf_per_share,
    )
