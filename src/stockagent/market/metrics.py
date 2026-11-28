from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from statistics import mean, stdev

from stockagent.market.models import (
    OhlcvBar,
    OptionContract,
    OptionsExpirationSummary,
    OptionsSentimentSummary,
    PriceVolumeSummary,
    SelectedOptionExpirations,
)

_TRADING_DAYS_PER_YEAR = 252
_DAYS_52W = 365
_WINDOW_DAYS = {
    "1m": 30,
    "3m": 90,
    "6m": 180,
    "1y": 365,
}
_MIN_VALID_IV = 1e-4
_MONTHLY_TARGET_DAYS = 30
_MONTHLY_MIN_DAYS = 14
_MONTHLY_MAX_DAYS = 60


def compute_price_volume_summary(
    ticker: str,
    bars: Sequence[OhlcvBar],
) -> PriceVolumeSummary:
    """Compute price/volume/volatility metrics purely from daily OHLCV bars."""
    normalized_ticker = ticker.strip().upper()
    if not normalized_ticker:
        raise ValueError("ticker must be a non-empty string")

    ordered_bars = _normalize_bars(bars)
    close_bars = [
        bar
        for bar in ordered_bars
        if _is_positive_finite(bar.close)
    ]
    if not close_bars:
        return PriceVolumeSummary(ticker=normalized_ticker)

    latest_bar = close_bars[-1]
    latest_date = latest_bar.trade_date
    latest_close = latest_bar.close
    assert latest_close is not None

    high_52w, low_52w, pos_52w = _compute_52w_range(close_bars, latest_date, latest_close)

    return_1m, drawdown_1m = _compute_window_return_and_drawdown(
        close_bars, latest_date, _WINDOW_DAYS["1m"]
    )
    return_3m, drawdown_3m = _compute_window_return_and_drawdown(
        close_bars, latest_date, _WINDOW_DAYS["3m"]
    )
    return_6m, drawdown_6m = _compute_window_return_and_drawdown(
        close_bars, latest_date, _WINDOW_DAYS["6m"]
    )
    return_1y, drawdown_1y = _compute_window_return_and_drawdown(
        close_bars, latest_date, _WINDOW_DAYS["1y"]
    )

    (
        avg_vol_10d,
        avg_vol_20d,
        avg_vol_60d,
        latest_vol_ratio,
        vol_20_60_ratio,
    ) = _compute_volume_metrics(ordered_bars)
    vol_60d = _compute_annualized_volatility(close_bars, window=60)
    vol_252d = _compute_annualized_volatility(close_bars, window=252)

    return PriceVolumeSummary(
        ticker=normalized_ticker,
        as_of_date=latest_date,
        latest_close=latest_close,
        observation_count=len(close_bars),
        fifty_two_week_high=high_52w,
        fifty_two_week_low=low_52w,
        fifty_two_week_position=pos_52w,
        return_1m=return_1m,
        return_3m=return_3m,
        return_6m=return_6m,
        return_1y=return_1y,
        max_drawdown_1m=drawdown_1m,
        max_drawdown_3m=drawdown_3m,
        max_drawdown_6m=drawdown_6m,
        max_drawdown_1y=drawdown_1y,
        avg_volume_10d=avg_vol_10d,
        avg_volume_20d=avg_vol_20d,
        avg_volume_60d=avg_vol_60d,
        latest_volume_to_20d_avg=latest_vol_ratio,
        volume_ratio_20d_to_60d=vol_20_60_ratio,
        volatility_60d=vol_60d,
        volatility_252d=vol_252d,
    )


def select_option_expirations(
    expirations: Sequence[str | date],
    *,
    reference_date: date,
) -> SelectedOptionExpirations:
    """Select non-0DTE weekly (end of active week) and ~30-day near-month expirations.

    Rules:
    - Strictly excludes same-day (0DTE) and past expirations (`expiration > reference_date`).
    - `weekly`: latest valid expiration in the current ISO week (Mon-Sun), avoiding
      intra-week daily contracts on index ETFs. On Fri/Sat/Sun (or holiday-shortened
      weeks when `reference_date` itself is the week's last expiration), rolls to the
      latest expiration in the upcoming ISO week. Returns `None` if no weekly contract
      exists in that window.
    - `monthly_30d`: valid expiration distinct from `weekly` within [14, 60] calendar
      days of `reference_date` whose DTE is closest to 30 days (ties prefer >= 30 DTE).
    """
    parsed_dates = {
        parsed
        for raw in expirations
        if (parsed := _parse_expiration_date(raw)) is not None
    }
    future_dates = sorted(d for d in parsed_dates if d > reference_date)
    if not future_dates:
        return SelectedOptionExpirations()

    current_week_end = reference_date + timedelta(days=6 - reference_date.weekday())
    current_week_candidates = [d for d in future_dates if d <= current_week_end]

    weekly: date | None = None
    if current_week_candidates:
        weekly = max(current_week_candidates)
    elif reference_date.weekday() >= 4 or reference_date in parsed_dates:
        next_week_end = current_week_end + timedelta(days=7)
        next_week_candidates = [
            d for d in future_dates if current_week_end < d <= next_week_end
        ]
        if next_week_candidates:
            weekly = max(next_week_candidates)

    monthly_candidates = [
        d
        for d in future_dates
        if d != weekly
        and _MONTHLY_MIN_DAYS <= (d - reference_date).days <= _MONTHLY_MAX_DAYS
    ]
    monthly_30d: date | None = None
    if monthly_candidates:
        monthly_30d = min(
            monthly_candidates,
            key=lambda d: (
                abs((d - reference_date).days - _MONTHLY_TARGET_DAYS),
                (d - reference_date).days < _MONTHLY_TARGET_DAYS,
                d,
            ),
        )

    return SelectedOptionExpirations(
        weekly=weekly,
        monthly_30d=monthly_30d,
    )


