from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

from stockagent.data.errors import (
    NoDataError,
    ProviderError,
    ProviderRateLimitError,
    ProviderResponseError,
)
from stockagent.market import MarketQuoteSnapshot

RawQuoteFetcher = Callable[[str], Mapping[str, Any]]

_PRICE_KEYS = (
    "regularMarketPrice",
    "currentPrice",
    "previousClose",
    "regularMarketPreviousClose",
)
_EXCHANGE_KEYS = ("exchange", "fullExchangeName")
_VOLUME_KEYS = ("regularMarketVolume", "volume")
_AS_OF_KEYS = ("regularMarketTime", "as_of")


def _default_yahoo_quote_fetcher(ticker: str) -> Mapping[str, Any]:
    """Fetch raw quote metadata from Yahoo Finance via yfinance."""
    import yfinance as yf

    info = yf.Ticker(ticker).info
    if not isinstance(info, Mapping):
        return {}
    return info


class YahooMarketDataProvider:
    """Fetch standardized market quote snapshots from Yahoo Finance."""

    provider_name = "yahoo"

    def __init__(
        self,
        quote_fetcher: RawQuoteFetcher = _default_yahoo_quote_fetcher,
    ) -> None:
        """Create a provider with an injectable raw quote fetcher."""
        self._quote_fetcher = quote_fetcher

    def fetch_quote(self, ticker: str) -> MarketQuoteSnapshot:
        """Fetch one normalized market quote or raise a domain provider error."""
        normalized_ticker = ticker.strip().upper()
        if not normalized_ticker:
            raise ValueError("ticker must be a non-empty string")

        try:
            raw = self._quote_fetcher(normalized_ticker)
        except ProviderError:
            raise
        except Exception as exc:
            if _is_rate_limit_error(exc):
                raise ProviderRateLimitError(
                    f"Rate limited for {normalized_ticker!r} from {self.provider_name}: {exc}"
                ) from exc
            raise ProviderResponseError(
                ticker=normalized_ticker,
                provider=self.provider_name,
                detail=str(exc),
            ) from exc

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
