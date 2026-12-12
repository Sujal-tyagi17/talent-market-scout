"""Modular LLM access: Gemini primary, Groq optional fallback.

Nodes never talk to a vendor SDK directly. They use an `LLMProvider`, which
offers exactly two capabilities:

* `structured(schema, messages)`: Pydantic structured output with validation,
  one corrective retry, then the fallback model. Raises `LLMError` on failure.
* `tool_model(tools)`: a chat model with the tools bound (`bind_tools`), with
  the fallback model attached via `with_fallbacks`.

Tests inject a scripted provider with the same interface, so the graph is
exercised end to end without network access.
"""
from __future__ import annotations

import logging
from typing import Any, Optional, Sequence, Type, TypeVar

from langchain_core.messages import BaseMessage, HumanMessage
from langchain_core.rate_limiters import InMemoryRateLimiter
from pydantic import BaseModel, ValidationError

from config.settings import Settings, get_settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """Raised when no configured model produced a valid response."""


class LLMProvider:
    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self._models: list[tuple[str, Any]] = []
        s = self.settings
        if s.gemini_api_key:
            from langchain_google_genai import ChatGoogleGenerativeAI

            self._models.append(
                (
                    f"gemini:{s.gemini_model}",
                    ChatGoogleGenerativeAI(
                        model=s.gemini_model,
                        google_api_key=s.gemini_api_key,
                        temperature=s.llm_temperature,
                        max_retries=s.llm_max_retries,
                        timeout=s.llm_timeout_s,
                        rate_limiter=_limiter(s.gemini_rpm),
                    ),
                )
            )
        if s.groq_api_key:
            from langchain_groq import ChatGroq

            self._models.append(
                (
                    f"groq:{s.groq_model}",
                    ChatGroq(
                        model=s.groq_model,
                        api_key=s.groq_api_key,
                        temperature=s.llm_temperature,
                        max_retries=s.llm_max_retries,
                        request_timeout=s.llm_timeout_s,
                        rate_limiter=_limiter(s.groq_rpm),
                    ),
                )
            )

    @property
    def available(self) -> bool:
        return bool(self._models)

    @property
    def model_names(self) -> list[str]:
        return [name for name, _ in self._models]

    # ------------------------------------------------------------------ structured
    def structured(self, schema: Type[T], messages: Sequence[BaseMessage]) -> T:
        if not self._models:
            raise LLMError("No LLM configured (set GEMINI_API_KEY and/or GROQ_API_KEY)")
        errors: list[str] = []
        for name, model in self._models:
            runnable = model.with_structured_output(schema)
            msgs = list(messages)
            for attempt in range(2):  # first try + one corrective retry
                try:
                    result = runnable.invoke(msgs)
                    if result is None:
                        raise ValueError("model returned no structured output")
                    if isinstance(result, dict):
                        result = schema.model_validate(result)
                    elif not isinstance(result, schema):
                        result = schema.model_validate(result.model_dump())
                    return result
                except (ValidationError, ValueError, TypeError) as exc:
                    errors.append(f"{name} attempt {attempt + 1}: invalid output ({_short(exc)})")
                    msgs = list(messages) + [
                        HumanMessage(
                            content=(
                                "Your previous answer failed schema validation: "
                                f"{_short(exc)}. Return a corrected answer that matches "
                                f"the {schema.__name__} schema exactly."
                            )
                        )
                    ]
                except Exception as exc:  # network, auth, rate limit after SDK retries
                    errors.append(f"{name}: {type(exc).__name__}: {_short(exc)}")
                    break  # move to fallback model
            logger.warning("Structured output failed on %s: %s", name, errors[-1] if errors else "")
        raise LLMError(" | ".join(errors))

    # ------------------------------------------------------------------ tools
    def tool_model(self, tools: Sequence[Any]):
        if not self._models:
            return None
        return _FallbackToolModel([(name, m.bind_tools(list(tools))) for name, m in self._models])


class _FallbackToolModel:
    """Tries each tool-bound model in order; if all fail, raises LLMError naming every failure."""

    def __init__(self, models: list[tuple[str, Any]]):
        self.models = models

    def invoke(self, messages):
        errors = []
        for name, model in self.models:
            try:
                return model.invoke(messages)
            except Exception as exc:  # rate limit, auth, network, bad model name
                errors.append(f"{name}: {type(exc).__name__}: {_short(exc)}")
                logger.warning("Tool-calling model %s failed: %s", name, _short(exc, 500))
        raise LLMError(" | ".join(errors))


def _limiter(rpm: float) -> Optional[InMemoryRateLimiter]:
    if not rpm or rpm <= 0:
        return None
    return InMemoryRateLimiter(requests_per_second=rpm / 60.0, check_every_n_seconds=0.1, max_bucket_size=1)


def _short(exc: Exception, limit: int = 220) -> str:
    text = str(exc).replace("\n", " ")
    return text[:limit] + ("..." if len(text) > limit else "")
