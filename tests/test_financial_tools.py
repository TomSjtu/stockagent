from __future__ import annotations

import json
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

from stockagent.data.errors import MissingFiscalYearsError
from stockagent.financials import (
    AnnualFundamentals,
    CashFlowMetrics,
    FinancialHealthMetrics,
    FinancialRecord,
    GrowthMetrics,
    ProfitabilityMetrics,
    SecFilingReference,
    ValuationMetrics,
)
from stockagent.fundamentals.analysis import FundamentalsAnalysis
from stockagent.market import MarketQuoteSnapshot
from stockagent.tools import (
    compute_valuation_metrics,
    get_fundamentals_analysis,
    get_market_quote,
)


class FinancialToolsTest(unittest.TestCase):
    def test_financial_tools_propagate_missing_fiscal_years_error(self) -> None:
        error = MissingFiscalYearsError("aapl", (2024,))

        for tool in (
            compute_valuation_metrics,
            get_fundamentals_analysis,
        ):
            with self.subTest(tool=tool.__name__):
                with patch(
                    "stockagent.tools.financials.analysis.fetch_financials",
                    side_effect=error,
                ):
                    with self.assertRaises(MissingFiscalYearsError) as raised:
                        tool("aapl", years=3)

                self.assertIs(raised.exception, error)

    def test_get_market_quote_serializes_deterministic_snapshot(self) -> None:
        quote = MarketQuoteSnapshot(
            ticker="AAPL",
            source_url="https://finance.yahoo.com/quote/AAPL",
            price=235.5,
            market_cap=3_550_000_000_000.0,
            currency="USD",
            as_of=datetime(2026, 11, 28, 21, 0, tzinfo=timezone.utc),
            exchange="NMS",
            regular_market_volume=48_000_000,
            fifty_two_week_high=250.0,
            fifty_two_week_low=164.0,
            beta=1.2,
            trailing_pe=33.8,
            forward_pe=28.4,
            price_to_book=51.2,
            enterprise_to_ebitda=None,
        )

        with patch(
            "stockagent.tools.market.market_analysis.fetch_market_quote",
            return_value=quote,
        ) as fetch_quote:
            payload = json.loads(get_market_quote("aapl"))

        fetch_quote.assert_called_once_with("aapl")
        self.assertEqual(payload["ticker"], "AAPL")
        self.assertEqual(payload["evidence_id"], "market-1")
        self.assertEqual(payload["source"], "Yahoo Finance")
        self.assertEqual(payload["source_url"], "https://finance.yahoo.com/quote/AAPL")
        self.assertEqual(payload["price"], 235.5)
        self.assertEqual(payload["market_cap"], 3_550_000_000_000.0)
        self.assertEqual(payload["currency"], "USD")
        self.assertEqual(payload["as_of"], "2026-11-28T21:00:00+00:00")
        self.assertEqual(payload["reference_multiples"]["trailing_pe"], 33.8)
        self.assertEqual(payload["reference_multiples"]["forward_pe"], 28.4)
        self.assertIsNone(payload["reference_multiples"]["enterprise_to_ebitda"])

    def test_compute_valuation_metrics_defaults_to_deterministic_market_quote(
        self,
    ) -> None:
        record = FinancialRecord(
            ticker="AAPL",
            company_name="Apple Inc.",
            fiscal_year=2024,
        )
        annual_fundamentals = AnnualFundamentals(
            record=record,
            profitability=ProfitabilityMetrics(fiscal_year=2024),
            cash_flow=CashFlowMetrics(fiscal_year=2024),
            financial_health=FinancialHealthMetrics(fiscal_year=2024),
            growth=GrowthMetrics(fiscal_year=2024),
        )
        result = FundamentalsAnalysis(
            ticker="AAPL",
            annual_fundamentals=(annual_fundamentals,),
        )
        quote = MarketQuoteSnapshot(
            ticker="AAPL",
            source_url="https://finance.yahoo.com/quote/AAPL",
            price=200.0,
            market_cap=3_000_000_000_000.0,
            currency="USD",
            as_of=datetime(2026, 11, 28, 21, 0, tzinfo=timezone.utc),
        )
        metrics = ValuationMetrics(
            fiscal_year=2024,
            stock_price=200.0,
            market_cap=3_000_000_000_000.0,
            pe_ratio=30.0,
            pb_ratio=45.0,
            ps_ratio=8.0,
        )

        with (
            patch(
                "stockagent.tools.financials.analysis.analyze_fundamentals",
                return_value=result,
            ) as analyze_fundamentals,
            patch(
                "stockagent.tools.financials.market_analysis.fetch_market_quote",
                return_value=quote,
            ) as fetch_quote,
            patch(
                "stockagent.tools.financials.analysis.analyze_valuation",
                return_value=metrics,
            ) as analyze_valuation,
        ):
            payload = json.loads(compute_valuation_metrics("aapl", years=1))

        analyze_fundamentals.assert_called_once_with("aapl", 1)
        fetch_quote.assert_called_once_with("aapl")
        analyze_valuation.assert_called_once_with(
            (annual_fundamentals,),
            200.0,
            3_000_000_000_000.0,
        )
        self.assertEqual(payload["market_inputs"]["price"], 200.0)
        self.assertEqual(
            payload["market_inputs"]["market_cap"],
            3_000_000_000_000.0,
        )
        self.assertEqual(payload["market_inputs"]["currency"], "USD")
        self.assertEqual(
            payload["market_inputs"]["as_of"],
            "2026-11-28T21:00:00+00:00",
        )
        self.assertEqual(payload["market_inputs"]["evidence_id"], "market-1")
        self.assertEqual(payload["unavailable"], {})

    def test_compute_valuation_metrics_reports_currency_mismatch_as_unavailable(
        self,
    ) -> None:
        record = FinancialRecord(
            ticker="0700.HK",
            company_name="Tencent",
            fiscal_year=2024,
            revenue=100.0,
            net_income=20.0,
            eps_diluted=2.0,
            shareholders_equity=50.0,
        )
        result = FundamentalsAnalysis(
            ticker="0700.HK",
            annual_fundamentals=(
                AnnualFundamentals(
                    record=record,
                    profitability=ProfitabilityMetrics(fiscal_year=2024),
                    cash_flow=CashFlowMetrics(fiscal_year=2024),
                    financial_health=FinancialHealthMetrics(fiscal_year=2024),
                    growth=GrowthMetrics(fiscal_year=2024),
                ),
            ),
        )
        quote = MarketQuoteSnapshot(
            ticker="0700.HK",
            source_url="https://finance.yahoo.com/quote/0700.HK",
            price=400.0,
            market_cap=3_800_000_000_000.0,
            currency="HKD",
            as_of=datetime(2026, 11, 28, 8, 0, tzinfo=timezone.utc),
        )

        with (
            patch(
                "stockagent.tools.financials.analysis.analyze_fundamentals",
                return_value=result,
            ),
            patch(
                "stockagent.tools.financials.market_analysis.fetch_market_quote",
                return_value=quote,
            ),
        ):
            payload = json.loads(compute_valuation_metrics("0700.HK", years=1))

        self.assertIsNone(payload["valuation"]["pe_ratio"])
        self.assertIsNone(payload["valuation"]["pb_ratio"])
        self.assertIsNone(payload["valuation"]["ps_ratio"])
        self.assertIn("currency mismatch", payload["unavailable"]["pe_ratio"])
        self.assertIn("currency mismatch", payload["unavailable"]["pb_ratio"])
        self.assertIn("currency mismatch", payload["unavailable"]["ps_ratio"])

    def test_compute_valuation_metrics_serializes_explicit_market_inputs(self) -> None:
        record = FinancialRecord(
            ticker="AAPL",
            company_name="Apple Inc.",
            fiscal_year=2024,
        )
        annual_fundamentals = AnnualFundamentals(
            record=record,
            profitability=ProfitabilityMetrics(fiscal_year=2024),
            cash_flow=CashFlowMetrics(fiscal_year=2024),
            financial_health=FinancialHealthMetrics(fiscal_year=2024),
            growth=GrowthMetrics(fiscal_year=2024),
        )
        result = FundamentalsAnalysis(
            ticker="AAPL",
            annual_fundamentals=(annual_fundamentals,),
        )
        metrics = ValuationMetrics(
            fiscal_year=2024,
            stock_price=200.0,
            market_cap=3_000_000_000_000.0,
            pe_ratio=30.0,
            pb_ratio=45.0,
            ps_ratio=8.0,
        )

        with (
            patch(
                "stockagent.tools.financials.analysis.analyze_fundamentals",
                return_value=result,
            ) as analyze_fundamentals,
            patch(
                "stockagent.tools.financials.analysis.analyze_valuation",
                return_value=metrics,
            ) as analyze_valuation,
        ):
            payload = json.loads(
                compute_valuation_metrics(
                    "aapl",
                    price=200.0,
                    market_cap=3_000_000_000_000.0,
                    years=1,
                )
            )

        analyze_fundamentals.assert_called_once_with("aapl", 1)
        analyze_valuation.assert_called_once_with(
            (annual_fundamentals,),
            200.0,
            3_000_000_000_000.0,
        )
        self.assertEqual(payload["ticker"], "AAPL")
        self.assertEqual(payload["years"], 1)
        self.assertEqual(payload["fiscal_year"], 2024)
        self.assertEqual(payload["market_inputs"]["price"], 200.0)
        self.assertEqual(
            payload["market_inputs"]["market_cap"],
            3_000_000_000_000.0,
        )
        self.assertEqual(payload["valuation"]["pe_ratio"], 30.0)
        self.assertEqual(payload["valuation"]["pb_ratio"], 45.0)
        self.assertEqual(payload["valuation"]["ps_ratio"], 8.0)
        self.assertEqual(payload["unavailable"], {})

    def test_compute_valuation_metrics_includes_unavailable_reasons(self) -> None:
        records = (
            FinancialRecord(
                ticker="AAPL",
                company_name="Apple Inc.",
                fiscal_year=2024,
            ),
        )
        metrics = ValuationMetrics(
            fiscal_year=2024,
            stock_price=200.0,
            market_cap=None,
            pe_ratio=30.0,
            pb_ratio=None,
            ps_ratio=None,
        )

        with (
            patch(
                "stockagent.tools.financials.analysis.fetch_financials",
                return_value=records,
            ),
            patch(
                "stockagent.tools.financials.analysis.analyze_valuation",
                return_value=metrics,
            ),
        ):
            payload = json.loads(
                compute_valuation_metrics("aapl", price=200.0, years=1)
            )

        self.assertNotIn("pe_ratio", payload["unavailable"])
        self.assertEqual(
            payload["unavailable"]["pb_ratio"],
            "missing positive market_cap/shareholders_equity",
        )
        self.assertEqual(
            payload["unavailable"]["ps_ratio"],
            "missing positive market_cap/revenue",
        )

    def test_get_fundamentals_analysis_serializes_filings_and_year_keys(self) -> None:
        filing = SecFilingReference(
            form="10-K",
            fiscal_year=2024,
            period_end=date(2024, 12, 31),
            filed_at=date(2025, 2, 20),
            cik="123456",
            accession_number="0000123456-25-000001",
            primary_document="annual-report.htm",
            url="https://www.sec.gov/Archives/example/annual-report.htm",
        )
        record = FinancialRecord(
            ticker="AAPL",
            company_name="Apple Inc.",
            fiscal_year=2024,
            filing=filing,
        )
        profitability = ProfitabilityMetrics(
            fiscal_year=2024,
            gross_margin=0.42,
        )
        cash_flow = CashFlowMetrics(fiscal_year=2024)
        financial_health = FinancialHealthMetrics(fiscal_year=2024)
        growth = GrowthMetrics(fiscal_year=2024)
        result = FundamentalsAnalysis(
            ticker="AAPL",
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

        with patch(
            "stockagent.tools.financials.analysis.analyze_fundamentals",
            return_value=result,
        ):
            payload = json.loads(get_fundamentals_analysis("aapl", 1))

        self.assertEqual(
            set(payload),
            {
                "ticker",
                "records",
                "profitability",
                "cash_flow",
                "financial_health",
                "growth",
            },
        )
        serialized_filing = payload["records"][0]["filing"]
        self.assertEqual(serialized_filing["fiscal_year"], 2024)
        self.assertEqual(serialized_filing["period_end"], "2024-12-31")
        self.assertEqual(serialized_filing["filed_at"], "2025-02-20")
        self.assertEqual(payload["profitability"]["2024"]["gross_margin"], 0.42)
        self.assertIsNone(payload["cash_flow"]["2024"]["free_cash_flow"])
        self.assertIsNone(payload["growth"]["2024"]["revenue_growth"])


if __name__ == "__main__":
    unittest.main()
