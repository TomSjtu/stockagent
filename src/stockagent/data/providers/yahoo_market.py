from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import quote

from stockagent.data.errors import (
    NoDataError,
    ProviderError,
    ProviderRateLimitError,
    ProviderResponseError,
)
from stockagent.market import (
    AnalystRatingDistribution,
    ConsensusEstimate,
    MarketQuoteSnapshot,
    OhlcvBar,
    OptionContract,
    OptionsSentimentSummary,
    PeerValuation,
    compute_options_sentiment,
    select_option_expirations,
)
from stockagent.observability import get_logger

RawQuoteFetcher = Callable[[str], Mapping[str, Any]]
RawHistoryFetcher = Callable[[str, str], Sequence[Mapping[str, Any]]]
RawRecommendationsFetcher = Callable[[str], Mapping[str, Any] | None]
RawExpirationsFetcher = Callable[[str], Sequence[str]]
RawOptionChainFetcher = Callable[[str, str], Mapping[str, Any] | None]
TodayProvider = Callable[[], date]

_PRICE_KEYS = (
    "regularMarketPrice",
    "currentPrice",
    "previousClose",
    "regularMarketPreviousClose",
)
_COMPANY_NAME_KEYS = ("shortName", "longName", "displayName")
_EXCHANGE_KEYS = ("exchange", "fullExchangeName")
_VOLUME_KEYS = ("regularMarketVolume", "volume")
_AS_OF_KEYS = ("regularMarketTime", "as_of")
_PRICE_TO_SALES_KEYS = ("priceToSalesTrailing12Months", "priceToSales")


def _utc_today() -> date:
    return datetime.now(tz=timezone.utc).date()


def _default_yahoo_quote_fetcher(ticker: str) -> Mapping[str, Any]:
    """Fetch raw quote metadata from Yahoo Finance via yfinance."""
    import yfinance as yf

    info = yf.Ticker(ticker).info
    if not isinstance(info, Mapping):
        return {}
    return info


def _default_yahoo_history_fetcher(
    ticker: str,
    period: str,
) -> Sequence[Mapping[str, Any]]:
    """Fetch raw daily OHLCV rows from Yahoo Finance via yfinance."""
    import yfinance as yf

    history = yf.Ticker(ticker).history(
        period=period,
        interval="1d",
        auto_adjust=False,
    )
    if history is None or getattr(history, "empty", True):
        return []

    rows: list[dict[str, Any]] = []
    for index_value, row in history.iterrows():
        rows.append(
            {
                "date": index_value,
                "open": row.get("Open"),
                "high": row.get("High"),
                "low": row.get("Low"),
                "close": row.get("Close"),
                "volume": row.get("Volume"),
            }
        )
    return rows


def _default_yahoo_recommendations_fetcher(
    ticker: str,
) -> Mapping[str, Any] | None:
    """Fetch latest analyst rating counts from Yahoo Finance via yfinance."""
    import yfinance as yf

    summary = yf.Ticker(ticker).recommendations_summary
    if summary is None or getattr(summary, "empty", True):
        return None

    selected_row = None
    if "period" in summary.columns:
        current = summary[summary["period"] == "0m"]
        if not current.empty:
            selected_row = current.iloc[0]
    if selected_row is None:
        selected_row = summary.iloc[0]
    return {str(key): value for key, value in selected_row.items()}


def _default_yahoo_expirations_fetcher(ticker: str) -> Sequence[str]:
    """Fetch available option expiration dates from Yahoo Finance via yfinance."""
    import yfinance as yf

    expirations = yf.Ticker(ticker).options
    if not expirations:
        return ()
    return tuple(str(item) for item in expirations)


def _default_yahoo_option_chain_fetcher(
    ticker: str,
    expiration: str,
) -> Mapping[str, Any] | None:
    """Fetch calls and puts rows for one expiration date via yfinance."""
    import yfinance as yf

    chain = yf.Ticker(ticker).option_chain(expiration)
    if chain is None:
        return None
    return {
        "calls": _dataframe_to_records(getattr(chain, "calls", None)),
        "puts": _dataframe_to_records(getattr(chain, "puts", None)),
    }


def _dataframe_to_records(frame: object) -> list[dict[str, Any]]:
    if frame is None or getattr(frame, "empty", True):
        return []
    to_dict = getattr(frame, "to_dict", None)
    if not callable(to_dict):
        return []
    records = to_dict(orient="records")
    if not isinstance(records, list):
        return []
    return [dict(item) for item in records if isinstance(item, Mapping)]


