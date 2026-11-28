from __future__ import annotations

import json
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

from stockagent.market import (
    AnalystRatingDistribution,
    ConsensusEstimate,
    OptionsExpirationSummary,
    OptionsSentimentSummary,
    PeerValuation,
    PriceVolumeSummary,
)
from stockagent.tools import (
    get_consensus_estimates,
    get_market_options_sentiment,
    get_peer_valuation_metrics,
    get_price_volume_summary,
    get_target_options_sentiment,
)


class MarketToolsTest(unittest.TestCase):
    def test_get_peer_valuation_metrics_separates_available_and_failed_peers(
        self,
    ) -> None:
        peers = (
            PeerValuation(
                ticker="MSFT",
                source_url="https://finance.yahoo.com/quote/MSFT",
                company_name="Microsoft Corporation",
                currency="USD",
                market_cap=3_100_000_000_000.0,
                trailing_pe=34.2,
                forward_pe=29.5,
                price_to_book=11.4,
                price_to_sales=12.6,
                enterprise_to_ebitda=23.1,
                as_of=datetime(2026, 11, 28, 21, 0, tzinfo=timezone.utc),
            ),
            PeerValuation(
                ticker="BADTICKER",
                source_url="https://finance.yahoo.com/quote/BADTICKER",
                error="No data for 'BADTICKER'",
            ),
        )

        with patch(
            "stockagent.tools.market.market_analysis.fetch_peer_valuation",
            return_value=peers,
        ) as fetch_peers:
            payload = json.loads(get_peer_valuation_metrics(["msft", "badticker"]))

        fetch_peers.assert_called_once_with(["msft", "badticker"])
        self.assertEqual(payload["source"], "Yahoo Finance")
        self.assertEqual(len(payload["peers"]), 1)
        self.assertEqual(payload["peers"][0]["ticker"], "MSFT")
        self.assertEqual(payload["peers"][0]["price_to_sales"], 12.6)
        self.assertEqual(
            payload["unavailable"],
            {"BADTICKER": "No data for 'BADTICKER'"},
        )
        self.assertIn("methodology_note", payload)

    def test_get_price_volume_summary_returns_compact_metrics_without_raw_bars(
        self,
    ) -> None:
        summary = PriceVolumeSummary(
            ticker="AAPL",
            as_of_date=date(2026, 11, 27),
            latest_close=235.5,
            observation_count=90,
            fifty_two_week_high=250.0,
            fifty_two_week_low=180.0,
            fifty_two_week_position=0.7929,
            return_1m=0.05,
            return_3m=0.12,
            return_6m=None,
            return_1y=None,
            max_drawdown_1m=-0.04,
            max_drawdown_3m=-0.09,
            avg_volume_10d=48_000_000.0,
            avg_volume_20d=45_000_000.0,
            avg_volume_60d=40_000_000.0,
            latest_volume_to_20d_avg=1.15,
            volume_ratio_20d_to_60d=1.125,
            volatility_60d=0.22,
            volatility_252d=None,
        )

        with patch(
            "stockagent.tools.market.market_analysis.analyze_price_volume",
            return_value=summary,
        ) as analyze_pv:
            payload = json.loads(get_price_volume_summary("aapl"))

        analyze_pv.assert_called_once_with("aapl")
        self.assertEqual(payload["ticker"], "AAPL")
        self.assertEqual(payload["evidence_id"], "market-1")
        self.assertNotIn("bars", payload)
        self.assertEqual(payload["returns"]["1m"], 0.05)
        self.assertIsNone(payload["returns"]["1y"])
        self.assertEqual(payload["volume"]["avg_10d"], 48_000_000.0)
        self.assertEqual(payload["annualized_volatility"]["60d"], 0.22)
        self.assertIn("return_1y", payload["unavailable"])
        self.assertIn("volatility_252d", payload["unavailable"])
        self.assertNotIn("avg_volume_10d", payload["unavailable"])
        self.assertNotIn("return_1m", payload["unavailable"])

    def test_get_consensus_estimates_serializes_fields_and_methodology_note(
        self,
    ) -> None:
        consensus = ConsensusEstimate(
            ticker="AAPL",
            source_url="https://finance.yahoo.com/quote/AAPL",
            currency="USD",
            as_of=datetime(2026, 11, 28, 21, 0, tzinfo=timezone.utc),
            forward_pe=28.4,
            target_mean_price=255.0,
            target_median_price=258.0,
            target_high_price=290.0,
            target_low_price=210.0,
            analyst_count=38,
            recommendation_mean=2.0,
            recommendation_key="buy",
            rating_distribution=AnalystRatingDistribution(
                strong_buy=12,
                buy=18,
                hold=6,
                sell=2,
                strong_sell=0,
            ),
        )

        with patch(
            "stockagent.tools.market.market_analysis.fetch_consensus_estimates",
            return_value=consensus,
        ) as fetch_consensus:
            payload = json.loads(get_consensus_estimates("aapl"))

        fetch_consensus.assert_called_once_with("aapl")
        self.assertEqual(payload["ticker"], "AAPL")
        self.assertEqual(payload["evidence_id"], "market-1")
        self.assertEqual(payload["forward_pe"], 28.4)
        self.assertEqual(payload["target_mean_price"], 255.0)
        self.assertEqual(payload["rating_distribution"]["strong_buy"], 12)
        self.assertIn("must not overwrite", payload["methodology_note"])

    def test_get_target_options_sentiment_handles_available_and_degradation(
        self,
    ) -> None:
        aapl_summary = OptionsSentimentSummary(
            ticker="AAPL",
            source_url="https://finance.yahoo.com/quote/AAPL",
            underlying_price=235.5,
            weekly=OptionsExpirationSummary(
                expiration_date=date(2026, 12, 4),
                days_to_expiration=6,
                atm_implied_volatility=0.29,
                put_call_oi_ratio=0.82,
                put_call_volume_ratio=0.71,
                call_open_interest=50_000,
                put_open_interest=41_000,
                total_open_interest=91_000,
                call_volume=10_000,
                put_volume=7_100,
                total_volume=17_100,
            ),
            monthly_30d=OptionsExpirationSummary(
                expiration_date=date(2026, 12, 31),
                days_to_expiration=33,
                atm_implied_volatility=0.26,
                put_call_oi_ratio=0.78,
                put_call_volume_ratio=0.65,
                call_open_interest=100_000,
                put_open_interest=78_000,
                total_open_interest=178_000,
                call_volume=20_000,
                put_volume=13_000,
                total_volume=33_000,
            ),
        )

        with patch(
            "stockagent.tools.market.market_analysis.fetch_options_sentiment",
            return_value=aapl_summary,
        ) as fetch_options:
            available_payload = json.loads(get_target_options_sentiment("aapl"))

        fetch_options.assert_called_once_with("aapl")
        self.assertTrue(available_payload["available"])
        self.assertEqual(available_payload["evidence_id"], "market-1")
        self.assertIn("0DTE", available_payload["methodology_note"])
        self.assertEqual(
            available_payload["summary"]["weekly"]["expiration_date"],
            "2026-12-04",
        )
        self.assertEqual(
            available_payload["summary"]["weekly"]["days_to_expiration"],
            6,
        )
        self.assertEqual(
            available_payload["summary"]["weekly"]["atm_implied_volatility"],
            0.29,
        )
        self.assertEqual(
            available_payload["summary"]["monthly_30d"]["expiration_date"],
            "2026-12-31",
        )
        self.assertEqual(
            available_payload["summary"]["monthly_30d"]["atm_implied_volatility"],
            0.26,
        )

        with patch(
            "stockagent.tools.market.market_analysis.fetch_options_sentiment",
            return_value=None,
        ):
            degraded_payload = json.loads(get_target_options_sentiment("brka"))

        self.assertFalse(degraded_payload["available"])
        self.assertEqual(degraded_payload["ticker"], "BRKA")
        self.assertIsNone(degraded_payload["summary"])
        self.assertIn("options", degraded_payload["reason"])

    def test_get_market_options_sentiment_fetches_spy_and_qqq_with_independent_degradation(
        self,
    ) -> None:
        spy_summary = OptionsSentimentSummary(
            ticker="SPY",
            source_url="https://finance.yahoo.com/quote/SPY",
            underlying_price=600.0,
            weekly=OptionsExpirationSummary(
                expiration_date=date(2026, 12, 4),
                days_to_expiration=6,
                atm_implied_volatility=0.14,
                put_call_oi_ratio=1.25,
                put_call_volume_ratio=1.15,
                call_open_interest=250_000,
                put_open_interest=312_500,
                total_open_interest=562_500,
                call_volume=50_000,
                put_volume=57_500,
                total_volume=107_500,
            ),
            monthly_30d=OptionsExpirationSummary(
                expiration_date=date(2026, 12, 31),
                days_to_expiration=33,
                atm_implied_volatility=0.13,
                put_call_oi_ratio=1.20,
                put_call_volume_ratio=1.10,
                call_open_interest=500_000,
                put_open_interest=600_000,
                total_open_interest=1_100_000,
                call_volume=100_000,
                put_volume=110_000,
                total_volume=210_000,
            ),
        )
        qqq_summary = OptionsSentimentSummary(
            ticker="QQQ",
            source_url="https://finance.yahoo.com/quote/QQQ",
            underlying_price=510.0,
            weekly=None,
            monthly_30d=OptionsExpirationSummary(
                expiration_date=date(2026, 12, 31),
                days_to_expiration=33,
                atm_implied_volatility=0.18,
                put_call_oi_ratio=1.05,
                put_call_volume_ratio=0.95,
                call_open_interest=400_000,
                put_open_interest=420_000,
                total_open_interest=820_000,
                call_volume=90_000,
                put_volume=85_500,
                total_volume=175_500,
            ),
        )

        with patch(
            "stockagent.tools.market.market_analysis.fetch_options_sentiment",
            side_effect=lambda t: {"SPY": spy_summary, "QQQ": qqq_summary}[t],
        ) as fetch_options:
            full_payload = json.loads(get_market_options_sentiment())

        self.assertEqual(
            [call.args[0] for call in fetch_options.call_args_list],
            ["SPY", "QQQ"],
        )
        self.assertEqual(full_payload["available_tickers"], ["SPY", "QQQ"])
        self.assertEqual(full_payload["unavailable"], {})
        self.assertIn("0DTE", full_payload["methodology_note"])
        self.assertEqual(
            full_payload["benchmarks"]["SPY"]["summary"]["weekly"]["atm_implied_volatility"],
            0.14,
        )
        self.assertEqual(
            full_payload["benchmarks"]["SPY"]["summary"]["monthly_30d"]["atm_implied_volatility"],
            0.13,
        )
        self.assertIsNone(full_payload["benchmarks"]["QQQ"]["summary"]["weekly"])
        self.assertEqual(
            full_payload["benchmarks"]["QQQ"]["summary"]["monthly_30d"]["atm_implied_volatility"],
            0.18,
        )

        # Partial degradation: SPY available while QQQ unavailable.
        with patch(
            "stockagent.tools.market.market_analysis.fetch_options_sentiment",
            side_effect=lambda t: spy_summary if t == "SPY" else None,
        ):
            partial_payload = json.loads(get_market_options_sentiment())

        self.assertEqual(partial_payload["available_tickers"], ["SPY"])
        self.assertIn("QQQ", partial_payload["unavailable"])
        self.assertTrue(partial_payload["benchmarks"]["SPY"]["available"])
        self.assertFalse(partial_payload["benchmarks"]["QQQ"]["available"])
        self.assertIsNone(partial_payload["benchmarks"]["QQQ"]["summary"])


if __name__ == "__main__":
    unittest.main()
