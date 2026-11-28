from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from typing import Any

from stockagent.market import OptionsSentimentSummary, PriceVolumeSummary
from stockagent.market import analysis as market_analysis

_MARKET_EVIDENCE_ID = "market-1"
_MARKET_OPTIONS_BENCHMARKS = ("SPY", "QQQ")


def get_market_quote(ticker: str) -> str:
    """Fetch deterministic Yahoo Finance quote metadata for one ticker as JSON."""
    quote = market_analysis.fetch_market_quote(ticker)
    return _to_json(
        {
            "ticker": quote.ticker,
            "evidence_id": _MARKET_EVIDENCE_ID,
            "source": "Yahoo Finance",
            "source_url": quote.source_url,
            "price": quote.price,
            "market_cap": quote.market_cap,
            "currency": quote.currency,
            "as_of": quote.as_of,
            "exchange": quote.exchange,
            "regular_market_volume": quote.regular_market_volume,
            "fifty_two_week_high": quote.fifty_two_week_high,
            "fifty_two_week_low": quote.fifty_two_week_low,
            "beta": quote.beta,
            "reference_multiples": {
                "trailing_pe": quote.trailing_pe,
                "forward_pe": quote.forward_pe,
                "price_to_book": quote.price_to_book,
                "enterprise_to_ebitda": quote.enterprise_to_ebitda,
            },
        }
    )


def get_peer_valuation_metrics(tickers: list[str]) -> str:
    """Fetch batch comparable valuation multiples for peer tickers as JSON."""
    peers = market_analysis.fetch_peer_valuation(tickers)
    available_peers: list[dict[str, Any]] = []
    unavailable: dict[str, str] = {}

    for peer in peers:
        if not peer.is_available:
            unavailable[peer.ticker] = peer.error or "peer quote unavailable"
            continue
        available_peers.append(
            {
                "ticker": peer.ticker,
                "company_name": peer.company_name,
                "currency": peer.currency,
                "market_cap": peer.market_cap,
                "trailing_pe": peer.trailing_pe,
                "forward_pe": peer.forward_pe,
                "price_to_book": peer.price_to_book,
                "price_to_sales": peer.price_to_sales,
                "enterprise_to_ebitda": peer.enterprise_to_ebitda,
                "as_of": peer.as_of,
                "source_url": peer.source_url,
            }
        )

    return _to_json(
        {
            "source": "Yahoo Finance",
            "peers": available_peers,
            "unavailable": unavailable,
            "methodology_note": (
                "Peer multiples reflect Yahoo Finance TTM/Forward reference metrics; "
                "distinguish clearly from local deterministic FY valuation ratios."
            ),
        }
    )


def get_price_volume_summary(ticker: str) -> str:
    """Compute pure-Python daily price, drawdown, volume, and volatility summary as JSON."""
    summary = market_analysis.analyze_price_volume(ticker)
    return _to_json(
        {
            "ticker": summary.ticker,
            "evidence_id": _MARKET_EVIDENCE_ID,
            "source": "Yahoo Finance",
            "as_of_date": summary.as_of_date,
            "latest_close": summary.latest_close,
            "observation_count": summary.observation_count,
            "fifty_two_week": {
                "high": summary.fifty_two_week_high,
                "low": summary.fifty_two_week_low,
                "position": summary.fifty_two_week_position,
            },
            "returns": {
                "1m": summary.return_1m,
                "3m": summary.return_3m,
                "6m": summary.return_6m,
                "1y": summary.return_1y,
            },
            "max_drawdowns": {
                "1m": summary.max_drawdown_1m,
                "3m": summary.max_drawdown_3m,
                "6m": summary.max_drawdown_6m,
                "1y": summary.max_drawdown_1y,
            },
            "volume": {
                "avg_10d": summary.avg_volume_10d,
                "avg_20d": summary.avg_volume_20d,
                "avg_60d": summary.avg_volume_60d,
                "latest_to_20d_avg": summary.latest_volume_to_20d_avg,
                "ratio_20d_to_60d": summary.volume_ratio_20d_to_60d,
            },
            "annualized_volatility": {
                "60d": summary.volatility_60d,
                "252d": summary.volatility_252d,
            },
            "unavailable": _price_volume_unavailable_reasons(summary),
        }
    )


