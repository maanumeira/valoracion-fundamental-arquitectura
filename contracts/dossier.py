"""Read-only composition and end-to-end orchestration of the company dossier (ADR-001)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from contracts.ports import (
    BudgetExceededError,
    MarketDataPort,
    MonthlyBudgetGuard,
    QualitativeLLMPort,
    QualitativeProviderError,
)
from contracts.qualitative import (
    InsufficientGroundedDataError,
    QualitativeBrief,
    validate_and_filter_brief,
)
from contracts.quantitative import (
    CompanyIdentity,
    QuantitativeSnapshot,
    compute_quantitative_snapshot,
)


def build_qualitative_prompt_context(identity: CompanyIdentity, today: date) -> dict[str, str]:
    """Build the minimal prompt payload for qualitative research.

    Accepts ``CompanyIdentity`` exclusively (never ``QuantitativeSnapshot``) so computed
    financial figures cannot leak into LLM prompts.
    """
    return {
        "as_of": today.isoformat(),
        "isin": identity.isin or "not available",
        "ticker": identity.ticker or "not available",
        "name": identity.name or "not available",
        "sector": identity.sector or "not available",
        "country": identity.country or "not available",
    }


@dataclass(frozen=True, slots=True)
class CompanyDossier:
    """Unified auditable view where quantitative and qualitative layers never cross-contaminate."""

    quantitative: QuantitativeSnapshot
    qualitative: QualitativeBrief | None = None
    qualitative_error: str | None = None

    @property
    def has_newer_financials(self) -> bool:
        """Signal when newer annual accounts exist than the brief's reference fiscal year."""
        if self.qualitative is None:
            return False
        if self.qualitative.reference_fiscal_year is None:
            return True
        return self.quantitative.fiscal_year > self.qualitative.reference_fiscal_year


def build_company_dossier(
    *,
    isin: str,
    as_of: date,
    market_data: MarketDataPort,
    llm: QualitativeLLMPort | None = None,
    budget_guard: MonthlyBudgetGuard | None = None,
    worst_case_cost_usd: Decimal = Decimal("0.023"),
) -> CompanyDossier:
    """Orchestrate quantitative valuation and optional grounded LLM synthesis.

    Any failure in the qualitative layer (budget cap, provider error, or insufficient
    grounded claims) degrades gracefully without ever failing or mutating the
    quantitative snapshot.
    """
    identity = market_data.fetch_identity(isin)
    statement = market_data.fetch_latest_annual_statement(isin)
    quantitative = compute_quantitative_snapshot(identity, statement, as_of)

    if llm is None:
        return CompanyDossier(quantitative=quantitative)

    prompt_context = build_qualitative_prompt_context(identity, as_of)

    try:
        if budget_guard is not None:
            raw_payload, allowed_urls = budget_guard.execute(
                operation="qualitative_brief",
                as_of=as_of,
                worst_case_cost_usd=worst_case_cost_usd,
                call=lambda: llm.synthesize_brief(prompt_context),
            )
        else:
            raw_payload, allowed_urls = llm.synthesize_brief(prompt_context)

        brief = validate_and_filter_brief(
            raw_payload,
            allowed_urls=allowed_urls,
            isin=identity.isin,
            reference_fiscal_year=statement.fiscal_year,
            today=as_of,
        )
    except (
        BudgetExceededError,
        InsufficientGroundedDataError,
        QualitativeProviderError,
        OSError,
        RuntimeError,
    ) as exc:
        return CompanyDossier(
            quantitative=quantitative,
            qualitative=None,
            qualitative_error=str(exc),
        )

    return CompanyDossier(quantitative=quantitative, qualitative=brief)
