from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date

from stockagent.agents.state import (
    InvestmentConclusion,
    MarketInputs,
    MarketValuationSummary,
)
from stockagent.financials import (
    AnnualFinancialSnapshot as _AnnualFinancialSnapshot,
)
from stockagent.financials import (
    SecFilingReference,
)


@dataclass(frozen=True, slots=True)
class ReportContent:
    """The complete, validated input required to compose one research report."""

    # 报告覆盖的股票代码，输出标题时统一转换为大写
    ticker: str
    # 报告的生成日期
    report_date: date
    # 汇总模型生成的摘要 Markdown 正文
    summary: str
    # 行业分析 Agent 生成的 Markdown 正文
    industry_analysis: str
    # 基本面分析 Agent 生成的 Markdown 正文
    fundamentals_analysis: str
    # 估值分析 Agent 生成的 Markdown 正文
    valuation_analysis: str
    # 风险分析 Agent 生成的 Markdown 正文
    risk_assessment: str
    # 汇总模型生成、由报告编排器统一排版的投资结论
    investment_conclusion: InvestmentConclusion
    # 请求范围内按财年提供的确定性财务事实
    annual_financials: Sequence[_AnnualFinancialSnapshot]
    # 用于生成年度 SEC 证据标记的 filing 元数据
    financial_filings: Sequence[SecFilingReference]
    # 用于数据口径章节披露的确定性行情与市值元数据
    market_inputs: MarketInputs | None = None
    # 可选的市场行情与估值摘要，用于在估值分析前渲染确定性简表
    market_valuation_summary: MarketValuationSummary | None = None


