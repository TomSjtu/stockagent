from __future__ import annotations

import unittest
from collections.abc import Callable
from unittest.mock import patch

from langchain.agents.structured_output import ToolStrategy

from stockagent import tools as tool_adapters
from stockagent.agents.fundamentals_agent import build_fundamentals_agent
from stockagent.agents.industry_agent import build_industry_agent
from stockagent.agents.progress import _STAGE_DISPLAY_NAMES
from stockagent.agents.risk_agent import build_risk_agent
from stockagent.agents.state import (
    FundamentalsAgentOutput,
    IndustryOutput,
    RiskOutput,
    ValuationAgentOutput,
)
from stockagent.agents.valuation_agent import build_valuation_agent
from stockagent.tools import (
    compute_valuation_metrics,
    get_consensus_estimates,
    get_fundamentals_analysis,
    get_market_options_sentiment,
    get_market_quote,
    get_peer_valuation_metrics,
    get_price_volume_summary,
    get_target_options_sentiment,
    web_search,
)


class AgentBuildersTest(unittest.TestCase):
    def test_tool_exports_only_contain_adapters_attached_to_agents(self) -> None:
        attached_tools = set()

        for module, builder in (
            ("stockagent.agents.industry_agent", build_industry_agent),
            ("stockagent.agents.fundamentals_agent", build_fundamentals_agent),
            ("stockagent.agents.valuation_agent", build_valuation_agent),
            ("stockagent.agents.risk_agent", build_risk_agent),
        ):
            with self.subTest(module=module):
                with patch(f"{module}.create_agent") as create_agent:
                    builder(object())

                attached_tools.update(create_agent.call_args.kwargs["tools"])

        exported_tools = {
            getattr(tool_adapters, name) for name in tool_adapters.__all__
        }
        self.assertEqual(
            exported_tools,
            attached_tools,
            "工具导出必须与 Agent 挂载保持一致；请接线或清理工具，不要修改此断言",
        )

    def test_industry_builder_uses_search_and_industry_output(self) -> None:
        self._assert_builder_contract(
            module="stockagent.agents.industry_agent",
            builder=build_industry_agent,
            tools=[web_search],
            output_type=IndustryOutput,
            prompt_terms=("实际采用", "kind='web'", "[industry-1]", "来源优先级"),
        )

    def test_fundamentals_builder_uses_single_aggregate_tool(self) -> None:
        self._assert_builder_contract(
            module="stockagent.agents.fundamentals_agent",
            builder=build_fundamentals_agent,
            tools=[get_fundamentals_analysis],
            output_type=FundamentalsAgentOutput,
            prompt_terms=("SEC 10-K", "[sec-"),
            forbidden_prompt_terms=("financial_filings",),
        )

    def test_valuation_builder_uses_market_enrichment_valuation_and_search_tools(
        self,
    ) -> None:
        self._assert_builder_contract(
            module="stockagent.agents.valuation_agent",
            builder=build_valuation_agent,
            tools=[
                get_market_quote,
                compute_valuation_metrics,
                get_peer_valuation_metrics,
                get_price_volume_summary,
                get_consensus_estimates,
                web_search,
            ],
            output_type=ValuationAgentOutput,
            prompt_terms=(
                "get_market_quote",
                "compute_valuation_metrics",
                "get_peer_valuation_metrics",
                "get_price_volume_summary",
                "get_consensus_estimates",
                "[market-1]",
                "实际采用",
                "kind='web'",
                "[valuation-1]",
                "来源优先级",
            ),
            forbidden_prompt_terms=(
                "market_inputs",
                "估值字段",
                "实际传入 compute_valuation_metrics",
                "get_target_options_sentiment",
                "get_market_options_sentiment",
            ),
        )

    def test_risk_builder_uses_volatility_options_and_search_tools(self) -> None:
        self._assert_builder_contract(
            module="stockagent.agents.risk_agent",
            builder=build_risk_agent,
            tools=[
                get_price_volume_summary,
                get_target_options_sentiment,
                get_market_options_sentiment,
                web_search,
            ],
            output_type=RiskOutput,
            prompt_terms=(
                "get_price_volume_summary",
                "get_target_options_sentiment",
                "get_market_options_sentiment",
                "[market-1]",
                "实际采用",
                "kind='web'",
                "[risk-1]",
                "来源优先级",
            ),
        )

    def test_all_attached_agent_tools_register_progress_stage_names(self) -> None:
        for agent_name, module, builder in (
            ("industry_analyst", "stockagent.agents.industry_agent", build_industry_agent),
            (
                "fundamentals_analyst",
                "stockagent.agents.fundamentals_agent",
                build_fundamentals_agent,
            ),
            (
                "valuation_analyst",
                "stockagent.agents.valuation_agent",
                build_valuation_agent,
            ),
            ("risk_analyst", "stockagent.agents.risk_agent", build_risk_agent),
        ):
            with patch(f"{module}.create_agent") as create_agent:
                builder(object())
            for tool in create_agent.call_args.kwargs["tools"]:
                tool_name = tool.__name__
                with self.subTest(agent=agent_name, tool=tool_name):
                    self.assertIn((agent_name, tool_name), _STAGE_DISPLAY_NAMES)

    def _assert_builder_contract(
        self,
        *,
        module: str,
        builder: Callable[..., object],
        tools: list[object],
        output_type: type,
        prompt_terms: tuple[str, ...],
        forbidden_prompt_terms: tuple[str, ...] = (),
    ) -> None:
        model = object()
        built_agent = object()

        with patch(f"{module}.create_agent", return_value=built_agent) as create_agent:
            result = builder(model)

        self.assertIs(result, built_agent)
        create_agent.assert_called_once()
        kwargs = create_agent.call_args.kwargs
        self.assertIs(kwargs["model"], model)
        self.assertEqual(kwargs["tools"], tools)
        self.assertIsInstance(kwargs["system_prompt"], str)
        self.assertTrue(kwargs["system_prompt"].strip())
        for prompt_term in prompt_terms:
            with self.subTest(prompt_term=prompt_term):
                self.assertIn(prompt_term, kwargs["system_prompt"])
        for prompt_term in forbidden_prompt_terms:
            with self.subTest(forbidden_prompt_term=prompt_term):
                self.assertNotIn(prompt_term, kwargs["system_prompt"])
        self.assertNotIn("read_file", kwargs["system_prompt"])
        self.assertNotIn("write_file", kwargs["system_prompt"])
        strategy = kwargs["response_format"]
        self.assertIsInstance(strategy, ToolStrategy)
        self.assertIs(strategy.schema, output_type)
        self.assertFalse(strategy.handle_errors)


if __name__ == "__main__":
    unittest.main()
