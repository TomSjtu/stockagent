"""Agent tool adapters."""

from stockagent.tools.financials import (
    compute_valuation_metrics,
    get_fundamentals_analysis,
)
from stockagent.tools.market import get_market_quote
from stockagent.tools.search import web_search

__all__ = [
    "compute_valuation_metrics",
    "get_fundamentals_analysis",
    "get_market_quote",
    "web_search",
]
