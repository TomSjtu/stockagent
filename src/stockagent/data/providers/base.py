from __future__ import annotations

from typing import Protocol

from stockagent.financials import FinancialRecord
from stockagent.market import MarketQuoteSnapshot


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
    """Common interface for providers that supply standardized market quotes."""

    def fetch_quote(self, ticker: str) -> MarketQuoteSnapshot:
        """Return a standardized market quote snapshot for the requested ticker."""
        ...