def compute_options_expiration_summary(
    expiration_date: date,
    calls: Sequence[OptionContract],
    puts: Sequence[OptionContract],
    *,
    underlying_price: float | None = None,
    reference_date: date | None = None,
) -> OptionsExpirationSummary | None:
    """Aggregate one option expiration's contracts into a compact summary."""
    if not calls and not puts:
        return None

    call_oi = _sum_non_negative_ints(contract.open_interest for contract in calls)
    put_oi = _sum_non_negative_ints(contract.open_interest for contract in puts)
    total_oi = call_oi + put_oi

    call_vol = _sum_non_negative_ints(contract.volume for contract in calls)
    put_vol = _sum_non_negative_ints(contract.volume for contract in puts)
    total_vol = call_vol + put_vol

    put_call_oi_ratio = put_oi / call_oi if call_oi > 0 else None
    put_call_volume_ratio = put_vol / call_vol if call_vol > 0 else None

    atm_iv = _compute_atm_iv(calls, puts, underlying_price)

    if total_oi == 0 and total_vol == 0 and atm_iv is None:
        return None

    days_to_expiration = (
        (expiration_date - reference_date).days
        if reference_date is not None
        else None
    )

    return OptionsExpirationSummary(
        expiration_date=expiration_date,
        days_to_expiration=days_to_expiration,
        atm_implied_volatility=atm_iv,
        put_call_oi_ratio=put_call_oi_ratio,
        put_call_volume_ratio=put_call_volume_ratio,
        call_open_interest=call_oi,
        put_open_interest=put_oi,
        total_open_interest=total_oi,
        call_volume=call_vol,
        put_volume=put_vol,
        total_volume=total_vol,
    )


def compute_options_sentiment(
    ticker: str,
    source_url: str,
    *,
    weekly: tuple[date, Sequence[OptionContract], Sequence[OptionContract]] | None = None,
    monthly_30d: tuple[date, Sequence[OptionContract], Sequence[OptionContract]] | None = None,
    underlying_price: float | None = None,
    as_of: datetime | None = None,
    reference_date: date | None = None,
) -> OptionsSentimentSummary | None:
    """Aggregate weekly and ~30-day near-month option chains into one summary."""
    normalized_ticker = ticker.strip().upper()
    if not normalized_ticker:
        raise ValueError("ticker must be a non-empty string")

    clean_price = underlying_price if _is_positive_finite(underlying_price) else None
    weekly_summary = (
        compute_options_expiration_summary(
            weekly[0],
            weekly[1],
            weekly[2],
            underlying_price=clean_price,
            reference_date=reference_date,
        )
        if weekly is not None
        else None
    )
    monthly_summary = (
        compute_options_expiration_summary(
            monthly_30d[0],
            monthly_30d[1],
            monthly_30d[2],
            underlying_price=clean_price,
            reference_date=reference_date,
        )
        if monthly_30d is not None
        else None
    )
    if weekly_summary is None and monthly_summary is None:
        return None

    return OptionsSentimentSummary(
        ticker=normalized_ticker,
        source_url=source_url,
        underlying_price=clean_price,
        as_of=as_of,
        weekly=weekly_summary,
        monthly_30d=monthly_summary,
    )


def _normalize_bars(bars: Sequence[OhlcvBar]) -> list[OhlcvBar]:
    """Sort bars ascending by trade_date and deduplicate identical dates."""
    by_date: dict[date, OhlcvBar] = {}
    for bar in bars:
        by_date[bar.trade_date] = bar
    return [by_date[trade_date] for trade_date in sorted(by_date)]


def _compute_52w_range(
    close_bars: Sequence[OhlcvBar],
    latest_date: date,
    latest_close: float,
) -> tuple[float | None, float | None, float | None]:
    cutoff = latest_date - timedelta(days=_DAYS_52W)
    window_bars = [bar for bar in close_bars if bar.trade_date >= cutoff]
    if not window_bars:
        return None, None, None

    highs = [
        bar.high if _is_positive_finite(bar.high) else bar.close
        for bar in window_bars
    ]
    lows = [
        bar.low if _is_positive_finite(bar.low) else bar.close
        for bar in window_bars
    ]
    valid_highs = [value for value in highs if value is not None]
    valid_lows = [value for value in lows if value is not None]
    if not valid_highs or not valid_lows:
        return None, None, None

    high_52w = max(valid_highs)
    low_52w = min(valid_lows)
    if len(window_bars) < 2 or high_52w <= low_52w:
        return high_52w, low_52w, None

    position = (latest_close - low_52w) / (high_52w - low_52w)
    return high_52w, low_52w, max(0.0, min(1.0, position))


