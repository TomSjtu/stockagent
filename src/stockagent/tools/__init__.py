"""Agent tool adapters."""

from stockagent.tools.financials import (
    compute_valuation_metrics,
    get_fundamentals_analysis,
)
from stockagent.tools.market import (
    get_consensus_estimates,
    get_market_options_sentiment,
    get_market_quote,
    get_peer_valuation_metrics,
    get_price_volume_summary,
    get_target_options_sentiment,
)
from stockagent.tools.search import web_search

__all__ = [
    "compute_valuation_metrics",
    "get_consensus_estimates",
    "get_fundamentals_analysis",
    "get_market_options_sentiment",
    "get_market_quote",
    "get_peer_valuation_metrics",
    "get_price_volume_summary",
    "get_target_options_sentiment",
    "web_search",
]
