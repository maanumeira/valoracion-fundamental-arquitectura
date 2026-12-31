"""Read-only composition of deterministic valuation and grounded qualitative context (ADR-001)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from contracts.qualitative import QualitativeBrief
from contracts.quantitative import CompanyIdentity, QuantitativeSnapshot


def build_qualitative_prompt_context(identity: CompanyIdentity, today: date) -> dict[str, str]:
    """Build the minimal prompt payload for qualitative research.

    Accepts ``CompanyIdentity`` exclusively (never ``QuantitativeSnapshot``) so computed
    financial figures cannot leak into LLM prompts.
    """
    return {
        "as_of": today.isoformat(),
        "isin": identity.isin,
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

    @property
    def has_newer_financials(self) -> bool:
        """Signal when newer annual accounts exist than the brief's reference fiscal year."""
        if self.qualitative is None:
            return False
        if self.qualitative.reference_fiscal_year is None:
            return True
        return self.quantitative.fiscal_year > self.qualitative.reference_fiscal_year