class YahooMarketDataProvider:
    """Fetch standardized market quotes, peers, OHLCV, consensus, and options from Yahoo Finance."""

    provider_name = "yahoo"

    def __init__(
        self,
        quote_fetcher: RawQuoteFetcher = _default_yahoo_quote_fetcher,
        *,
        history_fetcher: RawHistoryFetcher = _default_yahoo_history_fetcher,
        recommendations_fetcher: RawRecommendationsFetcher = _default_yahoo_recommendations_fetcher,
        expirations_fetcher: RawExpirationsFetcher = _default_yahoo_expirations_fetcher,
        option_chain_fetcher: RawOptionChainFetcher = _default_yahoo_option_chain_fetcher,
        today_provider: TodayProvider = _utc_today,
    ) -> None:
        """Create a provider with injectable raw fetchers for offline testing."""
        self._quote_fetcher = quote_fetcher
        self._history_fetcher = history_fetcher
        self._recommendations_fetcher = recommendations_fetcher
        self._expirations_fetcher = expirations_fetcher
        self._option_chain_fetcher = option_chain_fetcher
        self._today_provider = today_provider

    def fetch_quote(self, ticker: str) -> MarketQuoteSnapshot:
        """Fetch one normalized market quote or raise a domain provider error."""
        normalized_ticker = _normalize_ticker(ticker)
        raw = self._fetch_raw_quote(normalized_ticker)

        price = _first_positive_float(raw, _PRICE_KEYS)
        market_cap = _to_positive_float(raw.get("marketCap"))
        if price is None and market_cap is None:
            raise NoDataError(
                ticker=normalized_ticker,
                provider=self.provider_name,
                detail="missing usable price and market cap",
            )

        return MarketQuoteSnapshot(
            ticker=normalized_ticker,
            source_url=_yahoo_quote_url(normalized_ticker),
            price=price,
            market_cap=market_cap,
            currency=_to_upper_str(raw.get("currency")),
            as_of=_first_datetime(raw, _AS_OF_KEYS),
            exchange=_first_str(raw, _EXCHANGE_KEYS),
            regular_market_volume=_first_non_negative_int(raw, _VOLUME_KEYS),
            fifty_two_week_high=_to_positive_float(raw.get("fiftyTwoWeekHigh")),
            fifty_two_week_low=_to_positive_float(raw.get("fiftyTwoWeekLow")),
            beta=_to_finite_float(raw.get("beta")),
            trailing_pe=_to_finite_float(raw.get("trailingPE")),
            forward_pe=_to_finite_float(raw.get("forwardPE")),
            price_to_book=_to_finite_float(raw.get("priceToBook")),
            enterprise_to_ebitda=_to_finite_float(raw.get("enterpriseToEbitda")),
        )

    def fetch_peer_quotes(
        self,
        tickers: Sequence[str],
    ) -> list[PeerValuation]:
        """Fetch comparable valuations for peers without failing on one bad ticker."""
        normalized_tickers = _normalize_ticker_sequence(tickers)
        logger = get_logger(__name__)
        peers: list[PeerValuation] = []

        for normalized_ticker in normalized_tickers:
            try:
                raw = self._fetch_raw_quote(normalized_ticker)
                peers.append(
                    self._normalize_peer_valuation(normalized_ticker, raw)
                )
            except Exception as exc:
                logger.warning(
                    "同行行情获取失败，已降级记录: ticker=%s error=%s",
                    normalized_ticker,
                    exc,
                )
                peers.append(
                    PeerValuation(
                        ticker=normalized_ticker,
                        source_url=_yahoo_quote_url(normalized_ticker),
                        error=str(exc),
                    )
                )

        return peers

    def fetch_price_history(
        self,
        ticker: str,
        *,
        period: str = "2y",
    ) -> list[OhlcvBar]:
        """Fetch and normalize daily OHLCV bars sorted ascending by trade_date."""
        normalized_ticker = _normalize_ticker(ticker)
        try:
            raw_rows = self._history_fetcher(normalized_ticker, period)
        except ProviderError:
            raise
        except Exception as exc:
            raise self._wrap_provider_exception(normalized_ticker, exc) from exc

        if raw_rows is None:
            raise NoDataError(
                ticker=normalized_ticker,
                provider=self.provider_name,
                detail="no price history returned",
            )
        if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes)):
            raise ProviderResponseError(
                ticker=normalized_ticker,
                provider=self.provider_name,
                detail="price history payload must be a sequence of mappings",
            )

        bars_by_date: dict[date, OhlcvBar] = {}
        for row in raw_rows:
            if not isinstance(row, Mapping):
                continue
            bar = _normalize_ohlcv_bar(row)
            if bar is not None:
                bars_by_date[bar.trade_date] = bar

        if not bars_by_date:
            raise NoDataError(
                ticker=normalized_ticker,
                provider=self.provider_name,
                detail="no usable daily price history returned",
            )
        return [bars_by_date[trade_date] for trade_date in sorted(bars_by_date)]

    def fetch_consensus(self, ticker: str) -> ConsensusEstimate:
        """Fetch Wall Street consensus estimates for one security."""
        normalized_ticker = _normalize_ticker(ticker)
        raw = self._fetch_raw_quote(normalized_ticker)

        rating_distribution = self._fetch_rating_distribution_optional(
            normalized_ticker
        )
        return ConsensusEstimate(
            ticker=normalized_ticker,
            source_url=_yahoo_quote_url(normalized_ticker),
            currency=_to_upper_str(raw.get("currency")),
            as_of=_first_datetime(raw, _AS_OF_KEYS),
            forward_pe=_to_finite_float(raw.get("forwardPE")),
            target_mean_price=_to_positive_float(raw.get("targetMeanPrice")),
            target_median_price=_to_positive_float(raw.get("targetMedianPrice")),
            target_high_price=_to_positive_float(raw.get("targetHighPrice")),
            target_low_price=_to_positive_float(raw.get("targetLowPrice")),
            analyst_count=_to_positive_int(raw.get("numberOfAnalystOpinions")),
            recommendation_mean=_to_positive_float(raw.get("recommendationMean")),
            recommendation_key=_to_str(raw.get("recommendationKey")),
            rating_distribution=rating_distribution,
        )

    def fetch_options_summary(
        self,
        ticker: str,
    ) -> OptionsSentimentSummary | None:
        """Fetch weekly and ~30-day near-month options sentiment, or None when unavailable."""
        normalized_ticker = _normalize_ticker(ticker)
        logger = get_logger(__name__)

        try:
            expirations = self._expirations_fetcher(normalized_ticker)
        except Exception as exc:
            logger.warning(
                "期权到期日列表不可用，已降级返回 None: ticker=%s error=%s",
                normalized_ticker,
                exc,
            )
            return None

        if not expirations:
            return None

        reference_date = self._today_provider()
        selected = select_option_expirations(
            expirations,
            reference_date=reference_date,
        )
        if selected.weekly is None and selected.monthly_30d is None:
            return None

        weekly_payload = (
            self._fetch_option_contracts_optional(normalized_ticker, selected.weekly)
            if selected.weekly is not None
            else None
        )
        monthly_payload = (
            self._fetch_option_contracts_optional(
                normalized_ticker,
                selected.monthly_30d,
            )
            if selected.monthly_30d is not None
            else None
        )
        if weekly_payload is None and monthly_payload is None:
            return None

        underlying_price, as_of = self._fetch_underlying_context_optional(
            normalized_ticker
        )
        return compute_options_sentiment(
            normalized_ticker,
            _yahoo_quote_url(normalized_ticker),
            weekly=(
                (selected.weekly, weekly_payload[0], weekly_payload[1])
                if selected.weekly is not None and weekly_payload is not None
                else None
            ),
            monthly_30d=(
                (selected.monthly_30d, monthly_payload[0], monthly_payload[1])
                if selected.monthly_30d is not None and monthly_payload is not None
                else None
            ),
            underlying_price=underlying_price,
            as_of=as_of,
            reference_date=reference_date,
        )

    def _fetch_option_contracts_optional(
        self,
        normalized_ticker: str,
        expiration_date: date,
    ) -> tuple[list[OptionContract], list[OptionContract]] | None:
        try:
            raw_chain = self._option_chain_fetcher(
                normalized_ticker,
                expiration_date.isoformat(),
            )
        except Exception as exc:
            get_logger(__name__).warning(
                "期权链拉取失败，该期限已降级为 None: ticker=%s expiration=%s error=%s",
                normalized_ticker,
                expiration_date.isoformat(),
                exc,
            )
            return None

        if not isinstance(raw_chain, Mapping):
            return None

        calls = _normalize_option_contracts(raw_chain.get("calls"))
        puts = _normalize_option_contracts(raw_chain.get("puts"))
        if not calls and not puts:
            return None
        return calls, puts

    def _fetch_raw_quote(self, normalized_ticker: str) -> Mapping[str, Any]:
        try:
            raw = self._quote_fetcher(normalized_ticker)
        except ProviderError:
            raise
        except Exception as exc:
            raise self._wrap_provider_exception(normalized_ticker, exc) from exc

        if raw is None:
            raise NoDataError(
                ticker=normalized_ticker,
                provider=self.provider_name,
                detail="no quote payload returned",
            )
        if not isinstance(raw, Mapping):
            raise ProviderResponseError(
                ticker=normalized_ticker,
                provider=self.provider_name,
                detail="quote payload must be a mapping",
            )
        if not raw:
            raise NoDataError(
                ticker=normalized_ticker,
                provider=self.provider_name,
                detail="empty quote payload returned",
            )
        return raw

    def _normalize_peer_valuation(
        self,
        normalized_ticker: str,
        raw: Mapping[str, Any],
    ) -> PeerValuation:
        market_cap = _to_positive_float(raw.get("marketCap"))
        trailing_pe = _to_finite_float(raw.get("trailingPE"))
        forward_pe = _to_finite_float(raw.get("forwardPE"))
        price_to_book = _to_finite_float(raw.get("priceToBook"))
        price_to_sales = _first_finite_float(raw, _PRICE_TO_SALES_KEYS)
        enterprise_to_ebitda = _to_finite_float(raw.get("enterpriseToEbitda"))
        price = _first_positive_float(raw, _PRICE_KEYS)

        if (
            price is None
            and market_cap is None
            and trailing_pe is None
            and forward_pe is None
            and price_to_book is None
            and price_to_sales is None
            and enterprise_to_ebitda is None
        ):
            raise NoDataError(
                ticker=normalized_ticker,
                provider=self.provider_name,
                detail="missing usable valuation fields for peer",
            )

        return PeerValuation(
            ticker=normalized_ticker,
            source_url=_yahoo_quote_url(normalized_ticker),
            company_name=_first_str(raw, _COMPANY_NAME_KEYS),
            currency=_to_upper_str(raw.get("currency")),
            market_cap=market_cap,
            trailing_pe=trailing_pe,
            forward_pe=forward_pe,
            price_to_book=price_to_book,
            price_to_sales=price_to_sales,
            enterprise_to_ebitda=enterprise_to_ebitda,
            as_of=_first_datetime(raw, _AS_OF_KEYS),
        )

    def _fetch_rating_distribution_optional(
        self,
        normalized_ticker: str,
    ) -> AnalystRatingDistribution | None:
        try:
            raw = self._recommendations_fetcher(normalized_ticker)
        except Exception as exc:
            get_logger(__name__).warning(
                "分析师评级分布不可用，已降级为 None: ticker=%s error=%s",
                normalized_ticker,
                exc,
            )
            return None

        if not isinstance(raw, Mapping):
            return None
        strong_buy = _to_non_negative_int(raw.get("strongBuy")) or 0
        buy = _to_non_negative_int(raw.get("buy")) or 0
        hold = _to_non_negative_int(raw.get("hold")) or 0
        sell = _to_non_negative_int(raw.get("sell")) or 0
        strong_sell = _to_non_negative_int(raw.get("strongSell")) or 0
        distribution = AnalystRatingDistribution(
            strong_buy=strong_buy,
            buy=buy,
            hold=hold,
            sell=sell,
            strong_sell=strong_sell,
        )
        return distribution if distribution.total > 0 else None

    def _fetch_underlying_context_optional(
        self,
        normalized_ticker: str,
    ) -> tuple[float | None, datetime | None]:
        try:
            raw = self._fetch_raw_quote(normalized_ticker)
        except Exception:
            return None, None
        return _first_positive_float(raw, _PRICE_KEYS), _first_datetime(raw, _AS_OF_KEYS)

    def _wrap_provider_exception(
        self,
        normalized_ticker: str,
        exc: Exception,
    ) -> ProviderError:
        if _is_rate_limit_error(exc):
            return ProviderRateLimitError(
                f"Rate limited for {normalized_ticker!r} from {self.provider_name}: {exc}"
            )
        return ProviderResponseError(
            ticker=normalized_ticker,
            provider=self.provider_name,
            detail=str(exc),
        )


