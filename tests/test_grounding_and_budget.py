"""Deterministic grounding, staleness, and fail-closed budget tests (ADR-002, ADR-003, ADR-004)."""

from __future__ import annotations

import json
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from contracts.dossier import CompanyDossier
from contracts.ports import BudgetExceededError, MonthlyBudgetGuard
from contracts.qualitative import InsufficientGroundedDataError, validate_and_filter_brief
from contracts.quantitative import (
    AnnualStatement,
    CompanyIdentity,
    compute_quantitative_snapshot,
)

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "acme_recorded_session.json"


class TestGroundingAndBudget(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        self.today = date.fromisoformat(self.fixture["as_of"])
        self.identity = CompanyIdentity(**self.fixture["identity"])
        raw_stmt = self.fixture["annual_statement"]
        self.statement = AnnualStatement(
            fiscal_year=raw_stmt["fiscal_year"],
            revenue=Decimal(raw_stmt["revenue"]),
            operating_income=Decimal(raw_stmt["operating_income"]),
            net_income=Decimal(raw_stmt["net_income"]),
            free_cash_flow=Decimal(raw_stmt["free_cash_flow"]),
            total_debt=Decimal(raw_stmt["total_debt"]),
            cash_and_equivalents=Decimal(raw_stmt["cash_and_equivalents"]),
            shares_outstanding=Decimal(raw_stmt["shares_outstanding"]),
            currency=raw_stmt["currency"],
        )

    def test_grounding_filter_strips_unverified_urls_and_future_dates_from_recorded_fixture(
        self,
    ) -> None:
        brief = validate_and_filter_brief(
            self.fixture["raw_llm_output"],
            allowed_urls=self.fixture["search_returned_urls"],
            isin=self.identity.isin,
            reference_fiscal_year=self.statement.fiscal_year,
            today=self.today,
        )

        # 1 hallucinated URL in business + 1 future date in risks = 2 discarded.
        # Duplicate business claim is deduplicated without counting as a validation failure.
        self.assertEqual(brief.discarded_count, 2)
        self.assertEqual(len(brief.business), 1)
        self.assertEqual(len(brief.sector), 1)
        self.assertEqual(len(brief.moat), 1)
        self.assertEqual(len(brief.risks), 1)
        self.assertTrue(brief.moat[0].is_opinion)
        self.assertEqual(
            brief.business[0].summary,
            (
                "Designs and maintains industrial automation hardware under "
                "multi-year service contracts."
            ),
        )

    def test_missing_core_section_after_filtering_raises_and_blocks_persistence(self) -> None:
        payload_without_valid_risks = {
            **self.fixture["raw_llm_output"],
            "risks": [
                {
                    "risk_name": "Unverified risk",
                    "impact": "Links to a URL the search tool never returned.",
                    "horizon": "Long term",
                    "published_date": "2026-05-01",
                    "source_name": "Unknown",
                    "source_url": "https://unverified-example.test/fake",
                }
            ],
        }

        with self.assertRaises(InsufficientGroundedDataError):
            validate_and_filter_brief(
                payload_without_valid_risks,
                allowed_urls=self.fixture["search_returned_urls"],
                isin=self.identity.isin,
                reference_fiscal_year=2025,
                today=self.today,
            )

    def test_dossier_flags_when_newer_annual_financials_arrive(self) -> None:
        brief = validate_and_filter_brief(
            self.fixture["raw_llm_output"],
            allowed_urls=self.fixture["search_returned_urls"],
            isin=self.identity.isin,
            reference_fiscal_year=2024,
            today=self.today,
        )
        snapshot = compute_quantitative_snapshot(self.identity, self.statement, self.today)
        dossier = CompanyDossier(quantitative=snapshot, qualitative=brief)

        self.assertTrue(dossier.has_newer_financials)

    def test_budget_guard_fails_closed_before_calling_provider(self) -> None:
        guard = MonthlyBudgetGuard(monthly_cap_usd=Decimal("5.00"))
        provider_calls = 0

        def fake_llm_call() -> str:
            nonlocal provider_calls
            provider_calls += 1
            return "ok"

        guard.execute(
            operation="qualitative_brief",
            worst_case_cost_usd=Decimal("4.99"),
            call=fake_llm_call,
        )
        self.assertEqual(provider_calls, 1)

        with self.assertRaises(BudgetExceededError):
            guard.execute(
                operation="qualitative_brief",
                worst_case_cost_usd=Decimal("0.02"),
                call=fake_llm_call,
            )

        # Provider must NOT be called when worst-case headroom is exceeded.
        self.assertEqual(provider_calls, 1)
        self.assertEqual(guard.spent_usd, Decimal("4.99"))

    def test_budget_guard_records_failed_attempts_in_ledger(self) -> None:
        guard = MonthlyBudgetGuard(monthly_cap_usd=Decimal("5.00"))

        def failing_provider() -> str:
            raise TimeoutError("upstream timeout")

        with self.assertRaises(TimeoutError):
            guard.execute(
                operation="comparables",
                worst_case_cost_usd=Decimal("0.023"),
                call=failing_provider,
            )

        self.assertEqual(len(guard.ledger), 1)
        self.assertFalse(guard.ledger[0].succeeded)
        self.assertEqual(guard.spent_usd, Decimal("0.023"))


if __name__ == "__main__":
    unittest.main()
