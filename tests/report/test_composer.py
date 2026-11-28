from __future__ import annotations

import unittest
from datetime import date, datetime, timezone

from stockagent.agents.state import (
    InvestmentConclusion,
    InvestmentThesis,
    MarketInputs,
    MarketValuationSummary,
)
from stockagent.financials import AnnualFinancialSnapshot, SecFilingReference
from stockagent.report.composer import (
    ReportComposer,
    ReportContent,
)


class ReportComposerTest(unittest.TestCase):
    def test_compose_renders_fixed_sections_and_sorted_financial_snapshot(self) -> None:
        markdown = ReportComposer().compose(
            ReportContent(
                ticker="aapl",
                report_date=date(2026, 7, 22),
                summary="摘要正文 [summary-1]",
                industry_analysis="行业正文 [industry-1]",
                fundamentals_analysis="基本面正文 [sec-2022]",
                valuation_analysis="估值正文 [valuation-1]",
                risk_assessment="风险正文 [risk-1]",
                investment_conclusion=InvestmentConclusion(
                    rating="买入",
                    theses=[
                        InvestmentThesis(
                            assumption="需求保持增长 [industry-1]",
                            falsifier="季度收入连续下滑 [risk-1]",
                        ),
                        InvestmentThesis(
                            assumption="估值会随盈利增长逐步消化",
                            falsifier="估值扩张且盈利预期持续下降",
                        ),
                    ],
                    commentary="解释正文即使与评级冲突也保留 [recommendation-1]",
                ),
                annual_financials=[
                    AnnualFinancialSnapshot(
                        fiscal_year=2024,
                        revenue=2_000_000_000,
                        net_income=180_000_000,
                        operating_cash_flow=400_000_000,
                        capex=80_000_000,
                        free_cash_flow=320_000_000,
                        gross_margin=0.45,
                        net_margin=0.09,
                        revenue_growth=0.2,
                    ),
                    AnnualFinancialSnapshot(
                        fiscal_year=2022,
                        revenue=1_250_000_000,
                        net_income=100_000_000,
                        operating_cash_flow=250_000_000,
                        capex=50_000_000,
                        free_cash_flow=200_000_000,
                        gross_margin=0.4,
                        net_margin=0.08,
                        revenue_growth=None,
                    ),
                ],
                financial_filings=[
                    self._filing(2024),
                    self._filing(2022),
                ],
                market_inputs=MarketInputs(
                    price=210.5,
                    market_cap=3_200_000_000_000.0,
                    currency="USD",
                    as_of=datetime(2026, 7, 22, 20, 0, tzinfo=timezone.utc),
                    evidence_id="market-1",
                ),
            )
        )

        self.assertTrue(markdown.startswith("# AAPL 研究报告\n\n报告日期：2026-07-22"))
        self._assert_section_order(
            markdown,
            [
                "## 摘要",
                "## 行业分析",
                "## 财务数据快照",
                "## 基本面分析",
                "## 估值分析",
                "## 风险评估",
                "## 投资建议",
                "## 数据口径",
                "## 免责声明",
            ],
        )
        self.assertEqual(markdown.count("## 财务数据快照"), 1)
        self.assertIn("| 指标 | 2022 [sec-2022] | 2024 [sec-2024] |", markdown)
        self.assertIn("| 收入 | 1,250.0 | 2,000.0 |", markdown)
        self.assertIn("| 资本开支（支出） | 50.0 | 80.0 |", markdown)
        self.assertIn("| 毛利率 | 40.0% | 45.0% |", markdown)
        self.assertIn("| 收入同比增速 | — | 20.0% |", markdown)
        self.assertIn(
            "财务数据覆盖请求的完整财年 10-K/10-K/A，未纳入最新 10-Q 与 TTM；金额单位为百万美元。"
            "行情与市值数据来自 Yahoo Finance（币种：USD，行情时点：2026-07-22T20:00:00+00:00）；"
            "本地确定性估值比率（PE/PB/PS）基于最新完整财年财务数据与该确定性行情输入复算。",
            markdown,
        )
        self.assertIn("本报告仅用于研究和学习，不构成投资建议。", markdown)
        self.assertIn("摘要正文 [summary-1]", markdown)
        self.assertIn("行业正文 [industry-1]", markdown)
        self.assertIn("基本面正文 [sec-2022]", markdown)
        self.assertIn("估值正文 [valuation-1]", markdown)
        self.assertIn("风险正文 [risk-1]", markdown)
        self.assertIn(
            "## 投资建议\n\n"
            "**投资评级**：买入\n\n"
            "1. **假设**：需求保持增长 [industry-1]\n"
            "   **证伪**：季度收入连续下滑 [risk-1]\n"
            "2. **假设**：估值会随盈利增长逐步消化\n"
            "   **证伪**：估值扩张且盈利预期持续下降\n\n"
            "解释正文即使与评级冲突也保留 [recommendation-1]",
            markdown,
        )

    def test_compose_keeps_report_available_when_values_or_filing_are_missing(
        self,
    ) -> None:
        markdown = ReportComposer().compose(
            ReportContent(
                ticker="msft",
                report_date=date(2026, 7, 22),
                summary="摘要",
                industry_analysis="行业",
                fundamentals_analysis="基本面",
                valuation_analysis="估值",
                risk_assessment="风险",
                investment_conclusion=InvestmentConclusion(
                    rating="持有",
                    theses=[
                        InvestmentThesis(
                            assumption="经营保持稳定",
                            falsifier="经营显著恶化",
                        )
                    ],
                    commentary="建议",
                ),
                annual_financials=[AnnualFinancialSnapshot(fiscal_year=2024)],
                financial_filings=[],
            )
        )

        self.assertIn("| 指标 | 2024（10-K 链接暂不可用） |", markdown)
        self.assertEqual(markdown.count("| — |"), 8)
        self.assertIn(
            "> 数据质量提示：2024 财年的 10-K 链接暂不可用。",
            markdown,
        )
        self.assertIn(
            "行情与市值数据来自 Yahoo Finance；"
            "本地确定性估值比率（PE/PB/PS）基于最新完整财年财务数据与确定性行情输入复算。",
            markdown,
        )
        self.assertNotIn("## 市场行情与估值快照", markdown)
        self.assertIn("## 免责声明", markdown)

    def test_compose_renders_optional_market_valuation_snapshot_table(self) -> None:
        markdown = ReportComposer().compose(
            ReportContent(
                ticker="aapl",
                report_date=date(2026, 11, 28),
                summary="摘要",
                industry_analysis="行业",
                fundamentals_analysis="基本面",
                valuation_analysis="估值",
                risk_assessment="风险",
                investment_conclusion=InvestmentConclusion(
                    rating="持有",
                    theses=[
                        InvestmentThesis(
                            assumption="盈利稳定",
                            falsifier="利润下滑",
                        )
                    ],
                    commentary="建议",
                ),
                annual_financials=[AnnualFinancialSnapshot(fiscal_year=2024)],
                financial_filings=[],
                market_valuation_summary=MarketValuationSummary(
                    price=235.5,
                    market_cap=3_550_000_000_000.0,
                    currency="USD",
                    fifty_two_week_low=164.08,
                    fifty_two_week_high=250.0,
                    pe_ratio=33.25,
                    pb_ratio=None,
                    ps_ratio=9.1,
                    forward_pe=28.4,
                    target_mean_price=255.0,
                    target_low_price=210.0,
                    target_high_price=290.0,
                    analyst_count=38,
                    evidence_id="market-1",
                ),
            )
        )

        self._assert_section_order(
            markdown,
            [
                "## 基本面分析",
                "## 市场行情与估值快照",
                "## 估值分析",
            ],
        )
        self.assertIn("| 当前股价 | 235.50 USD | Yahoo Finance 确定性行情 [market-1] |", markdown)
        self.assertIn("| 总市值 | 3,550,000.0 百万 USD | Yahoo Finance 确定性行情 [market-1] |", markdown)
        self.assertIn("| 52 周价格区间 | 164.08 ~ 250.00 USD | Yahoo Finance 行情参考 [market-1] |", markdown)
        self.assertIn("| 市盈率（PE） | 33.25x | 本地最新完整财年复算 |", markdown)
        self.assertIn("| 市净率（PB） | — | 本地最新完整财年复算 |", markdown)
        self.assertIn("| Forward PE | 28.40x | 华尔街一致预期参考（Yahoo Finance） [market-1] |", markdown)
        self.assertIn(
            "| 一致目标价 | 255.00（区间 210.00 ~ 290.00） USD（38 位分析师） | 华尔街一致预期参考（Yahoo Finance） [market-1] |",
            markdown,
        )

    def _assert_section_order(self, markdown: str, sections: list[str]) -> None:
        positions = [markdown.index(section) for section in sections]
        self.assertEqual(positions, sorted(positions))

    def _filing(self, fiscal_year: int) -> SecFilingReference:
        return SecFilingReference(
            form="10-K",
            fiscal_year=fiscal_year,
            period_end=date(fiscal_year, 12, 31),
            filed_at=date(fiscal_year + 1, 2, 20),
            cik="320193",
            accession_number=f"0000320193-{fiscal_year + 1}-000001",
            primary_document="annual-report.htm",
            url="https://www.sec.gov/Archives/edgar/data/320193/annual-report.htm",
        )


if __name__ == "__main__":
    unittest.main()
