from __future__ import annotations

import unittest

from pydantic import ValidationError

from stockagent.agents.state import (
    AnalysisState,
    Evidence,
    FundamentalsAgentOutput,
    FundamentalsOutput,
    IndustryOutput,
    InvestmentConclusion,
    InvestmentThesis,
    MarketInputs,
    MarketValuationSummary,
    RiskOutput,
    SynthesisOutput,
    ValuationAgentOutput,
    ValuationOutput,
)
from stockagent.financials import SecFilingReference


class AgentStateTest(unittest.TestCase):
    def test_agent_and_state_models_own_distinct_fields(self) -> None:
        fundamentals_agent = FundamentalsAgentOutput(
            narrative="基本面分析",
            concerns=[],
        )
        fundamentals = FundamentalsOutput(narrative="基本面分析", concerns=[])
        valuation_agent = ValuationAgentOutput(narrative="估值分析")
        valuation = ValuationOutput(narrative="估值分析")
        synthesis = SynthesisOutput(
            summary="摘要",
            investment_conclusion=InvestmentConclusion(
                rating="持有",
                theses=[
                    InvestmentThesis(
                        assumption="需求保持稳定",
                        falsifier="需求持续萎缩",
                    )
                ],
                commentary="投资建议",
            ),
        )

        self.assertEqual(
            set(type(fundamentals_agent).model_fields),
            {"narrative", "concerns"},
        )
        self.assertEqual(
            set(type(valuation_agent).model_fields),
            {"narrative", "evidence"},
        )
        self.assertEqual(fundamentals.annual_financials, [])
        self.assertEqual(fundamentals.financial_filings, [])
        self.assertEqual(valuation.market_inputs, MarketInputs())
        self.assertIsNone(valuation.market_evidence)
        self.assertIsNone(valuation.market_summary)
        self.assertIsNone(valuation.pe_ratio)
        self.assertIsNone(valuation.pb_ratio)
        self.assertIsNone(valuation.ps_ratio)
        self.assertEqual(
            MarketValuationSummary(price=100.0, forward_pe=20.0).forward_pe,
            20.0,
        )
        self.assertEqual(
            set(type(synthesis).model_fields),
            {"summary", "investment_conclusion"},
        )

    def test_synthesis_output_accepts_each_investment_rating_with_one_thesis(
        self,
    ) -> None:
        for rating in ["强力卖出", "卖出", "持有", "买入", "强力买入"]:
            with self.subTest(rating=rating):
                output = SynthesisOutput.model_validate(
                    {
                        "summary": "摘要",
                        "investment_conclusion": {
                            "rating": rating,
                            "theses": [
                                {
                                    "assumption": "盈利能力保持稳定",
                                    "falsifier": "毛利率持续显著下降",
                                }
                            ],
                            "commentary": "解释正文",
                        },
                    }
                )

                self.assertEqual(output.investment_conclusion.rating, rating)
                self.assertEqual(len(output.investment_conclusion.theses), 1)

    def test_synthesis_output_rejects_an_unknown_investment_rating(self) -> None:
        with self.assertRaises(ValidationError):
            SynthesisOutput.model_validate(
                {
                    "summary": "摘要",
                    "investment_conclusion": {
                        "rating": "增持",
                        "theses": [
                            {
                                "assumption": "盈利能力保持稳定",
                                "falsifier": "毛利率持续显著下降",
                            }
                        ],
                        "commentary": "解释正文",
                    },
                }
            )

    def test_synthesis_output_requires_an_investment_conclusion(self) -> None:
        with self.assertRaises(ValidationError):
            SynthesisOutput.model_validate({"summary": "摘要"})

    def test_synthesis_output_requires_a_rating_and_paired_thesis_fields(
        self,
    ) -> None:
        invalid_conclusions = [
            {
                "theses": [
                    {
                        "assumption": "盈利能力保持稳定",
                        "falsifier": "毛利率持续显著下降",
                    }
                ],
                "commentary": "解释正文",
            },
            {
                "rating": "持有",
                "theses": [{"assumption": "盈利能力保持稳定"}],
                "commentary": "解释正文",
            },
        ]

        for investment_conclusion in invalid_conclusions:
            with self.subTest(investment_conclusion=investment_conclusion):
                with self.assertRaises(ValidationError):
                    SynthesisOutput.model_validate(
                        {
                            "summary": "摘要",
                            "investment_conclusion": investment_conclusion,
                        }
                    )

    def test_synthesis_output_requires_at_least_one_thesis(self) -> None:
        with self.assertRaises(ValidationError):
            SynthesisOutput.model_validate(
                {
                    "summary": "摘要",
                    "investment_conclusion": {
                        "rating": "持有",
                        "theses": [],
                        "commentary": "解释正文",
                    },
                }
            )

    def test_evidence_accepts_market_data_kind(self) -> None:
        evidence = Evidence(
            id="market-1",
            kind="market_data",
            title="AAPL 行情快照",
            url="https://finance.yahoo.com/quote/AAPL",
            publisher="Yahoo Finance",
            published_date="2026-11-28",
            source_agent="valuation_analyst",
        )

        self.assertEqual(evidence.kind, "market_data")
        self.assertEqual(evidence.id, "market-1")

    def test_outputs_accept_the_cross_agent_contract(self) -> None:
        industry = IndustryOutput(
            narrative="行业分析",
            evidence=[
                Evidence(
                    id="industry-1",
                    kind="web",
                    title="行业报告",
                    url="https://example.test/industry",
                    publisher="Example Research",
                    published_date="2026-07-01",
                    excerpt="行业需求增长。",
                    source_agent="industry_analyst",
                )
            ],
        )
        fundamentals = FundamentalsOutput(
            narrative="基本面分析",
            concerns=["收入增速放缓"],
            financial_filings=[
                SecFilingReference(
                    form="10-K",
                    fiscal_year=2025,
                    period_end="2026-01-25",
                    filed_at="2026-02-20",
                    cik="1045810",
                    accession_number="0001045810-26-000010",
                    primary_document="nvda-20260125.htm",
                    url="https://www.sec.gov/Archives/edgar/data/1045810/"
                    "000104581026000010/nvda-20260125.htm",
                )
            ],
        )
        valuation = ValuationOutput(
            narrative="估值分析",
            pe_ratio=30.0,
            pb_ratio=None,
            ps_ratio=8.0,
            evidence=[
                Evidence(
                    id="valuation-1",
                    kind="web",
                    title="Market data",
                    url="https://example.test/price",
                    publisher=None,
                    published_date=None,
                    excerpt=None,
                    source_agent="valuation_analyst",
                )
            ],
            market_inputs=MarketInputs(
                price=170.5,
                market_cap=4_000_000_000_000.0,
                currency="USD",
                as_of="2026-07-20",
                evidence_id="market-1",
            ),
            market_evidence=Evidence(
                id="market-1",
                kind="market_data",
                title="NVDA 行情快照",
                url="https://finance.yahoo.com/quote/NVDA",
                publisher="Yahoo Finance",
                published_date="2026-07-20",
                source_agent="valuation_analyst",
            ),
        )
        risk = RiskOutput(
            narrative="风险分析",
            overall_rating="中",
            key_risks=["需求波动"],
            evidence=[],
        )

        self.assertEqual(industry.evidence[0].id, "industry-1")
        self.assertEqual(fundamentals.financial_filings[0].fiscal_year, 2025)
        self.assertEqual(valuation.pe_ratio, 30.0)
        self.assertEqual(valuation.market_inputs.evidence_id, "market-1")
        self.assertIsNotNone(valuation.market_evidence)
        self.assertEqual(valuation.market_evidence.kind, "market_data")
        self.assertEqual(risk.overall_rating, "中")

    def test_risk_output_rejects_an_unknown_rating(self) -> None:
        with self.assertRaises(ValidationError):
            RiskOutput(
                narrative="风险分析",
                overall_rating="极高",
                key_risks=[],
                evidence=[],
            )

    def test_output_rejects_duplicate_evidence_ids(self) -> None:
        evidence = {
            "id": "industry-1",
            "kind": "web",
            "title": "行业报告",
            "url": "https://example.test/industry",
            "publisher": None,
            "published_date": None,
            "excerpt": None,
            "source_agent": "industry_analyst",
        }

        with self.assertRaises(ValidationError):
            IndustryOutput(narrative="行业分析", evidence=[evidence, evidence])

    def test_valuation_agent_output_rejects_duplicate_evidence_ids(self) -> None:
        evidence = Evidence(
            id="valuation-1",
            kind="web",
            title="市场数据",
            url="https://example.test/market",
            source_agent="valuation_analyst",
        )

        with self.assertRaises(ValidationError):
            ValuationAgentOutput(
                narrative="估值分析",
                evidence=[evidence, evidence],
            )

    def test_evidence_models_preserve_missing_values_in_json(self) -> None:
        output = ValuationOutput(
            narrative="估值分析",
            pe_ratio=None,
            pb_ratio=None,
            ps_ratio=None,
            evidence=[
                Evidence(
                    id="valuation-1",
                    kind="web",
                    title="市场数据",
                    url="https://example.test/market",
                    publisher=None,
                    published_date=None,
                    excerpt=None,
                    source_agent="valuation_analyst",
                )
            ],
            market_inputs=MarketInputs(
                price=None,
                market_cap=None,
                currency=None,
                as_of=None,
                evidence_id=None,
            ),
        )

        payload = output.model_dump(mode="json")

        self.assertIsNone(payload["evidence"][0]["publisher"])
        self.assertIsNone(payload["evidence"][0]["published_date"])
        self.assertIsNone(payload["market_inputs"]["price"])
        self.assertIsNone(payload["market_inputs"]["as_of"])

    def test_outputs_do_not_forbid_extra_fields(self) -> None:
        output = IndustryOutput.model_validate(
            {
                "narrative": "行业分析",
                "evidence": [],
                "confidence": 0.9,
            }
        )

        self.assertEqual(output.narrative, "行业分析")

    def test_analysis_state_only_requires_initial_inputs(self) -> None:
        self.assertEqual(
            AnalysisState.__required_keys__,
            {"ticker", "years", "report_date"},
        )
        self.assertEqual(
            AnalysisState.__optional_keys__,
            {
                "industry",
                "fundamentals",
                "valuation",
                "risk",
                "synthesis",
            },
        )


if __name__ == "__main__":
    unittest.main()