def _compute_window_return_and_drawdown(
    close_bars: Sequence[OhlcvBar],
    latest_date: date,
    window_days: int,
) -> tuple[float | None, float | None]:
    if len(close_bars) < 2:
        return None, None

    cutoff = latest_date - timedelta(days=window_days)
    tolerance_days = min(5, max(1, window_days // 10))

    anchor_index: int | None = None
    for index, bar in enumerate(close_bars):
        if bar.trade_date <= cutoff:
            anchor_index = index
        else:
            break

    if anchor_index is None:
        earliest_date = close_bars[0].trade_date
        if earliest_date <= cutoff + timedelta(days=tolerance_days):
            anchor_index = 0
        else:
            return None, None

    window_bars = close_bars[anchor_index:]
    if len(window_bars) < 2:
        return None, None

    start_close = window_bars[0].close
    end_close = window_bars[-1].close
    if start_close is None or end_close is None or start_close <= 0:
        return None, None

    cumulative_return = (end_close - start_close) / start_close
    max_drawdown = _compute_max_drawdown(
        [bar.close for bar in window_bars if bar.close is not None]
    )
    return cumulative_return, max_drawdown


def _compute_max_drawdown(closes: Sequence[float]) -> float | None:
    if len(closes) < 2:
        return None
    running_peak = closes[0]
    worst_drawdown = 0.0
    for close in closes[1:]:
        if close > running_peak:
            running_peak = close
        elif running_peak > 0:
            drawdown = (close - running_peak) / running_peak
            if drawdown < worst_drawdown:
                worst_drawdown = drawdown
    return worst_drawdown


def _compute_volume_metrics(
    ordered_bars: Sequence[OhlcvBar],
) -> tuple[float | None, float | None, float | None, float | None, float | None]:
    valid_volumes = [
        bar.volume
        for bar in ordered_bars
        if bar.volume is not None and bar.volume >= 0
    ]
    avg_10d = mean(valid_volumes[-10:]) if len(valid_volumes) >= 10 else None
    avg_20d = mean(valid_volumes[-20:]) if len(valid_volumes) >= 20 else None
    avg_60d = mean(valid_volumes[-60:]) if len(valid_volumes) >= 60 else None

    latest_volume = (
        ordered_bars[-1].volume
        if ordered_bars
        and ordered_bars[-1].volume is not None
        and ordered_bars[-1].volume >= 0
        else None
    )
    latest_to_20d = (
        latest_volume / avg_20d
        if latest_volume is not None and avg_20d is not None and avg_20d > 0
        else None
    )
    ratio_20_60 = (
        avg_20d / avg_60d
        if avg_20d is not None and avg_60d is not None and avg_60d > 0
        else None
    )
    return avg_10d, avg_20d, avg_60d, latest_to_20d, ratio_20_60


def _compute_annualized_volatility(
    close_bars: Sequence[OhlcvBar],
    *,
    window: int,
) -> float | None:
    if len(close_bars) < window + 1:
        return None
    recent_bars = close_bars[-(window + 1) :]
    log_returns: list[float] = []
    for previous, current in zip(recent_bars, recent_bars[1:], strict=False):
        if previous.close is None or current.close is None:
            return None
        if previous.close <= 0 or current.close <= 0:
            return None
        log_returns.append(math.log(current.close / previous.close))
    if len(log_returns) < 2:
        return None
    return stdev(log_returns) * math.sqrt(_TRADING_DAYS_PER_YEAR)


def _compute_atm_iv(
    calls: Sequence[OptionContract],
    puts: Sequence[OptionContract],
    underlying_price: float | None,
) -> float | None:
    if not _is_positive_finite(underlying_price):
        return None
    assert underlying_price is not None

    side_ivs: list[float] = []
    for side in (calls, puts):
        candidates = [
            contract
            for contract in side
            if _is_positive_finite(contract.strike)
            and _is_valid_iv(contract.implied_volatility)
        ]
        if not candidates:
            continue
        nearest = min(
            candidates,
            key=lambda contract: (abs(contract.strike - underlying_price), contract.strike),
        )
        assert nearest.implied_volatility is not None
        side_ivs.append(nearest.implied_volatility)

    if not side_ivs:
        return None
    return mean(side_ivs)


def _parse_expiration_date(raw: str | date) -> date | None:
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return None
        try:
            return date.fromisoformat(stripped)
        except ValueError:
            return None
    return None


def _sum_non_negative_ints(values: object) -> int:
    total = 0
    for value in values:  # type: ignore[attr-defined]
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            total += value
    return total


def _is_positive_finite(value: float | None) -> bool:
    return (
        value is not None
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


def _is_valid_iv(value: float | None) -> bool:
    return (
        value is not None
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= _MIN_VALID_IV
    )
