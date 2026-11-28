from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True, slots=True)
class MarketQuoteSnapshot:
    """Standardized market quote snapshot for one security."""

    # 规范化为大写的股票代码
    ticker: str
    # 行情来源页面 URL
    source_url: str
    # 最新或最新收盘股价；缺失或非正值时为 None
    price: float | None = None
    # 总市值；缺失或非正值时为 None
    market_cap: float | None = None
    # 交易币种（如 USD）；来源未提供时为 None
    currency: str | None = None
    # 带明确时区的行情时间点；来源未提供时为 None
    as_of: datetime | None = None
    # 交易所代码或名称
    exchange: str | None = None
    # 常规交易时段成交量
    regular_market_volume: int | None = None
    # 52 周最高价
    fifty_two_week_high: float | None = None
    # 52 周最低价
    fifty_two_week_low: float | None = None
    # Beta 系数
    beta: float | None = None
    # Yahoo 参考滚动市盈率（TTM）
    trailing_pe: float | None = None
    # Yahoo 参考前瞻市盈率（Forward）
    forward_pe: float | None = None
    # Yahoo 参考市净率
    price_to_book: float | None = None
    # Yahoo 参考企业价值倍数（EV/EBITDA）
    enterprise_to_ebitda: float | None = None


@dataclass(frozen=True, slots=True)
class PeerValuation:
    """Comparable valuation metrics for one peer security."""

    # 规范化为大写的同行股票代码
    ticker: str
    # 行情来源页面 URL
    source_url: str
    # 公司简称或名称
    company_name: str | None = None
    # 交易币种（如 USD）
    currency: str | None = None
    # 总市值
    market_cap: float | None = None
    # Yahoo 参考滚动市盈率（TTM）
    trailing_pe: float | None = None
    # Yahoo 参考前瞻市盈率（Forward）
    forward_pe: float | None = None
    # Yahoo 参考市净率（P/B）
    price_to_book: float | None = None
    # Yahoo 参考市销率（P/S，TTM）
    price_to_sales: float | None = None
    # Yahoo 参考企业价值倍数（EV/EBITDA）
    enterprise_to_ebitda: float | None = None
    # 带明确时区的行情时间点
    as_of: datetime | None = None
    # 单只同行拉取失败时的降级原因；正常获取时为 None
    error: str | None = None

    @property
    def is_available(self) -> bool:
        """Return True when this peer snapshot loaded without a fetch error."""
        return self.error is None


@dataclass(frozen=True, slots=True)
class OhlcvBar:
    """One standardized daily OHLCV bar."""

    # 交易日
    trade_date: date
    # 开盘价
    open: float | None = None
    # 最高价
    high: float | None = None
    # 最低价
    low: float | None = None
    # 收盘价
    close: float | None = None
    # 成交量
    volume: int | None = None


@dataclass(frozen=True, slots=True)
class PriceVolumeSummary:
    """Pure-Python aggregated price, drawdown, volume, and volatility metrics."""

    # 规范化为大写的股票代码
    ticker: str
    # 最新有效交易日
    as_of_date: date | None = None
    # 最新有效收盘价
    latest_close: float | None = None
    # 参与统计的有效日线样本数
    observation_count: int = 0
    # 近 52 周最高价（基于日线）
    fifty_two_week_high: float | None = None
    # 近 52 周最低价（基于日线）
    fifty_two_week_low: float | None = None
    # 最新收盘价在 52 周区间所处分位（0.0 = 52 周低点，1.0 = 52 周高点）
    fifty_two_week_position: float | None = None
    # 近 1M / 3M / 6M / 1Y 累计涨跌幅（如 0.15 表示 +15%）
    return_1m: float | None = None
    return_3m: float | None = None
    return_6m: float | None = None
    return_1y: float | None = None
    # 近 1M / 3M / 6M / 1Y 期间最大回撤（非正值，如 -0.15 表示最大回撤 15%）
    max_drawdown_1m: float | None = None
    max_drawdown_3m: float | None = None
    max_drawdown_6m: float | None = None
    max_drawdown_1y: float | None = None
    # 近 10 日 / 20 日 / 60 日平均成交量
    avg_volume_10d: float | None = None
    avg_volume_20d: float | None = None
    avg_volume_60d: float | None = None
    # 最新成交量相对 20 日均量倍数
    latest_volume_to_20d_avg: float | None = None
    # 20 日均量相对 60 日均量倍数
    volume_ratio_20d_to_60d: float | None = None
    # 60 日 / 252 日历史年化波动率（基于日对数收益率样本标准差 * sqrt(252)）
    volatility_60d: float | None = None
    volatility_252d: float | None = None