def _normalize_ticker(ticker: str) -> str:
    normalized = ticker.strip().upper()
    if not normalized:
        raise ValueError("ticker must be a non-empty string")
    return normalized


def _normalize_ticker_sequence(tickers: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    normalized: list[str] = []
    for raw_ticker in tickers:
        if not isinstance(raw_ticker, str):
            continue
        cleaned = raw_ticker.strip().upper()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        normalized.append(cleaned)
    if not normalized:
        raise ValueError("tickers must contain at least one non-empty ticker")
    return normalized


def _normalize_ohlcv_bar(row: Mapping[str, Any]) -> OhlcvBar | None:
    trade_date = _to_date(
        row.get("trade_date")
        if "trade_date" in row
        else row.get("date", row.get("Date"))
    )
    if trade_date is None:
        return None
    close = _to_positive_float(row.get("close", row.get("Close")))
    if close is None:
        return None
    return OhlcvBar(
        trade_date=trade_date,
        open=_to_positive_float(row.get("open", row.get("Open"))),
        high=_to_positive_float(row.get("high", row.get("High"))),
        low=_to_positive_float(row.get("low", row.get("Low"))),
        close=close,
        volume=_to_non_negative_int(row.get("volume", row.get("Volume"))),
    )


def _normalize_option_contracts(raw_rows: object) -> list[OptionContract]:
    if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes)):
        return []
    contracts: list[OptionContract] = []
    for row in raw_rows:
        if not isinstance(row, Mapping):
            continue
        strike = _to_positive_float(row.get("strike"))
        if strike is None:
            continue
        iv = _to_positive_float(
            row.get("impliedVolatility", row.get("implied_volatility"))
        )
        oi = _to_non_negative_int(
            row.get("openInterest", row.get("open_interest"))
        )
        vol = _to_non_negative_int(row.get("volume"))
        contracts.append(
            OptionContract(
                strike=strike,
                implied_volatility=iv,
                open_interest=oi,
                volume=vol,
            )
        )
    return contracts


