from __future__ import annotations

from typing import TypedDict as _TypedDict

from stockagent.agents.state import Evidence as _Evidence
from stockagent.agents.state import MarketInputs as _MarketInputs
from stockagent.financials import (
    AnnualFinancialSnapshot as _AnnualFinancialSnapshot,
)
from stockagent.financials import (
    SecFilingReference as _SecFilingReference,
)
from stockagent.fundamentals import analysis as _analysis
from stockagent.market import analysis as _market_analysis

__all__ = ["build_fundamentals_facts", "build_valuation_facts"]

_MARKET_EVIDENCE_ID = "market-1"
_FINANCIALS_CURRENCY = "USD"


class _FundamentalsFacts(_TypedDict):
    annual_financials: list[_AnnualFinancialSnapshot]
    financial_filings: list[_SecFilingReference]


class _ValuationFacts(_TypedDict):
    market_inputs: _MarketInputs
    market_evidence: _Evidence
    pe_ratio: float | None
    pb_ratio: float | None
    ps_ratio: float | None


def build_fundamentals_facts(
    ticker: str,
    years: int,
) -> _FundamentalsFacts:
    """Build report-facing fundamentals facts from the typed financial analysis."""
    analysis = _analysis.analyze_fundamentals(ticker, years)
    snapshots: list[_AnnualFinancialSnapshot] = []
    filings: list[_SecFilingReference] = []
    for annual_fundamentals in analysis.annual_fundamentals:
        record = annual_fundamentals.record

        snapshots.append(
            _AnnualFinancialSnapshot(
                fiscal_year=annual_fundamentals.fiscal_year,
                revenue=record.revenue,
                net_income=record.net_income,
                operating_cash_flow=record.operating_cash_flow,
                capex=record.capex,
                free_cash_flow=annual_fundamentals.cash_flow.free_cash_flow,
                gross_margin=annual_fundamentals.profitability.gross_margin,
                net_margin=annual_fundamentals.profitability.net_margin,
                revenue_growth=annual_fundamentals.growth.revenue_growth,
            )
        )
        if record.filing is not None:
            filings.append(record.filing)

    return {
        "annual_financials": snapshots,
        "financial_filings": filings,
    }


def build_valuation_facts(
    ticker: str,
    years: int,
) -> _ValuationFacts:
    """Build report-facing valuation facts from deterministic market and financial data."""
    quote = _market_analysis.fetch_market_quote(ticker)
    analysis = _analysis.analyze_fundamentals(ticker, years)

    market_inputs = _MarketInputs(
        price=quote.price,
        market_cap=quote.market_cap,
        currency=quote.currency,
        as_of=quote.as_of,
        evidence_id=_MARKET_EVIDENCE_ID,
    )
    market_evidence = _Evidence(
        id=_MARKET_EVIDENCE_ID,
        kind="market_data",
        title=f"{quote.ticker} 行情快照",
        url=quote.source_url,
        publisher="Yahoo Finance",
        published_date=quote.as_of.date() if quote.as_of is not None else None,
        excerpt=None,
        source_agent="valuation_analyst",
    )

    if (
        quote.currency is not None
        and quote.currency.upper() != _FINANCIALS_CURRENCY
    ):
        pe_ratio: float | None = None
        pb_ratio: float | None = None
        ps_ratio: float | None = None
    else:
        valuation = _analysis.analyze_valuation(
            analysis.annual_fundamentals,
            price=quote.price,
            market_cap=quote.market_cap,
        )
        pe_ratio = valuation.pe_ratio
        pb_ratio = valuation.pb_ratio
        ps_ratio = valuation.ps_ratio

    return {
        "market_inputs": market_inputs,
        "market_evidence": market_evidence,
        "pe_ratio": pe_ratio,
        "pb_ratio": pb_ratio,
        "ps_ratio": ps_ratio,
    }
