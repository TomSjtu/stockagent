from __future__ import annotations

from typing import TypedDict as _TypedDict

from stockagent.agents.state import Evidence as _Evidence
from stockagent.agents.state import MarketInputs as _MarketInputs
from stockagent.agents.state import MarketValuationSummary as _MarketValuationSummary
from stockagent.data.errors import ProviderError as _ProviderError
from stockagent.financials import (
    AnnualFinancialSnapshot as _AnnualFinancialSnapshot,
)
from stockagent.financials import (
    SecFilingReference as _SecFilingReference,
)
from stockagent.fundamentals import analysis as _analysis
from stockagent.market import ConsensusEstimate as _ConsensusEstimate
from stockagent.market import analysis as _market_analysis
from stockagent.observability import get_logger as _get_logger

__all__ = ["build_fundamentals_facts", "build_valuation_facts"]

_MARKET_EVIDENCE_ID = "market-1"
_FINANCIALS_CURRENCY = "USD"


class _FundamentalsFacts(_TypedDict):
    annual_financials: list[_AnnualFinancialSnapshot]
    financial_filings: list[_SecFilingReference]


class _ValuationFacts(_TypedDict):
    market_inputs: _MarketInputs
    market_evidence: _Evidence
    market_summary: _MarketValuationSummary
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
    consensus = _fetch_consensus_optional(ticker)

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

    forward_pe = (
        consensus.forward_pe
        if consensus is not None and consensus.forward_pe is not None
        else quote.forward_pe
    )
    market_summary = _MarketValuationSummary(
        price=quote.price,
        market_cap=quote.market_cap,
        currency=quote.currency,
        as_of=quote.as_of,
        fifty_two_week_low=quote.fifty_two_week_low,
        fifty_two_week_high=quote.fifty_two_week_high,
        pe_ratio=pe_ratio,
        pb_ratio=pb_ratio,
        ps_ratio=ps_ratio,
        forward_pe=forward_pe,
        target_mean_price=(
            consensus.target_mean_price if consensus is not None else None
        ),
        target_low_price=(
            consensus.target_low_price if consensus is not None else None
        ),
        target_high_price=(
            consensus.target_high_price if consensus is not None else None
        ),
        analyst_count=consensus.analyst_count if consensus is not None else None,
        evidence_id=_MARKET_EVIDENCE_ID,
    )

    return {
        "market_inputs": market_inputs,
        "market_evidence": market_evidence,
        "market_summary": market_summary,
        "pe_ratio": pe_ratio,
        "pb_ratio": pb_ratio,
        "ps_ratio": ps_ratio,
    }


def _fetch_consensus_optional(ticker: str) -> _ConsensusEstimate | None:
    """Fetch optional consensus reference data without failing deterministic valuation."""
    try:
        return _market_analysis.fetch_consensus_estimates(ticker)
    except _ProviderError as exc:
        _get_logger(__name__).warning(
            "华尔街一致预期暂不可用，行情快照将省略目标价参考: ticker=%s error=%s",
            ticker,
            exc,
        )
        return None