def _yahoo_quote_url(ticker: str) -> str:
    return f"https://finance.yahoo.com/quote/{quote(ticker, safe='.-')}"


def _is_rate_limit_error(exc: Exception) -> bool:
    type_name = type(exc).__name__.lower()
    if "ratelimit" in type_name:
        return True
    response = getattr(exc, "response", None)
    if getattr(response, "status_code", None) == 429:
        return True
    message = str(exc).lower()
    return (
        "429" in message
        or "too many requests" in message
        or "rate limit" in message
    )


def _to_finite_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed):
        return None
    return parsed


def _first_finite_float(
    raw: Mapping[str, Any],
    keys: tuple[str, ...],
) -> float | None:
    for key in keys:
        parsed = _to_finite_float(raw.get(key))
        if parsed is not None:
            return parsed
    return None


def _to_positive_float(value: object) -> float | None:
    parsed = _to_finite_float(value)
    if parsed is None or parsed <= 0:
        return None
    return parsed


def _first_positive_float(
    raw: Mapping[str, Any],
    keys: tuple[str, ...],
) -> float | None:
    for key in keys:
        parsed = _to_positive_float(raw.get(key))
        if parsed is not None:
            return parsed
    return None


def _to_non_negative_int(value: object) -> int | None:
    parsed = _to_finite_float(value)
    if parsed is None or parsed < 0:
        return None
    return int(parsed)


