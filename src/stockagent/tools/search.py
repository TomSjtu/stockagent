from __future__ import annotations

import json
import os
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any, Literal

from stockagent.errors import ConfigurationError
from stockagent.observability import get_logger


def web_search(
    query: str,
    max_results: int = 10,
    topic: Literal["general", "news", "finance"] = "finance",
    time_range: Literal["day", "week", "month", "year"] | None = None,
) -> str:
    """Search the web and return the compact JSON shape exposed to agents.

    Raises ConfigurationError when the Tavily credential is unavailable.
    """
    tavily_api_key = os.getenv("TAVILY_API_KEY")
    if not tavily_api_key:
        raise ConfigurationError("TAVILY_API_KEY is required for web_search.")

    from tavily import TavilyClient

    client = TavilyClient(api_key=tavily_api_key)
    search_kwargs: dict[str, Any] = {
        "query": query,
        "max_results": max_results,
        "topic": topic,
        "search_depth": "basic",
        "include_raw_content": False,
        "timeout": 30,
    }
    if time_range:
        search_kwargs["time_range"] = time_range

    result = client.search(**search_kwargs)
    return json.dumps(_compact_search_result(result), ensure_ascii=False, indent=2)


def _compact_search_result(result: dict[str, Any]) -> dict[str, Any]:
    # 将 Tavily 完整响应裁剪为 query、answer 和 results
    # 每条 result 只保留标题、URL、摘要、评分和发布日期，供 Agent 选择证据
    items: list[dict[str, Any]] = []
    for item in result.get("results", []):
        items.append(
            {
                "title": item.get("title"),
                "url": item.get("url"),
                "content": item.get("content"),
                "score": item.get("score"),
                "published_date": _normalize_published_date(item.get("published_date")),
            }
        )

    return {
        "query": result.get("query"),
        "answer": result.get("answer"),
        "results": items,
    }


def _normalize_published_date(value: object) -> str | None:
    """Keep the source's calendar date for ISO 8601 and RFC 2822 timestamps."""
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
        for parse in (datetime.fromisoformat, parsedate_to_datetime):
            try:
                return parse(value).date().isoformat()
            except (ValueError, OverflowError):
                continue

    get_logger(__name__).warning("无法解析 Tavily 搜索结果的发布日期，已将日期置空")
    return None