def get_consensus_estimates(ticker: str) -> str:
    """Fetch Wall Street consensus estimates (Forward PE, target price, ratings) as JSON."""
    consensus = market_analysis.fetch_consensus_estimates(ticker)
    return _to_json(
        {
            "ticker": consensus.ticker,
            "evidence_id": _MARKET_EVIDENCE_ID,
            "source": "Yahoo Finance",
            "source_url": consensus.source_url,
            "currency": consensus.currency,
            "as_of": consensus.as_of,
            "forward_pe": consensus.forward_pe,
            "target_mean_price": consensus.target_mean_price,
            "target_median_price": consensus.target_median_price,
            "target_high_price": consensus.target_high_price,
            "target_low_price": consensus.target_low_price,
            "analyst_count": consensus.analyst_count,
            "recommendation_mean": consensus.recommendation_mean,
            "recommendation_key": consensus.recommendation_key,
            "rating_distribution": consensus.rating_distribution,
            "methodology_note": (
                "Wall Street consensus and Forward PE are market-expectation reference "
                "anchors only and must not overwrite local deterministic FY PE/PB/PS."
            ),
        }
    )


_OPTIONS_UNAVAILABLE_REASON = (
    "no usable non-0DTE weekly or 30-day near-month options chain available"
)
_OPTIONS_METHODOLOGY_NOTE = (
    "Excludes same-day (0DTE) expirations; provides weekly (current/upcoming week) "
    "and ~30-day near-month snapshots separately when available."
)


def get_target_options_sentiment(ticker: str) -> str:
    """Fetch non-0DTE weekly and ~30-day near-month options sentiment for the target company."""
    normalized_ticker = ticker.strip().upper()
    summary = market_analysis.fetch_options_sentiment(ticker)
    if summary is None:
        return _to_json(
            {
                "ticker": normalized_ticker,
                "available": False,
                "source": "Yahoo Finance",
                "summary": None,
                "reason": _OPTIONS_UNAVAILABLE_REASON,
                "methodology_note": _OPTIONS_METHODOLOGY_NOTE,
            }
        )
    return _to_json(
        {
            "ticker": summary.ticker,
            "available": True,
            "evidence_id": _MARKET_EVIDENCE_ID,
            "source": "Yahoo Finance",
            "source_url": summary.source_url,
            "summary": summary,
            "methodology_note": _OPTIONS_METHODOLOGY_NOTE,
        }
    )


def get_market_options_sentiment() -> str:
    """Fetch non-0DTE weekly and ~30-day near-month broad market options sentiment for SPY and QQQ."""
    benchmarks: dict[str, dict[str, Any]] = {}
    available_tickers: list[str] = []
    unavailable: dict[str, str] = {}

    for benchmark_ticker in _MARKET_OPTIONS_BENCHMARKS:
        summary = market_analysis.fetch_options_sentiment(benchmark_ticker)
        benchmarks[benchmark_ticker] = _format_benchmark_options(
            ticker=benchmark_ticker,
            summary=summary,
        )
        if summary is None:
            unavailable[benchmark_ticker] = _OPTIONS_UNAVAILABLE_REASON
        else:
            available_tickers.append(benchmark_ticker)

    return _to_json(
        {
            "source": "Yahoo Finance",
            "benchmarks": benchmarks,
            "available_tickers": available_tickers,
            "unavailable": unavailable,
            "methodology_note": _OPTIONS_METHODOLOGY_NOTE,
        }
    )


def _format_benchmark_options(
    *,
    ticker: str,
    summary: OptionsSentimentSummary | None,
) -> dict[str, Any]:
    if summary is None:
        return {
            "ticker": ticker,
            "available": False,
            "source": "Yahoo Finance",
            "summary": None,
            "reason": _OPTIONS_UNAVAILABLE_REASON,
        }
    return {
        "ticker": summary.ticker,
        "available": True,
        "source": "Yahoo Finance",
        "source_url": summary.source_url,
        "summary": summary,
    }


def _price_volume_unavailable_reasons(summary: PriceVolumeSummary) -> dict[str, str]:
    reasons: dict[str, str] = {}
    if summary.fifty_two_week_position is None:
        reasons["fifty_two_week_position"] = "insufficient samples or flat 52-week range"
    for label, value in (
        ("return_1m", summary.return_1m),
        ("return_3m", summary.return_3m),
        ("return_6m", summary.return_6m),
        ("return_1y", summary.return_1y),
        ("avg_volume_10d", summary.avg_volume_10d),
        ("avg_volume_20d", summary.avg_volume_20d),
        ("avg_volume_60d", summary.avg_volume_60d),
        ("volatility_60d", summary.volatility_60d),
        ("volatility_252d", summary.volatility_252d),
    ):
        if value is None:
            reasons[label] = "insufficient historical observations"
    return reasons


def _to_json(value: Any) -> str:
    """Serialize market quote data for an LLM tool without altering missingness."""
    return json.dumps(
        _serialize(value),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )


def _serialize(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if is_dataclass(value):
        return _serialize(asdict(value))
    if isinstance(value, dict):
        return {str(key): _serialize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize(item) for item in value]
    return value
