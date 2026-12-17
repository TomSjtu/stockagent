from __future__ import annotations

import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import DEFAULT, Mock, patch

from langchain.agents.structured_output import StructuredOutputError
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import ToolMessage

from stockagent.agents import orchestrator
from stockagent.agents.errors import (
    AgentOutputError,
    LLMTimeoutError,
    classify_llm_error,
    is_retryable_node_error,
)
from stockagent.agents.progress import ProgressReporter
from stockagent.app import run_stock_analysis
from stockagent.config import CLIOptions
from stockagent.data.errors import (
    MissingFiscalYearsError,
    NoDataError,
    ProviderRateLimitError,
    ProviderResponseError,
)
from stockagent.errors import ConfigurationError
from tests.factories import make_agent_result, make_synthesis_response


class RetryPolicyTest(unittest.TestCase):
    def test_default_policy(self) -> None:
        policy = orchestrator._NODE_RETRY_POLICY
        self.assertEqual(policy.max_attempts, 3)
        self.assertEqual(policy.initial_interval, 1.0)
        self.assertEqual(policy.backoff_factor, 2.0)
        self.assertTrue(policy.jitter)

    def test_direct_and_wrapped_http_status(self) -> None:
        class SDKError(Exception):
            status_code: int

        class HTTPError(Exception):
            response: SimpleNamespace

        cases = [
            (400, False),
            (401, False),
            (403, False),
            (404, False),
            (408, True),
            (429, True),
            (500, True),
            (503, True),
            (599, True),
            (600, False),
        ]
        for status, expected in cases:
            with self.subTest(status=status):
                sdk_error = SDKError()
                sdk_error.status_code = status
                http_error = HTTPError()
                http_error.response = SimpleNamespace(status_code=status)
                wrapped = ProviderResponseError("AAPL", "yahoo")
                wrapped.__cause__ = http_error
                self.assertEqual(is_retryable_node_error(sdk_error), expected)
                self.assertEqual(is_retryable_node_error(wrapped), expected)

    def test_transient_and_permanent_errors(self) -> None:
        cases = [
            (ConnectionResetError(), True),
            (ProviderRateLimitError(), True),
            (StructuredOutputError(), True),
            (OutputParserException("invalid JSON"), True),
            (ConfigurationError(), False),
            (MissingFiscalYearsError("AAPL", [2024]), False),
            (ProviderResponseError("AAPL", "edgar", "invalid record"), False),
            (TypeError(), False),
        ]
        for exc, expected in cases:
            with self.subTest(exc=type(exc)):
                self.assertEqual(is_retryable_node_error(exc), expected)

    def test_wrapped_timeout_and_cyclic_exception_chain(self) -> None:
        error = RuntimeError()
        error.__cause__ = error
        self.assertFalse(is_retryable_node_error(error))
        error.__cause__ = TimeoutError()
        self.assertTrue(is_retryable_node_error(error))
        self.assertIsInstance(classify_llm_error(error, "model"), LLMTimeoutError)


class NodeRetryTest(unittest.TestCase):
    def setUp(self) -> None:
        # 运行真实分析图，只替换外部调用和退避等待时间。
        policy = orchestrator._NODE_RETRY_POLICY._replace(
            initial_interval=0.0, jitter=False
        )
        self.enterContext(patch.object(orchestrator, "_NODE_RETRY_POLICY", policy))
        self.enterContext(
            patch.object(orchestrator, "build_fundamentals_facts", return_value={})
        )
        self.enterContext(
            patch.object(orchestrator, "build_valuation_facts", return_value={})
        )

        self.calls: dict[str, Mock] = {}
        for name in ("industry", "fundamentals", "valuation", "risk"):
            builder = self.enterContext(
                patch.object(orchestrator, f"build_{name}_agent")
            )
            stream = builder.return_value.stream
            stream.return_value = [("values", make_agent_result(name))]
            self.calls[name] = stream

        self.model = Mock()
        invoke = self.model.with_structured_output.return_value.invoke
        invoke.return_value = make_synthesis_response(
            summary="摘要", commentary="投资建议"
        )
        self.calls["synthesize"] = invoke
        self.reporter = Mock(spec=ProgressReporter)

    def _run_graph(self) -> dict:
        workflow = orchestrator.AnalysisGraphSetup(self.model, self.reporter).build()
        return workflow.compile().invoke(
            {"ticker": "AAPL", "years": 3, "report_date": date(2026, 9, 3)}
        )

    def test_timeout_retries_only_the_failed_node(self) -> None:
        for target, call in self.calls.items():
            with self.subTest(node=target):
                for other in self.calls.values():
                    other.reset_mock(side_effect=True)
                call.side_effect = [TimeoutError(), DEFAULT]

                result = self._run_graph()

                self.assertEqual(result["synthesis"].summary, "摘要")
                for name, observed in self.calls.items():
                    expected = 2 if name == target else 1
                    self.assertEqual(observed.call_count, expected, name)
                if target != "synthesize":
                    self.assertEqual(result[target].narrative, target)

    def test_invalid_synthesis_recovers_on_last_attempt(self) -> None:
        invoke = self.calls["synthesize"]
        invoke.side_effect = [{}, {**invoke.return_value, "summary": ""}, DEFAULT]
        with self.assertLogs(orchestrator.__name__, level="WARNING") as logs:
            result = self._run_graph()

        self.assertEqual(result["synthesis"].summary, "摘要")
        self.assertEqual(invoke.call_count, 3)
        self.calls["risk"].assert_called_once()
        messages = [record.getMessage() for record in logs.records]
        self.assertCountEqual(
            [msg for msg in messages if msg.startswith("重试 ")],
            ["重试 synthesize（第 2/3 次尝试）", "重试 synthesize（第 3/3 次尝试）"],
        )

    def test_permanent_error_stops_on_first_attempt(self) -> None:
        self.calls["fundamentals"].side_effect = NoDataError("AAPL", "edgar")
        with self.assertRaises(NoDataError):
            self._run_graph()
        self.calls["fundamentals"].assert_called_once()
        self.calls["valuation"].assert_not_called()

    def test_exhausted_valuation_stops_downstream_and_report_delivery(self) -> None:
        final_error = AgentOutputError("invalid valuation")
        failed_tool = ToolMessage(
            name="web_search", content="search failed", status="error", tool_call_id="1"
        )
        self.calls["valuation"].side_effect = [
            [("values", {"messages": [failed_tool]})],
            TimeoutError(),
            final_error,
        ]
        with (
            patch("stockagent.app.load_app_config"),
            patch("edgar.set_identity"),
            patch.object(orchestrator, "build_model", return_value=self.model),
            patch.object(orchestrator, "deliver_report") as deliver,
            patch("stockagent.report.writer.write_report_artifacts") as write,
            self.assertRaises(AgentOutputError) as raised,
        ):
            run_stock_analysis(CLIOptions(ticker="AAPL", years=3), self.reporter)

        self.assertIs(raised.exception, final_error)
        self.assertEqual(self.calls["valuation"].call_count, 3)
        self.calls["industry"].assert_called_once()
        self.calls["fundamentals"].assert_called_once()
        self.calls["risk"].assert_not_called()
        self.calls["synthesize"].assert_not_called()
        deliver.assert_not_called()
        write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
