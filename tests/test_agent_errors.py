from __future__ import annotations

import unittest
from datetime import date
from unittest.mock import patch

from langchain_core.messages import AIMessage

from stockagent.agents import run_stock_analysis_agent
from stockagent.agents.errors import (
    AgentError,
    AgentOutputError,
    LLMResponseError,
    LLMTimeoutError,
)
from stockagent.agents.llm import (
    _is_native_openai_base_url,
    build_model,
    build_openai_model,
)
from stockagent.config import DEFAULT_LLM_MODEL, LLMConfig
from stockagent.errors import ConfigurationError


class FakeGraph:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc
        self.initial_state: dict | None = None

    def invoke(self, initial_state: dict) -> dict:
        self.initial_state = initial_state
        raise self.exc


class FakeWorkflow:
    def __init__(self, graph: FakeGraph) -> None:
        self.graph = graph

    def compile(self) -> FakeGraph:
        return self.graph


class FakeSetup:
    def __init__(self, workflow: FakeWorkflow) -> None:
        self.workflow = workflow

    def build(self) -> FakeWorkflow:
        return self.workflow


class AgentErrorsTest(unittest.TestCase):
    def test_agent_output_error_is_an_agent_error(self) -> None:
        self.assertTrue(issubclass(AgentOutputError, AgentError))

    def test_native_openai_base_url_detection(self) -> None:
        self.assertTrue(_is_native_openai_base_url(None))
        self.assertTrue(_is_native_openai_base_url(""))
        self.assertTrue(_is_native_openai_base_url("https://api.openai.com/v1"))
        self.assertTrue(_is_native_openai_base_url("api.openai.com/v1"))
        self.assertFalse(_is_native_openai_base_url("https://relay.example.com/v1"))
        self.assertFalse(_is_native_openai_base_url("http://localhost:1234/v1"))

    def test_build_model_routes_openai_provider_to_openai_builder(self) -> None:
        llm_config = LLMConfig(
            api_key="test-key",
            base_url="https://example.test/v1",
            model=DEFAULT_LLM_MODEL,
        )

        with patch(
            "stockagent.agents.llm.build_openai_model",
            return_value="openai-model",
        ) as build_openai_model:
            model = build_model(llm_config)

        build_openai_model.assert_called_once_with(llm_config, "gpt-5.5")
        self.assertEqual(model, "openai-model")

    def test_build_model_rejects_anthropic_provider(self) -> None:
        llm_config = LLMConfig(
            api_key="test-key",
            base_url="",
            model="anthropic:claude-sonnet-4-6",
        )

        with self.assertRaises(ConfigurationError):
            build_model(llm_config)

    def test_build_model_requires_provider_prefix(self) -> None:
        llm_config = LLMConfig(
            api_key="test-key",
            base_url="",
            model="custom-model",
        )

        with self.assertRaises(ConfigurationError):
            build_model(llm_config)

    def test_build_model_rejects_unknown_provider(self) -> None:
        llm_config = LLMConfig(
            api_key="test-key",
            base_url="",
            model="custom:model",
        )

        with self.assertRaises(ConfigurationError):
            build_model(llm_config)

    def test_run_stock_analysis_agent_wraps_timeout_errors(self) -> None:
        progress_reporter = object()
        llm_config = LLMConfig(
            api_key="test-key",
            base_url="https://example.test/v1",
            model=DEFAULT_LLM_MODEL,
        )
        workflow = FakeWorkflow(FakeGraph(TimeoutError("request timed out")))
        setup = FakeSetup(workflow)

        with (
            patch("stockagent.agents.orchestrator.build_model", return_value="model"),
            patch(
                "stockagent.agents.orchestrator.AnalysisGraphSetup",
                return_value=setup,
            ),
        ):
            with self.assertRaises(LLMTimeoutError) as context:
                run_stock_analysis_agent(
                    "NVDA",
                    3,
                    llm_config,
                    progress_reporter,
                    date(2026, 9, 3),
                )

        self.assertEqual(context.exception.model, DEFAULT_LLM_MODEL)

    def test_run_stock_analysis_agent_wraps_non_timeout_errors(self) -> None:
        progress_reporter = object()
        llm_config = LLMConfig(
            api_key="test-key",
            base_url="https://example.test/v1",
            model=DEFAULT_LLM_MODEL,
        )
        workflow = FakeWorkflow(FakeGraph(RuntimeError("bad response")))
        setup = FakeSetup(workflow)

        with (
            patch("stockagent.agents.orchestrator.build_model", return_value="model"),
            patch(
                "stockagent.agents.orchestrator.AnalysisGraphSetup",
                return_value=setup,
            ),
        ):
            with self.assertRaises(LLMResponseError):
                run_stock_analysis_agent(
                    "NVDA",
                    3,
                    llm_config,
                    progress_reporter,
                    date(2026, 9, 3),
                )

    def test_build_openai_model_enables_responses_api_for_native_openai(self) -> None:
        llm_config = LLMConfig(
            api_key="test-key",
            base_url="https://api.openai.com/v1",
            model=DEFAULT_LLM_MODEL,
        )

        with patch(
            "langchain_openai.ChatOpenAI", return_value="chat-openai"
        ) as chat_openai:
            model = build_openai_model(llm_config, "gpt-5.5")

        chat_openai.assert_called_once_with(
            model="gpt-5.5",
            api_key="test-key",
            base_url="https://api.openai.com/v1",
            timeout=180,
            use_responses_api=True,
        )
        self.assertEqual(model, "chat-openai")

    def test_build_openai_model_enables_responses_api_for_custom_base_url(
        self,
    ) -> None:
        llm_config = LLMConfig(
            api_key="test-key",
            base_url="https://relay.example.com/v1",
            model=DEFAULT_LLM_MODEL,
        )

        with patch(
            "langchain_openai.ChatOpenAI", return_value="chat-openai"
        ) as chat_openai:
            model = build_openai_model(llm_config, "gpt-5.5")

        chat_openai.assert_called_once_with(
            model="gpt-5.5",
            api_key="test-key",
            base_url="https://relay.example.com/v1",
            timeout=180,
            use_responses_api=True,
            disable_streaming="tool_calling",
        )
        self.assertEqual(model, "chat-openai")

    def test_custom_openai_model_bypasses_streaming_for_tool_calls(self) -> None:
        from langchain_openai import ChatOpenAI

        llm_config = LLMConfig(
            api_key="test-key",
            base_url="https://relay.example.com/v1",
            model=DEFAULT_LLM_MODEL,
        )
        model = build_openai_model(llm_config, "gpt-5.5").bind_tools(
            [
                {
                    "type": "function",
                    "function": {
                        "name": "web_search",
                        "description": "Search the web.",
                        "parameters": {
                            "type": "object",
                            "properties": {"query": {"type": "string"}},
                            "required": ["query"],
                        },
                    },
                }
            ]
        )
        response = AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "web_search",
                    "args": {"query": "AAPL industry trends"},
                    "id": "call-complete",
                    "type": "tool_call",
                }
            ],
        )

        with (
            patch.object(
                ChatOpenAI,
                "_stream",
                side_effect=AssertionError("tool request used token streaming"),
            ) as stream_model,
            patch.object(ChatOpenAI, "invoke", return_value=response) as invoke_model,
        ):
            chunks = list(model.stream("Search for AAPL industry trends."))

        self.assertEqual(chunks, [response])
        stream_model.assert_not_called()
        invoke_model.assert_called_once()


if __name__ == "__main__":
    unittest.main()
