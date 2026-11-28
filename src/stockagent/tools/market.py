from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from typing import Any

from stockagent.market import analysis as market_analysis

_MARKET_EVIDENCE_ID = "market-1"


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