@dataclass(frozen=True, slots=True)
class AnalystRatingDistribution:
    """Analyst recommendation count breakdown for the latest summary period."""

    strong_buy: int = 0
    buy: int = 0
    hold: int = 0
    sell: int = 0
    strong_sell: int = 0

    @property
    def total(self) -> int:
        """Total number of analyst ratings in this distribution."""
        return (
            self.strong_buy
            + self.buy
            + self.hold
            + self.sell
            + self.strong_sell
        )


@dataclass(frozen=True, slots=True)
class ConsensusEstimate:
    """Wall Street consensus reference metrics (separate from local FY valuation)."""

    # 规范化为大写的股票代码
    ticker: str
    # 来源页面 URL
    source_url: str
    # 币种（与目标价一致）
    currency: str | None = None
    # 带明确时区的快照时间点
    as_of: datetime | None = None
    # 市场一致预期前瞻市盈率（Forward PE）
    forward_pe: float | None = None
    # 分析师目标价均值
    target_mean_price: float | None = None
    # 分析师目标价中位数
    target_median_price: float | None = None
    # 分析师目标价上限
    target_high_price: float | None = None
    # 分析师目标价下限
    target_low_price: float | None = None
    # 覆盖分析师数量
    analyst_count: int | None = None
    # 综合评级均分（通常 1.0 = Strong Buy ~ 5.0 = Strong Sell）
    recommendation_mean: float | None = None
    # 综合评级标签（如 buy / hold / sell）
    recommendation_key: str | None = None
    # 评级分布计数
    rating_distribution: AnalystRatingDistribution | None = None


@dataclass(frozen=True, slots=True)
class OptionContract:
    """One normalized option contract row used for pure-Python aggregation."""

    # 行权价
    strike: float
    # 隐含波动率（年化小数，如 0.35 表示 35%）
    implied_volatility: float | None = None
    # 未平仓合约数
    open_interest: int | None = None
    # 当日成交量
    volume: int | None = None


@dataclass(frozen=True, slots=True)
class SelectedOptionExpirations:
    """Selected non-0DTE weekly and ~30-day near-month option expiration dates."""

    # 当周（或周末/周五后的下一交易周）有效到期日；无当周合约时为 None
    weekly: date | None = None
    # 近月（约 30 天）有效到期日；无近月合约时为 None
    monthly_30d: date | None = None


@dataclass(frozen=True, slots=True)
class OptionsExpirationSummary:
    """Aggregated US options implied volatility and positioning for one expiration."""

    # 选中的有效到期日（已剔除当日及已过期合约）
    expiration_date: date
    # 距离参考日的剩余自然天数（DTE）
    days_to_expiration: int | None = None
    # 平值附近隐含波动率（ATM IV，年化小数）
    atm_implied_volatility: float | None = None
    # Put / Call 未平仓合约比
    put_call_oi_ratio: float | None = None
    # Put / Call 成交量比
    put_call_volume_ratio: float | None = None
    # Call 未平仓合约总数
    call_open_interest: int = 0
    # Put 未平仓合约总数
    put_open_interest: int = 0
    # 总未平仓合约规模
    total_open_interest: int = 0
    # Call 成交量总数
    call_volume: int = 0
    # Put 成交量总数
    put_volume: int = 0
    # 总成交量
    total_volume: int = 0


@dataclass(frozen=True, slots=True)
class OptionsSentimentSummary:
    """Weekly and ~30-day near-month US options sentiment summary (excluding 0DTE)."""

    # 规范化为大写的股票代码
    ticker: str
    # 来源页面 URL
    source_url: str
    # 标的参考股价
    underlying_price: float | None = None
    # 快照时间点
    as_of: datetime | None = None
    # 当周期权情绪摘要（已剔除当日 0DTE 合约；无当周合约时为 None）
    weekly: OptionsExpirationSummary | None = None
    # 近月（约 30 天）期权情绪摘要（无近月合约时为 None）
    monthly_30d: OptionsExpirationSummary | None = None
