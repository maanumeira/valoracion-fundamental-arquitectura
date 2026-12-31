"""Architectural boundary, allowlist AST, and numeric determinism tests (ADR-001)."""

from __future__ import annotations

import ast
import sys
import unittest
from dataclasses import FrozenInstanceError, replace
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
QUANTITATIVE_ALLOWED_STDLIB = frozenset(
    {
        "__future__",
        "dataclasses",
        "datetime",
        "decimal",
        "typing",
    }
)
DISALLOWED_NETWORK_STDLIB = frozenset(
    {
        "asyncio",
        "ftplib",
        "http",
        "imaplib",
        "poplib",
        "smtplib",
        "socket",
        "socketserver",
        "ssl",
        "telnetlib",
        "urllib",
        "xmlrpc",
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

    def test_quantitative_module_uses_strict_pure_stdlib_allowlist(self) -> None:
        source_path = REPO_ROOT / "contracts" / "quantitative.py"
        tree = ast.parse(source_path.read_text(encoding="utf-8"))

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    self.assertIn(
                        root,
                        QUANTITATIVE_ALLOWED_STDLIB,
                        f"Disallowed import '{alias.name}' in quantitative.py",
                    )
            elif isinstance(node, ast.ImportFrom):
                imported_names = [alias.name for alias in node.names]
                self.assertEqual(
                    node.level,
                    0,
                    f"Relative import not allowed in quantitative.py (names={imported_names})",
                )
                self.assertIsNotNone(node.module)
                root = (node.module or "").split(".")[0]
                self.assertIn(
                    root,
                    QUANTITATIVE_ALLOWED_STDLIB,
                    f"Disallowed from-import '{node.module}' in quantitative.py",
                )

    def test_all_contracts_have_zero_third_party_or_network_dependencies(self) -> None:
        allowed_roots = (sys.stdlib_module_names - DISALLOWED_NETWORK_STDLIB) | {
            "__future__",
            "contracts",
        }
        for py_file in sorted((REPO_ROOT / "contracts").rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root = alias.name.split(".")[0]
                        self.assertIn(
                            root,
                            allowed_roots,
                            f"Disallowed third-party or network import '{alias.name}' in "
                            f"{py_file.name}",
                        )
                elif isinstance(node, ast.ImportFrom):
                    self.assertEqual(node.level, 0, f"Relative import in {py_file.name}")
                    root = (node.module or "").split(".")[0]
                    self.assertIn(
                        root,
                        allowed_roots,
                        f"Disallowed third-party or network from-import '{node.module}' in "
                        f"{py_file.name}",
                    )

    def test_quantitative_snapshot_is_immutable(self) -> None:
        snapshot = compute_quantitative_snapshot(self.identity, self.statement, self.as_of)
        with self.assertRaises(FrozenInstanceError):
            snapshot.fcf_per_share = Decimal("999.99")  # type: ignore[misc]

    def test_quantitative_engine_rejects_non_finite_and_non_positive_inputs(self) -> None:
        invalid_cases = [
            replace(self.statement, revenue=Decimal("0")),
            replace(self.statement, revenue=Decimal("-10")),
            replace(self.statement, revenue=Decimal("NaN")),
            replace(self.statement, shares_outstanding=Decimal("0")),
            replace(self.statement, shares_outstanding=Decimal("Infinity")),
            replace(self.statement, free_cash_flow=Decimal("NaN")),
            replace(self.statement, total_debt=Decimal("-Infinity")),
            replace(self.statement, currency=""),
            replace(self.statement, currency="   "),
        ]
        for bad_stmt in invalid_cases:
            with self.subTest(bad_stmt=bad_stmt), self.assertRaises(ValueError):
                compute_quantitative_snapshot(self.identity, bad_stmt, self.as_of)

    def test_quantitative_rounding_uses_round_half_up(self) -> None:
        # 1 / 200 = 0.005 -> FCF per share = 1.005 -> ROUND_HALF_UP => 1.01
        stmt = AnnualStatement(
            fiscal_year=2025,
            revenue=Decimal("200"),
            operating_income=Decimal("1"),
            net_income=Decimal("1"),
            free_cash_flow=Decimal("201"),
            total_debt=Decimal("10.005"),
            cash_and_equivalents=Decimal("0"),
            shares_outstanding=Decimal("200"),
            currency="USD",
        )
        snapshot = compute_quantitative_snapshot(self.identity, stmt, self.as_of)
        self.assertEqual(snapshot.fcf_per_share, Decimal("1.01"))
        self.assertEqual(snapshot.net_debt, Decimal("10.01"))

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
        self.assertEqual(dossier_with_ai.quantitative.currency, "USD")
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
