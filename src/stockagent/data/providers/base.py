from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from stockagent.financials import FinancialRecord
from stockagent.market import (
    ConsensusEstimate,
    MarketQuoteSnapshot,
    OhlcvBar,
    OptionsSentimentSummary,
    PeerValuation,
)


class FinancialsProvider(Protocol):
    """Common interface for providers that supply standardized financial records."""

    def fetch_annual_records(
        self,
        ticker: str,
        years: int,
    ) -> list[FinancialRecord]:
        """Return standardized annual records for the requested recent-year window."""
        ...


class MarketDataProvider(Protocol):
    """Common interface for providers that supply standardized market data."""

    def fetch_quote(self, ticker: str) -> MarketQuoteSnapshot:
        """Return a standardized market quote snapshot for the requested ticker."""
        ...

    def fetch_peer_quotes(
        self,
        tickers: Sequence[str],
    ) -> list[PeerValuation]:
        """Return comparable valuations for peers, degrading single failures."""
        ...

    def fetch_price_history(
        self,
        ticker: str,
        *,
        period: str = "2y",
    ) -> list[OhlcvBar]:
        """Return standardized daily OHLCV bars sorted ascending by trade date."""
        ...

    def fetch_consensus(self, ticker: str) -> ConsensusEstimate:
        """Return standardized Wall Street consensus estimates for one ticker."""
        ...

    def fetch_options_summary(
        self,
        ticker: str,
    ) -> OptionsSentimentSummary | None:
        """Return near-term options sentiment summary, or None when unavailable."""
        ...
