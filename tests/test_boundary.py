"""Architectural boundary and determinism tests (ADR-001)."""

from __future__ import annotations

import ast
import unittest
from dataclasses import FrozenInstanceError
from datetime import date
from decimal import Decimal
from pathlib import Path

from contracts.dossier import CompanyDossier, build_qualitative_prompt_context
from contracts.qualitative import QualitativeBrief, RiskClaim, SourceClaim
from contracts.quantitative import (
    AnnualStatement,
    CompanyIdentity,
    compute_quantitative_snapshot,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_IMPORTS_IN_QUANTITATIVE = frozenset(
    {
        "anthropic",
        "httpx",
        "openai",
        "ports",
        "qualitative",
        "requests",
        "urllib",
    }
)


class TestArchitecturalBoundary(unittest.TestCase):
    def setUp(self) -> None:
        self.identity = CompanyIdentity(
            isin="US0000000001",
            ticker="ACME",
            name="ACME Industrial Systems Corp.",
            sector="Industrials",
            country="United States",
        )
        self.statement = AnnualStatement(
            fiscal_year=2025,
            revenue=Decimal("1000000000"),
            operating_income=Decimal("185000000"),
            net_income=Decimal("132000000"),
            free_cash_flow=Decimal("154000000"),
            total_debt=Decimal("310000000"),
            cash_and_equivalents=Decimal("190000000"),
            shares_outstanding=Decimal("50000000"),
            currency="USD",
        )
        self.as_of = date(2026, 12, 15)

    def test_quantitative_module_never_imports_ai_or_network_packages(self) -> None:
        source_path = REPO_ROOT / "contracts" / "quantitative.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8"))

        imported_roots: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_roots.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                for segment in node.module.split("."):
                    imported_roots.add(segment)

        violations = imported_roots & FORBIDDEN_IMPORTS_IN_QUANTITATIVE
        self.assertEqual(
            violations,
            set(),
            f"Forbidden imports found in quantitative engine: {sorted(violations)}",
        )

    def test_quantitative_snapshot_is_immutable(self) -> None:
        snapshot = compute_quantitative_snapshot(self.identity, self.statement, self.as_of)
        with self.assertRaises(FrozenInstanceError):
            snapshot.fcf_per_share = Decimal("999.99")  # type: ignore[misc]

    def test_dossier_quantitative_values_are_invariant_to_qualitative_layer(self) -> None:
        snapshot = compute_quantitative_snapshot(self.identity, self.statement, self.as_of)
        dossier_without_ai = CompanyDossier(quantitative=snapshot, qualitative=None)

        brief = QualitativeBrief(
            isin=self.identity.isin,
            generated_at=self.as_of,
            reference_fiscal_year=2025,
            business=(
                SourceClaim(
                    summary="Reports 25% backlog growth in narrative text.",
                    published_date="2026-02-20",
                    source_name="Annual Report",
                    source_url="https://ir.acme-example.test/filings/annual-report-2025",
                ),
            ),
            sector=(),
            moat=(),
            risks=(
                RiskClaim(
                    risk_name="Supply chain",
                    impact="Component lead times could widen.",
                    horizon="Short term",
                    published_date="2026-02-20",
                    source_name="Annual Report",
                    source_url="https://ir.acme-example.test/filings/annual-report-2025",
                ),
            ),
            discarded_count=0,
        )
        dossier_with_ai = CompanyDossier(quantitative=snapshot, qualitative=brief)

        self.assertEqual(dossier_without_ai.quantitative, dossier_with_ai.quantitative)
        self.assertEqual(dossier_with_ai.quantitative.operating_margin, Decimal("0.1850"))
        self.assertEqual(dossier_with_ai.quantitative.net_debt, Decimal("120000000.00"))
        self.assertEqual(dossier_with_ai.quantitative.fcf_per_share, Decimal("3.08"))

    def test_prompt_context_never_exposes_financial_figures(self) -> None:
        context = build_qualitative_prompt_context(self.identity, self.as_of)
        self.assertEqual(
            set(context.keys()),
            {"as_of", "isin", "ticker", "name", "sector", "country"},
        )
        self.assertNotIn("1000000000", " ".join(context.values()))
        self.assertNotIn("3.08", " ".join(context.values()))


if __name__ == "__main__":
    unittest.main()