def _to_positive_int(value: object) -> int | None:
    parsed = _to_non_negative_int(value)
    if parsed is None or parsed <= 0:
        return None
    return parsed


def _first_non_negative_int(
    raw: Mapping[str, Any],
    keys: tuple[str, ...],
) -> int | None:
    for key in keys:
        parsed = _to_non_negative_int(raw.get(key))
        if parsed is not None:
            return parsed
    return None


def _to_str(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def _to_upper_str(value: object) -> str | None:
    stripped = _to_str(value)
    return stripped.upper() if stripped is not None else None


def _first_str(raw: Mapping[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        parsed = _to_str(raw.get(key))
        if parsed is not None:
            return parsed
    return None


def _to_date(value: object) -> date | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    to_pydatetime = getattr(value, "to_pydatetime", None)
    if callable(to_pydatetime):
        py_dt = to_pydatetime()
        if isinstance(py_dt, datetime):
            return py_dt.date()
        if isinstance(py_dt, date):
            return py_dt
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            return date.fromisoformat(stripped[:10])
        except ValueError:
            parsed = _to_aware_datetime(stripped)
            return parsed.date() if parsed is not None else None
    return None


def _to_aware_datetime(value: object) -> datetime | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return None
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        normalized = stripped[:-1] + "+00:00" if stripped.endswith("Z") else stripped
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError:
            return None
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed
    return None


def _first_datetime(
    raw: Mapping[str, Any],
    keys: tuple[str, ...],
) -> datetime | None:
    for key in keys:
        parsed = _to_aware_datetime(raw.get(key))
        if parsed is not None:
            return parsed
    return None
