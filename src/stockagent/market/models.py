from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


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