class ReportComposer:
    """Compose the fixed Markdown structure for a research report."""

    def compose(self, content: ReportContent) -> str:
        """Render report content while preserving internal evidence markers."""
        financial_snapshot = self._render_financial_snapshot(
            content.annual_financials,
            content.financial_filings,
        )
        investment_advice = self._render_investment_conclusion(
            content.investment_conclusion
        )
        # 固定报告章节
        sections = [
            f"# {content.ticker.upper()} 研究报告\n\n报告日期：{content.report_date.isoformat()}",
            self._section("摘要", content.summary),
            self._section("行业分析", content.industry_analysis),
            self._section("财务数据快照", financial_snapshot),
            self._section("基本面分析", content.fundamentals_analysis),
        ]
        if content.market_valuation_summary is not None:
            sections.append(
                self._section(
                    "市场行情与估值快照",
                    self._render_market_valuation_summary(
                        content.market_valuation_summary
                    ),
                )
            )
        sections.extend(
            [
                self._section("估值分析", content.valuation_analysis),
                self._section("风险评估", content.risk_assessment),
                self._section("投资建议", investment_advice),
                self._section(
                    "数据口径",
                    self._render_data_methodology(content.market_inputs),
                ),
                self._section(
                    "免责声明",
                    "本报告仅用于研究和学习，不构成投资建议。",
                ),
            ]
        )
        return "\n\n".join(sections) + "\n"

    @staticmethod
    def _render_investment_conclusion(
        conclusion: InvestmentConclusion,
    ) -> str:
        lines = [f"**投资评级**：{conclusion.rating}", ""]
        for index, thesis in enumerate(conclusion.theses, start=1):
            lines.extend(
                [
                    f"{index}. **假设**：{thesis.assumption}",
                    f"   **证伪**：{thesis.falsifier}",
                ]
            )
        lines.extend(["", conclusion.commentary])
        return "\n".join(lines)

    def _render_financial_snapshot(
        self,
        annual_financials: Sequence[_AnnualFinancialSnapshot],
        financial_filings: Sequence[SecFilingReference],
    ) -> str:
        # 输入顺序不构成交付契约，始终按财年升序展示
        snapshots = sorted(annual_financials, key=lambda snapshot: snapshot.fiscal_year)
        # filing 仅用于生成 SEC 内部证据标记；实际脚注由后续引用渲染负责
        filings_by_year = {filing.fiscal_year: filing for filing in financial_filings}
        if not snapshots:
            return "暂无可用年度财务数据。"

        table = [
            self._table_row(
                [
                    "指标",
                    *[
                        self._column_header(snapshot, filings_by_year)
                        for snapshot in snapshots
                    ],
                ]
            ),
            self._table_row(["---", *["---" for _snapshot in snapshots]]),
        ]
        # 在一处声明指标名称、快照字段和单位格式，确保每列使用一致口径
        rows: tuple[tuple[str, str, Callable[[float | None], str]], ...] = (
            ("收入", "revenue", self._format_amount),
            ("净利润", "net_income", self._format_amount),
            ("经营现金流", "operating_cash_flow", self._format_amount),
            ("资本开支（支出）", "capex", self._format_amount),
            ("自由现金流", "free_cash_flow", self._format_amount),
            ("毛利率", "gross_margin", self._format_percent),
            ("净利率", "net_margin", self._format_percent),
            ("收入同比增速", "revenue_growth", self._format_percent),
        )
        for label, attribute, formatter in rows:
            table.append(
                self._table_row(
                    [
                        label,
                        *[
                            formatter(getattr(snapshot, attribute))
                            for snapshot in snapshots
                        ],
                    ]
                )
            )

        # 缺少单年 filing 不应丢弃可用财务数据，改为显式暴露数据质量问题
        unavailable_years = [
            snapshot.fiscal_year
            for snapshot in snapshots
            if snapshot.fiscal_year not in filings_by_year
        ]
        if unavailable_years:
            years = "、".join(str(year) for year in unavailable_years)
            table.append(f"> 数据质量提示：{years} 财年的 10-K 链接暂不可用。")
        return "\n".join(table)

    def _render_market_valuation_summary(
        self,
        summary: MarketValuationSummary,
    ) -> str:
        marker = f" [{summary.evidence_id}]" if summary.evidence_id else ""
        rows = (
            (
                "当前股价",
                self._format_price(summary.price, summary.currency),
                f"Yahoo Finance 确定性行情{marker}",
            ),
            (
                "总市值",
                self._format_market_cap(summary.market_cap, summary.currency),
                f"Yahoo Finance 确定性行情{marker}",
            ),
            (
                "52 周价格区间",
                self._format_price_range(
                    summary.fifty_two_week_low,
                    summary.fifty_two_week_high,
                    summary.currency,
                ),
                f"Yahoo Finance 行情参考{marker}",
            ),
            (
                "市盈率（PE）",
                self._format_multiple(summary.pe_ratio),
                "本地最新完整财年复算",
            ),
            (
                "市净率（PB）",
                self._format_multiple(summary.pb_ratio),
                "本地最新完整财年复算",
            ),
            (
                "市销率（PS）",
                self._format_multiple(summary.ps_ratio),
                "本地最新完整财年复算",
            ),
            (
                "Forward PE",
                self._format_multiple(summary.forward_pe),
                f"华尔街一致预期参考（Yahoo Finance）{marker}",
            ),
            (
                "一致目标价",
                self._format_target_price(summary),
                f"华尔街一致预期参考（Yahoo Finance）{marker}",
            ),
        )
        table = [
            self._table_row(["指标", "数值", "口径说明"]),
            self._table_row(["---", "---", "---"]),
            *(self._table_row(row) for row in rows),
        ]
        return "\n".join(table)

    @staticmethod
    def _format_price(value: float | None, currency: str | None) -> str:
        if value is None:
            return "—"
        suffix = f" {currency}" if currency else ""
        return f"{value:,.2f}{suffix}"

    @staticmethod
    def _format_market_cap(value: float | None, currency: str | None) -> str:
        if value is None:
            return "—"
        suffix = f" {currency}" if currency else ""
        return f"{value / 1_000_000:,.1f} 百万{suffix}"

    @staticmethod
    def _format_price_range(
        low: float | None,
        high: float | None,
        currency: str | None,
    ) -> str:
        if low is None or high is None:
            return "—"
        suffix = f" {currency}" if currency else ""
        return f"{low:,.2f} ~ {high:,.2f}{suffix}"

    @staticmethod
    def _format_multiple(value: float | None) -> str:
        if value is None:
            return "—"
        return f"{value:,.2f}x"

    @staticmethod
    def _format_target_price(summary: MarketValuationSummary) -> str:
        suffix = f" {summary.currency}" if summary.currency else ""
        analyst_note = (
            f"（{summary.analyst_count} 位分析师）"
            if summary.analyst_count is not None
            else ""
        )
        has_range = (
            summary.target_low_price is not None
            and summary.target_high_price is not None
        )
        if summary.target_mean_price is not None and has_range:
            return (
                f"{summary.target_mean_price:,.2f}"
                f"（区间 {summary.target_low_price:,.2f} ~ {summary.target_high_price:,.2f}）"
                f"{suffix}{analyst_note}"
            )
        if summary.target_mean_price is not None:
            return f"{summary.target_mean_price:,.2f}{suffix}{analyst_note}"
        if has_range:
            return (
                f"{summary.target_low_price:,.2f} ~ {summary.target_high_price:,.2f}"
                f"{suffix}{analyst_note}"
            )
        return "—"

    @staticmethod
    def _render_data_methodology(market_inputs: MarketInputs | None) -> str:
        financials_note = (
            "财务数据覆盖请求的完整财年 10-K/10-K/A，未纳入最新 10-Q 与 TTM；"
            "金额单位为百万美元。"
        )
        details: list[str] = []
        if market_inputs is not None:
            if market_inputs.currency:
                details.append(f"币种：{market_inputs.currency}")
            if market_inputs.as_of is not None:
                details.append(f"行情时点：{market_inputs.as_of.isoformat()}")
        if details:
            market_note = (
                f"行情与市值数据来自 Yahoo Finance（{'，'.join(details)}）；"
                "本地确定性估值比率（PE/PB/PS）基于最新完整财年财务数据与该确定性行情输入复算。"
            )
        else:
            market_note = (
                "行情与市值数据来自 Yahoo Finance；"
                "本地确定性估值比率（PE/PB/PS）基于最新完整财年财务数据与确定性行情输入复算。"
            )
        return f"{financials_note}{market_note}"

    @staticmethod
    def _section(title: str, body: str) -> str:
        return f"## {title}\n\n{body.strip()}"

    @staticmethod
    def _column_header(
        snapshot: _AnnualFinancialSnapshot,
        filings_by_year: dict[int, SecFilingReference],
    ) -> str:
        if snapshot.fiscal_year in filings_by_year:
            # 此标记会在引用渲染阶段替换为对应 10-K 或 10-K/A 的脚注
            return f"{snapshot.fiscal_year} [sec-{snapshot.fiscal_year}]"
        return f"{snapshot.fiscal_year}（10-K 链接暂不可用）"

    @staticmethod
    def _table_row(cells: Sequence[str]) -> str:
        return f"| {' | '.join(cells)} |"

    @staticmethod
    def _format_amount(value: float | None) -> str:
        if value is None:
            return "—"
        return f"{value / 1_000_000:,.1f}"

    @staticmethod
    def _format_percent(value: float | None) -> str:
        if value is None:
            return "—"
        return f"{value * 100:,.1f}%"
