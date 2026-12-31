"""Deterministic grounding, concurrency, budget, and end-to-end orchestration tests."""

from __future__ import annotations

import json
import threading
import unittest
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from contracts.dossier import CompanyDossier, build_company_dossier
from contracts.ports import (
    BudgetExceededError,
    MonthlyBudgetGuard,
    QualitativeProviderError,
)
from contracts.qualitative import (
    MAX_LONG_TEXT,
    MAX_SHORT_TEXT,
    InsufficientGroundedDataError,
    validate_and_filter_brief,
)
from contracts.quantitative import (
    AnnualStatement,
    CompanyIdentity,
    compute_quantitative_snapshot,
)

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "acme_recorded_session.json"


class _FakeMarketDataAdapter:
    """In-memory MarketDataPort backed by a recorded JSON fixture (zero network)."""

    def __init__(self, fixture: Mapping[str, Any]) -> None:
        self._identity = CompanyIdentity(**fixture["identity"])
        raw = fixture["annual_statement"]
        self._statement = AnnualStatement(
            fiscal_year=raw["fiscal_year"],
            revenue=Decimal(raw["revenue"]),
            operating_income=Decimal(raw["operating_income"]),
            net_income=Decimal(raw["net_income"]),
            free_cash_flow=Decimal(raw["free_cash_flow"]),
            total_debt=Decimal(raw["total_debt"]),
            cash_and_equivalents=Decimal(raw["cash_and_equivalents"]),
            shares_outstanding=Decimal(raw["shares_outstanding"]),
            currency=raw["currency"],
        )

    def fetch_identity(self, isin: str) -> CompanyIdentity:
        if isin != self._identity.isin:
            raise KeyError(f"Unknown ISIN: {isin}")
        return self._identity

    def fetch_latest_annual_statement(self, isin: str) -> AnnualStatement:
        if isin != self._identity.isin:
            raise KeyError(f"Unknown ISIN: {isin}")
        return self._statement


class _FakeQualitativeLLMAdapter:
    """In-memory QualitativeLLMPort backed by recorded output or injected failure."""

    def __init__(
        self,
        payload: Mapping[str, Any],
        allowed_urls: frozenset[str],
        *,
        error: Exception | None = None,
    ) -> None:
        self._payload = payload
        self._allowed_urls = allowed_urls
        self._error = error
        self.received_contexts: list[Mapping[str, str]] = []

    def synthesize_brief(
        self,
        prompt_context: Mapping[str, str],
    ) -> tuple[Mapping[str, Any], frozenset[str]]:
        self.received_contexts.append(dict(prompt_context))
        if self._error is not None:
            raise self._error
        return self._payload, self._allowed_urls


