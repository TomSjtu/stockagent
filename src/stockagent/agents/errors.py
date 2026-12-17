from __future__ import annotations

from collections.abc import Iterator

from langchain.agents.structured_output import StructuredOutputError
from langchain_core.exceptions import OutputParserException

from stockagent.data.errors import (
    MissingFiscalYearsError,
    NoDataError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
)
from stockagent.errors import ConfigurationError, StockAgentError


class AgentError(StockAgentError):
    """Base class for agent orchestration failures."""


class AgentOutputError(AgentError):
    """An agent result is missing or violates its output contract."""


class LLMError(AgentError):
    """Base class for language-model call failures."""


class LLMTimeoutError(LLMError):
    """The configured language model did not respond before timing out."""

    def __init__(self, model: str, detail: str = "") -> None:
        self.model = model
        self.detail = detail

        message = f"LLM request timed out for model {model!r}"
        if detail:
            message += f": {detail}"
        super().__init__(message)


class LLMResponseError(LLMError):
    """The configured language model request failed."""

    def __init__(self, model: str, detail: str = "") -> None:
        self.model = model
        self.detail = detail

        message = f"LLM request failed for model {model!r}"
        if detail:
            message += f": {detail}"
        super().__init__(message)


def classify_llm_error(exc: Exception, model: str) -> LLMError:
    """Classify an unexpected model-call exception for the orchestration boundary."""
    if any(_is_timeout_error(error) for error in _exception_chain(exc)):
        return LLMTimeoutError(model=model, detail=str(exc))
    return LLMResponseError(model=model, detail=str(exc))


_PERMANENT_INPUT_ERRORS = (
    ConfigurationError,
    ProviderNotConfiguredError,
    NoDataError,
    MissingFiscalYearsError,
)
_RETRYABLE_ERRORS = (
    AgentOutputError,
    StructuredOutputError,
    OutputParserException,
    ProviderRateLimitError,
    ConnectionError,
)


def is_retryable_node_error(exc: Exception) -> bool:
    """Retry transient requests and invalid agent responses, not missing inputs."""
    for error in _exception_chain(exc):
        if isinstance(error, _PERMANENT_INPUT_ERRORS):
            return False
        if isinstance(error, _RETRYABLE_ERRORS) or _is_timeout_error(error):
            return True

        # OpenAI SDK 直接暴露 status_code，HTTP 客户端通常将其放在 response 上。
        status = getattr(error, "status_code", None)
        if status is None:
            status = getattr(getattr(error, "response", None), "status_code", None)
        if isinstance(status, int):
            return status in (408, 429) or 500 <= status < 600
        # 第三方连接异常并不都继承 Python 内置的 ConnectionError。
        if type(error).__name__ in {
            "APIConnectionError",
            "ConnectionError",
            "ConnectError",
            "ReadError",
            "RemoteProtocolError",
        }:
            return True
    return False


def _is_timeout_error(exc: BaseException) -> bool:
    return "timeout" in type(exc).__name__.lower()


def _exception_chain(exc: BaseException) -> Iterator[BaseException]:
    """Visit wrapped provider errors once, even for a cyclic exception chain."""
    current: BaseException | None = exc
    seen: set[int] = set()
    # 第三方异常可形成 cause/context 环；按对象身份去重，确保分类本身不会卡住
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__
