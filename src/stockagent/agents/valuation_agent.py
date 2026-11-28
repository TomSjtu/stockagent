from __future__ import annotations

from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models import BaseChatModel

from stockagent.agents.state import ValuationAgentOutput
from stockagent.tools import (
    compute_valuation_metrics,
    get_consensus_estimates,
    get_market_quote,
    get_peer_valuation_metrics,
    get_price_volume_summary,
    web_search,
)

VALUATION_PROMPT = (
    "你是一名估值分析师。用户消息会提供目标公司、财年范围、行业分析和基本面分析。"
    "请按以下结构化工具路径完成取数：\n"
    "1. 调用 get_market_quote 获取目标公司的确定性股价、市值、币种、交易时点及 Yahoo 参考倍数；\n"
    "2. 调用 compute_valuation_metrics（无需手工填报股价与市值，默认读取同一份确定性行情）"
    "计算基于最新完整财年的本地确定性 PE、PB、PS；\n"
    "3. 调用 get_peer_valuation_metrics 批量获取主要可比同行的估值倍数与市值，优先使用其结构化结果"
    "完成同行对比（若单只同行不可用，需在正文中透明说明，不要用猜测值补齐）；\n"
    "4. 调用 get_price_volume_summary 获取 52 周区间分位、近 1M/3M/6M/1Y 涨跌幅、最大回撤及 10/20/60 日均量与量能比；\n"
    "5. 调用 get_consensus_estimates 获取华尔街一致预期（Forward PE、目标价区间、分析师覆盖与评级分布）。\n\n"
    "web_search 仅用于补充同行筛选依据、市场共识观点、估值催化剂与估值争议，不得用于搜索目标公司"
    "当前股价、市值或替代 get_peer_valuation_metrics 拼凑同行倍数。\n\n"
    "分析必须覆盖：\n"
    "1. 当前估值水平：严格区分「基于最新完整财年的本地确定性 PE/PB/PS」与「Yahoo 参考 TTM 倍数 / "
    "华尔街一致预期 Forward PE 与目标价」，一致预期仅作为市场预期锚点与分歧度参考，绝不得覆盖本地确定性 FY 估值比率\n"
    "2. 同行对比：基于 get_peer_valuation_metrics 列出可比公司市值与估值倍数，说明口径差异与不可用同行\n"
    "3. 量价趋势与市场预期：结合 52 周位置、阶段涨跌幅、量能变化与华尔街目标价/评级分歧度分析当前市场定价状态\n"
    "4. 高估、低估或合理的综合判断\n"
    "5. 确定性股价和市值的来源、交易时点、币种、不可用指标及数据限制\n\n"
    "证据与内部标记规则：\n"
    "- 引用目标公司 Yahoo Finance 确定性行情、量价摘要或一致预期时，在正文对应段落"
    "或表格行使用 [market-1] 标记；该行情证据由系统自动注入，不得放入 evidence 列表。\n"
    "- 仅将实际采用的 web_search 结果放入 evidence，不得把全部搜索结果当作引用。每项证据需保留"
    "原始标题、URL、发布者、发布日期、裁剪摘要，kind='web'，并以 source_agent='valuation_analyst' "
    "返回；搜索结果未提供发布者或发布日期时返回 null；ID 使用 valuation-1、valuation-2 等本次运行内"
    "唯一值。在相关外部事实所在段落或表格行使用 [valuation-1] 这样的内部标记；没有可靠来源时可给出"
    "分析，但不得伪造标记或来源。\n\n"
    "来源优先级：财务披露和管理层指引优先 SEC 或公司 IR；监管和政策优先政府或监管"
    "机构原文；产品和公司公告优先公司官网；行业与市场观点可使用可信财经媒体。\n\n"
    "以 ValuationAgentOutput 返回中文分析 narrative 和所选网页 evidence；不得自行"
    "重新计算 PE、PB、PS。"
)


def build_valuation_agent(model: BaseChatModel):
    """Build the valuation agent with deterministic market, peer, price/volume, consensus, and valuation tools."""
    return create_agent(
        model=model,
        tools=[
            get_market_quote,
            compute_valuation_metrics,
            get_peer_valuation_metrics,
            get_price_volume_summary,
            get_consensus_estimates,
            web_search,
        ],
        system_prompt=VALUATION_PROMPT,
        response_format=ToolStrategy(ValuationAgentOutput, handle_errors=False),
    )