class TestGroundingAndBudget(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        self.today = date.fromisoformat(self.fixture["as_of"])
        self.allowed_urls = frozenset(self.fixture["search_returned_urls"])
        self.market_data = _FakeMarketDataAdapter(self.fixture)
        self.identity = self.market_data.fetch_identity(self.fixture["identity"]["isin"])
        self.statement = self.market_data.fetch_latest_annual_statement(self.identity.isin)

    def test_grounding_filter_strips_unverified_urls_and_future_dates_from_recorded_fixture(
        self,
    ) -> None:
        brief = validate_and_filter_brief(
            self.fixture["raw_llm_output"],
            allowed_urls=self.allowed_urls,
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

    def test_malformed_sections_null_and_string_do_not_crash_filter(self) -> None:
        payload = {
            "business": [self.fixture["raw_llm_output"]["business"][0]],
            "sector": None,
            "moat": "not-a-list",
            "risks": [self.fixture["raw_llm_output"]["risks"][0]],
        }
        brief = validate_and_filter_brief(
            payload,
            allowed_urls=self.allowed_urls,
            isin=self.identity.isin,
            reference_fiscal_year=2025,
            today=self.today,
        )
        self.assertEqual(brief.sector, ())
        self.assertEqual(brief.moat, ())
        self.assertEqual(brief.discarded_count, 1)

    def test_section_caps_trim_without_incrementing_discarded_count(self) -> None:
        url = next(iter(self.allowed_urls))
        many_business = [
            {
                "summary": f"Business line {i}",
                "published_date": "2026-02-20",
                "source_name": "Annual Report",
                "source_url": url,
            }
            for i in range(6)
        ]
        many_risks = [
            {
                "risk_name": f"Risk {i}",
                "impact": f"Impact detail {i}",
                "horizon": "Long term",
                "published_date": "2026-02-20",
                "source_name": "Annual Report",
                "source_url": url,
            }
            for i in range(8)
        ]
        brief = validate_and_filter_brief(
            {"business": many_business, "risks": many_risks},
            allowed_urls=self.allowed_urls,
            isin=self.identity.isin,
            reference_fiscal_year=2025,
            today=self.today,
        )
        self.assertEqual(len(brief.business), 4)
        self.assertEqual(len(brief.risks), 6)
        self.assertEqual(brief.discarded_count, 0)

    def test_length_opinion_date_and_url_scheme_rules_are_enforced(self) -> None:
        url = next(iter(self.allowed_urls))
        valid_business = self.fixture["raw_llm_output"]["business"][0]
        valid_risk = self.fixture["raw_llm_output"]["risks"][0]

        payload = {
            "business": [
                valid_business,
                {**valid_business, "summary": "x" * (MAX_LONG_TEXT + 1)},
                {**valid_business, "source_name": "s" * (MAX_SHORT_TEXT + 1)},
                {**valid_business, "published_date": "2026-02-30"},
                {**valid_business, "published_date": "0001-01-01"},
                {**valid_business, "published_date": "2027"},
                {**valid_business, "source_url": "ftp://ir.acme-example.test/file"},
            ],
            "moat": [
                {
                    "summary": "Non-bool opinion string must be rejected.",
                    "published_date": "2026-02-20",
                    "source_name": "Annual Report",
                    "source_url": url,
                    "is_opinion": "true",
                },
                {
                    "summary": "Missing opinion flag must be rejected.",
                    "published_date": "2026-02-20",
                    "source_name": "Annual Report",
                    "source_url": url,
                },
            ],
            "risks": [
                valid_risk,
                {**valid_risk, "risk_name": "r" * (MAX_SHORT_TEXT + 1)},
            ],
        }
        brief = validate_and_filter_brief(
            payload,
            allowed_urls=self.allowed_urls | {"ftp://ir.acme-example.test/file"},
            isin=self.identity.isin,
            reference_fiscal_year=2025,
            today=self.today,
        )
        self.assertEqual(len(brief.business), 1)
        self.assertEqual(len(brief.moat), 0)
        self.assertEqual(len(brief.risks), 1)
        # 6 invalid business + 2 invalid moat + 1 invalid risk = 9 discarded
        self.assertEqual(brief.discarded_count, 9)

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
                allowed_urls=self.allowed_urls,
                isin=self.identity.isin,
                reference_fiscal_year=2025,
                today=self.today,
            )

    def test_dossier_has_newer_financials_across_all_states(self) -> None:
        snapshot = compute_quantitative_snapshot(self.identity, self.statement, self.today)
        brief_2024 = validate_and_filter_brief(
            self.fixture["raw_llm_output"],
            allowed_urls=self.allowed_urls,
            isin=self.identity.isin,
            reference_fiscal_year=2024,
            today=self.today,
        )
        brief_2025 = validate_and_filter_brief(
            self.fixture["raw_llm_output"],
            allowed_urls=self.allowed_urls,
            isin=self.identity.isin,
            reference_fiscal_year=2025,
            today=self.today,
        )
        brief_none = validate_and_filter_brief(
            self.fixture["raw_llm_output"],
            allowed_urls=self.allowed_urls,
            isin=self.identity.isin,
            reference_fiscal_year=None,
            today=self.today,
        )

        self.assertFalse(
            CompanyDossier(quantitative=snapshot, qualitative=None).has_newer_financials
        )
        self.assertFalse(
            CompanyDossier(quantitative=snapshot, qualitative=brief_2025).has_newer_financials
        )
        self.assertTrue(
            CompanyDossier(quantitative=snapshot, qualitative=brief_2024).has_newer_financials
        )
        self.assertTrue(
            CompanyDossier(quantitative=snapshot, qualitative=brief_none).has_newer_financials
        )

    def test_budget_guard_rejects_non_finite_values_fail_closed(self) -> None:
        for bad_cap in (Decimal("NaN"), Decimal("Infinity"), Decimal("0"), Decimal("-1")):
            with self.assertRaises(ValueError):
                MonthlyBudgetGuard(monthly_cap_usd=bad_cap)

        guard = MonthlyBudgetGuard(monthly_cap_usd=Decimal("5.00"))
        for bad_cost in (Decimal("NaN"), Decimal("Infinity"), Decimal("-0.01")):
            with self.assertRaises(ValueError):
                guard.execute(
                    operation="qualitative_brief",
                    as_of=self.today,
                    worst_case_cost_usd=bad_cost,
                    call=lambda: "never",
                )

    def test_budget_guard_fails_closed_per_month_and_resets_next_month(self) -> None:
        guard = MonthlyBudgetGuard(monthly_cap_usd=Decimal("5.00"))
        provider_calls = 0

        def fake_llm_call() -> str:
            nonlocal provider_calls
            provider_calls += 1
            return "ok"

        guard.execute(
            operation="qualitative_brief",
            as_of=date(2026, 12, 15),
            worst_case_cost_usd=Decimal("4.99"),
            call=fake_llm_call,
        )
        self.assertEqual(provider_calls, 1)

        with self.assertRaises(BudgetExceededError):
            guard.execute(
                operation="qualitative_brief",
                as_of=date(2026, 12, 20),
                worst_case_cost_usd=Decimal("0.02"),
                call=fake_llm_call,
            )
        self.assertEqual(provider_calls, 1)
        self.assertEqual(guard.spent_usd("2026-12"), Decimal("4.99"))

        # New calendar month has fresh headroom.
        guard.execute(
            operation="qualitative_brief",
            as_of=date(2027, 1, 2),
            worst_case_cost_usd=Decimal("0.05"),
            call=fake_llm_call,
        )
        self.assertEqual(provider_calls, 2)
        self.assertEqual(guard.spent_usd("2027-01"), Decimal("0.05"))

    def test_budget_guard_prevents_concurrent_toctou_overspend(self) -> None:
        guard = MonthlyBudgetGuard(monthly_cap_usd=Decimal("2.00"))
        start_barrier = threading.Barrier(5, timeout=2.0)
        # Forces both permitted calls to overlap outside the lock while the other 3 are blocked.
        in_flight_barrier = threading.Barrier(2, timeout=2.0)
        succeeded = 0
        blocked = 0
        counter_lock = threading.Lock()

        def worker() -> None:
            nonlocal succeeded, blocked
            start_barrier.wait()
            try:
                guard.execute(
                    operation="qualitative_brief",
                    as_of=self.today,
                    worst_case_cost_usd=Decimal("1.00"),
                    call=in_flight_barrier.wait,
                )
                with counter_lock:
                    succeeded += 1
            except BudgetExceededError:
                with counter_lock:
                    blocked += 1

        threads = [threading.Thread(target=worker) for _ in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(succeeded, 2)
        self.assertEqual(blocked, 3)
        self.assertEqual(guard.spent_usd("2026-12"), Decimal("2.00"))

    def test_budget_guard_records_failed_attempts_in_ledger(self) -> None:
        guard = MonthlyBudgetGuard(monthly_cap_usd=Decimal("5.00"))

        def failing_provider() -> str:
            raise TimeoutError("upstream timeout")

        with self.assertRaises(TimeoutError):
            guard.execute(
                operation="comparables",
                as_of=self.today,
                worst_case_cost_usd=Decimal("0.023"),
                call=failing_provider,
                max_input_tokens=3000,
                max_output_tokens=1000,
            )

        self.assertEqual(len(guard.ledger), 1)
        record = guard.ledger[0]
        self.assertFalse(record.succeeded)
        self.assertEqual(record.month, "2026-12")
        self.assertEqual(record.max_input_tokens, 3000)
        self.assertEqual(record.max_output_tokens, 1000)
        self.assertEqual(guard.spent_usd("2026-12"), Decimal("0.023"))

    def test_end_to_end_dossier_orchestration_and_graceful_degradation(self) -> None:
        llm = _FakeQualitativeLLMAdapter(self.fixture["raw_llm_output"], self.allowed_urls)
        guard = MonthlyBudgetGuard(monthly_cap_usd=Decimal("0.03"))

        # 1. Happy path through MarketDataPort + QualitativeLLMPort + MonthlyBudgetGuard.
        dossier = build_company_dossier(
            isin=self.identity.isin,
            as_of=self.today,
            market_data=self.market_data,
            llm=llm,
            budget_guard=guard,
            worst_case_cost_usd=Decimal("0.023"),
        )
        self.assertIsNotNone(dossier.qualitative)
        self.assertIsNone(dossier.qualitative_error)
        self.assertEqual(dossier.quantitative.currency, "USD")
        self.assertEqual(dossier.qualitative.discarded_count, 2)  # type: ignore[union-attr]
        self.assertEqual(len(llm.received_contexts), 1)
        self.assertNotIn("revenue", llm.received_contexts[0])

        # 2. Second call exceeds budget: degrades gracefully without altering quantitative metrics.
        degraded_budget = build_company_dossier(
            isin=self.identity.isin,
            as_of=self.today,
            market_data=self.market_data,
            llm=llm,
            budget_guard=guard,
            worst_case_cost_usd=Decimal("0.023"),
        )
        self.assertIsNone(degraded_budget.qualitative)
        self.assertIn("blocked", degraded_budget.qualitative_error or "")
        self.assertEqual(degraded_budget.quantitative, dossier.quantitative)
        self.assertEqual(len(llm.received_contexts), 1)

        # 3. Provider failures (timeout, network error, SDK wrapper error) degrade gracefully.
        for injected_error in (
            TimeoutError("provider timeout"),
            ConnectionError("upstream connection reset"),
            QualitativeProviderError("malformed provider JSON"),
        ):
            with self.subTest(error=type(injected_error).__name__):
                failing_llm = _FakeQualitativeLLMAdapter(
                    self.fixture["raw_llm_output"],
                    self.allowed_urls,
                    error=injected_error,
                )
                degraded = build_company_dossier(
                    isin=self.identity.isin,
                    as_of=self.today,
                    market_data=self.market_data,
                    llm=failing_llm,
                )
                self.assertIsNone(degraded.qualitative)
                self.assertEqual(degraded.qualitative_error, str(injected_error))
                self.assertEqual(degraded.quantitative, dossier.quantitative)


if __name__ == "__main__":
    unittest.main()
