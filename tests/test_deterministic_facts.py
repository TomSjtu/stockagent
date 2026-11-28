from __future__ import annotations

import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

import stockagent.agents.facts as facts
from stockagent.agents.facts import (
    build_fundamentals_facts,
    build_valuation_facts,
)
from stockagent.agents.state import Evidence, MarketInputs, MarketValuationSummary
from stockagent.data.errors import ProviderResponseError
from stockagent.financials import (
    AnnualFinancialSnapshot,
    AnnualFundamentals,
    CashFlowMetrics,
    FinancialHealthMetrics,
    FinancialRecord,
    GrowthMetrics,
    ProfitabilityMetrics,
    SecFilingReference,
)
from stockagent.fundamentals.analysis import FundamentalsAnalysis
from stockagent.market import ConsensusEstimate, MarketQuoteSnapshot


class DeterministicFactsTest(unittest.TestCase):
    def test_module_only_exports_the_two_fact_interfaces(self) -> None:
        self.assertEqual(
            facts.__all__,
            ["build_fundamentals_facts", "build_valuation_facts"],
        )

    def test_fundamentals_projects_each_snapshot_field_from_its_typed_source(
        self,
    ) -> None:
        filing_2023 = self._filing(2023)
        filing_2024 = self._filing(2024)
        record_2023 = FinancialRecord(
            ticker="AAPL",
            company_name="Apple Inc.",
            fiscal_year=2023,
            revenue=800.0,
            net_income=120.0,
            operating_cash_flow=240.0,
            capex=40.0,
            filing=filing_2023,
        )
        record_2024 = FinancialRecord(
            ticker="AAPL",
            company_name="Apple Inc.",
            fiscal_year=2024,
            revenue=1_000.0,
            net_income=200.0,
            operating_cash_flow=300.0,
            capex=50.0,
            filing=filing_2024,
        )
        analysis = FundamentalsAnalysis(
            ticker="AAPL",
            annual_fundamentals=(
                AnnualFundamentals(
                    record=record_2023,
                    profitability=ProfitabilityMetrics(
                        fiscal_year=2023,
                        gross_margin=0.5,
                        net_margin=0.15,
                    ),
                    cash_flow=CashFlowMetrics(
                        fiscal_year=2023,
                        free_cash_flow=200.0,
                    ),
                    financial_health=FinancialHealthMetrics(fiscal_year=2023),
                    growth=GrowthMetrics(
                        fiscal_year=2023,
                        revenue_growth=None,
                    ),
                ),
                AnnualFundamentals(
                    record=record_2024,
                    profitability=ProfitabilityMetrics(
                        fiscal_year=2024,
                        gross_margin=0.6,
                        net_margin=0.2,
                    ),
                    cash_flow=CashFlowMetrics(
                        fiscal_year=2024,
                        free_cash_flow=250.0,
                    ),
                    financial_health=FinancialHealthMetrics(fiscal_year=2024),
                    growth=GrowthMetrics(
                        fiscal_year=2024,
                        revenue_growth=0.25,
                    ),
                ),
            ),
        )

        with patch(
            "stockagent.agents.facts._analysis.analyze_fundamentals",
            return_value=analysis,
        ) as analyze:
            result = build_fundamentals_facts("aapl", 2)

        analyze.assert_called_once_with("aapl", 2)
        self.assertEqual(
            result["financial_filings"],
            [filing_2023, filing_2024],
        )
        self.assertEqual(
            result["annual_financials"],
            [
                AnnualFinancialSnapshot(
                    fiscal_year=2023,
                    revenue=800.0,
                    net_income=120.0,
                    operating_cash_flow=240.0,
                    capex=40.0,
                    free_cash_flow=200.0,
                    gross_margin=0.5,
                    net_margin=0.15,
                    revenue_growth=None,
                ),
                AnnualFinancialSnapshot(
                    fiscal_year=2024,
                    revenue=1_000.0,
                    net_income=200.0,
                    operating_cash_flow=300.0,
                    capex=50.0,
                    free_cash_flow=250.0,
                    gross_margin=0.6,
                    net_margin=0.2,
                    revenue_growth=0.25,
                ),
            ],
        )

    def test_fundamentals_preserves_explicit_null_values(self) -> None:
        analysis = self._single_year_fundamentals_analysis(
            FinancialRecord("AAPL", "Apple Inc.", 2024)
        )

        with patch(
            "stockagent.agents.facts._analysis.analyze_fundamentals",
            return_value=analysis,
        ):
            result = build_fundamentals_facts("AAPL", 1)

        self.assertEqual(result["financial_filings"], [])
        self.assertEqual(
            result["annual_financials"],
            [AnnualFinancialSnapshot(fiscal_year=2024)],
        )

    def test_fundamentals_keeps_financials_when_filing_is_missing(self) -> None:
        analysis = self._single_year_fundamentals_analysis(
            FinancialRecord(
                "AAPL",
                "Apple Inc.",
                2024,
                revenue=1_000.0,
                filing=None,
            )
        )

        with patch(
            "stockagent.agents.facts._analysis.analyze_fundamentals",
            return_value=analysis,
        ):
            result = build_fundamentals_facts("AAPL", 1)

        self.assertEqual(result["financial_filings"], [])
        self.assertEqual(
            result["annual_financials"],
            [AnnualFinancialSnapshot(fiscal_year=2024, revenue=1_000.0)],
        )

    def test_valuation_computes_metrics_from_deterministic_market_quote(self) -> None:
        as_of = datetime(2026, 11, 28, 21, 0, tzinfo=timezone.utc)
        quote = MarketQuoteSnapshot(
            ticker="AAPL",
            source_url="https://finance.yahoo.com/quote/AAPL",
            price=40.0,
            market_cap=200.0,
            currency="USD",
            as_of=as_of,
            fifty_two_week_low=30.0,
            fifty_two_week_high=50.0,
            forward_pe=18.5,
        )
        consensus = ConsensusEstimate(
            ticker="AAPL",
            source_url="https://finance.yahoo.com/quote/AAPL",
            currency="USD",
            as_of=as_of,
            forward_pe=18.0,
            target_mean_price=48.0,
            target_low_price=38.0,
            target_high_price=55.0,
            analyst_count=32,
        )
        analysis = self._single_year_fundamentals_analysis(
            FinancialRecord(
                "AAPL",
                "Apple Inc.",
                2024,
                revenue=100.0,
                net_income=20.0,
                eps_diluted=2.0,
                shareholders_equity=50.0,
            )
        )

        with (
            patch(
                "stockagent.agents.facts._market_analysis.fetch_market_quote",
                return_value=quote,
            ) as fetch_quote,
            patch(
                "stockagent.agents.facts._market_analysis.fetch_consensus_estimates",
                return_value=consensus,
            ) as fetch_consensus,
            patch(
                "stockagent.agents.facts._analysis.analyze_fundamentals",
                return_value=analysis,
            ) as analyze,
        ):
            result = build_valuation_facts("aapl", 3)

        fetch_quote.assert_called_once_with("aapl")
        fetch_consensus.assert_called_once_with("aapl")
        analyze.assert_called_once_with("aapl", 3)
        self.assertEqual(
            result,
            {
                "market_inputs": MarketInputs(
                    price=40.0,
                    market_cap=200.0,
                    currency="USD",
                    as_of=as_of,
                    evidence_id="market-1",
                ),
                "market_evidence": Evidence(
                    id="market-1",
                    kind="market_data",
                    title="AAPL 行情快照",
                    url="https://finance.yahoo.com/quote/AAPL",
                    publisher="Yahoo Finance",
                    published_date=date(2026, 11, 28),
                    excerpt=None,
                    source_agent="valuation_analyst",
                ),
                "market_summary": MarketValuationSummary(
                    price=40.0,
                    market_cap=200.0,
                    currency="USD",
                    as_of=as_of,
                    fifty_two_week_low=30.0,
                    fifty_two_week_high=50.0,
                    pe_ratio=20.0,
                    pb_ratio=4.0,
                    ps_ratio=2.0,
                    forward_pe=18.0,
                    target_mean_price=48.0,
                    target_low_price=38.0,
                    target_high_price=55.0,
                    analyst_count=32,
                    evidence_id="market-1",
                ),
                "pe_ratio": 20.0,
                "pb_ratio": 4.0,
                "ps_ratio": 2.0,
            },
        )

    def test_valuation_degrades_optional_consensus_failure_without_failing(
        self,
    ) -> None:
        quote = MarketQuoteSnapshot(
            ticker="AAPL",
            source_url="https://finance.yahoo.com/quote/AAPL",
            price=40.0,
            market_cap=200.0,
            currency="USD",
            forward_pe=19.2,
        )
        analysis = self._single_year_fundamentals_analysis(
            FinancialRecord(
                "AAPL",
                "Apple Inc.",
                2024,
                revenue=100.0,
                net_income=20.0,
                eps_diluted=2.0,
                shareholders_equity=50.0,
            )
        )

        with (
            patch(
                "stockagent.agents.facts._market_analysis.fetch_market_quote",
                return_value=quote,
            ),
            patch(
                "stockagent.agents.facts._market_analysis.fetch_consensus_estimates",
                side_effect=ProviderResponseError("AAPL", "yahoo", "consensus failed"),
            ),
            patch(
                "stockagent.agents.facts._analysis.analyze_fundamentals",
                return_value=analysis,
            ),
        ):
            result = build_valuation_facts("AAPL", 1)

        self.assertEqual(result["pe_ratio"], 20.0)
        self.assertEqual(result["market_summary"].forward_pe, 19.2)
        self.assertIsNone(result["market_summary"].target_mean_price)
        self.assertIsNone(result["market_summary"].analyst_count)

    def test_valuation_preserves_unavailable_metrics(self) -> None:
        quote = MarketQuoteSnapshot(
            ticker="AAPL",
            source_url="https://finance.yahoo.com/quote/AAPL",
            price=40.0,
            market_cap=None,
            currency=None,
            as_of=None,
        )
        analysis = self._single_year_fundamentals_analysis(
            FinancialRecord("AAPL", "Apple Inc.", 2024)
        )

        with (
            patch(
                "stockagent.agents.facts._market_analysis.fetch_market_quote",
                return_value=quote,
            ),
            patch(
                "stockagent.agents.facts._market_analysis.fetch_consensus_estimates",
                return_value=ConsensusEstimate(
                    ticker="AAPL",
                    source_url="https://finance.yahoo.com/quote/AAPL",
                ),
            ),
            patch(
                "stockagent.agents.facts._analysis.analyze_fundamentals",
                return_value=analysis,
            ),
        ):
            result = build_valuation_facts("AAPL", 1)

        self.assertEqual(
            result["market_inputs"],
            MarketInputs(
                price=40.0,
                market_cap=None,
                currency=None,
                as_of=None,
                evidence_id="market-1",
            ),
        )
        self.assertIsNone(result["market_evidence"].published_date)
        self.assertIsNone(result["pe_ratio"])
        self.assertIsNone(result["pb_ratio"])
        self.assertIsNone(result["ps_ratio"])

    def test_valuation_returns_none_ratios_when_currency_mismatches_usd_financials(
        self,
    ) -> None:
        as_of = datetime(2026, 11, 28, 8, 0, tzinfo=timezone.utc)
        quote = MarketQuoteSnapshot(
            ticker="0700.HK",
            source_url="https://finance.yahoo.com/quote/0700.HK",
            price=400.0,
            market_cap=3_800_000_000_000.0,
            currency="HKD",
            as_of=as_of,
        )
        analysis = self._single_year_fundamentals_analysis(
            FinancialRecord(
                "0700.HK",
                "Tencent",
                2024,
                revenue=100.0,
                net_income=20.0,
                eps_diluted=2.0,
                shareholders_equity=50.0,
            )
        )

        with (
            patch(
                "stockagent.agents.facts._market_analysis.fetch_market_quote",
                return_value=quote,
            ),
            patch(
                "stockagent.agents.facts._market_analysis.fetch_consensus_estimates",
                return_value=ConsensusEstimate(
                    ticker="0700.HK",
                    source_url="https://finance.yahoo.com/quote/0700.HK",
                    currency="HKD",
                    forward_pe=15.5,
                ),
            ),
            patch(
                "stockagent.agents.facts._analysis.analyze_fundamentals",
                return_value=analysis,
            ),
        ):
            result = build_valuation_facts("0700.HK", 1)

        self.assertEqual(result["market_inputs"].currency, "HKD")
        self.assertEqual(result["market_evidence"].id, "market-1")
        self.assertIsNone(result["pe_ratio"])
        self.assertIsNone(result["pb_ratio"])
        self.assertIsNone(result["ps_ratio"])
        self.assertIsNone(result["market_summary"].pe_ratio)
        self.assertEqual(result["market_summary"].forward_pe, 15.5)

    @staticmethod
    def _single_year_fundamentals_analysis(
        record: FinancialRecord,
    ) -> FundamentalsAnalysis:
        fiscal_year = record.fiscal_year
        profitability = ProfitabilityMetrics(fiscal_year=fiscal_year)
        cash_flow = CashFlowMetrics(fiscal_year=fiscal_year)
        financial_health = FinancialHealthMetrics(fiscal_year=fiscal_year)
        growth = GrowthMetrics(fiscal_year=fiscal_year)
        return FundamentalsAnalysis(
            ticker=record.ticker,
            annual_fundamentals=(
                AnnualFundamentals(
                    record=record,
                    profitability=profitability,
                    cash_flow=cash_flow,
                    financial_health=financial_health,
                    growth=growth,
                ),
            ),
        )

    @staticmethod
    def _filing(fiscal_year: int) -> SecFilingReference:
        return SecFilingReference(
            form="10-K",
            fiscal_year=fiscal_year,
            period_end=date(fiscal_year, 12, 31),
            filed_at=date(fiscal_year + 1, 2, 20),
            cik="123456",
            accession_number=f"0000123456-{str(fiscal_year + 1)[-2:]}-000001",
            primary_document="annual-report.htm",
            url="https://www.sec.gov/Archives/example/annual-report.htm",
        )


if __name__ == "__main__":
    unittest.main()
