"""Shared fixtures: isolated env, scripted LLM, mocked jobs provider."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

import os

# Captured before the autouse fixture swaps in dummy credentials (used by live tests only).
REAL_ENV = {k: os.environ.get(k, "") for k in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "GEMINI_API_KEY", "GROQ_API_KEY")}
try:
    from dotenv import dotenv_values

    for _k, _v in dotenv_values(Path(__file__).resolve().parents[1] / ".env").items():
        if _k in REAL_ENV and not REAL_ENV[_k] and _v:
            REAL_ENV[_k] = _v
except ImportError:  # pragma: no cover
    pass

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import get_settings  # noqa: E402
from tests.fixtures.mock_adzuna import MockAdzunaProvider  # noqa: E402
from tools import jobs_tool  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch):
    for key in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GROQ_API_KEY", "FX_RATES_JSON", "TARGET_POSTINGS",
                "BATCH_SIZE", "MAX_BROADEN_RETRIES"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("ADZUNA_APP_ID", "test-id-123")
    monkeypatch.setenv("ADZUNA_APP_KEY", "test-key-456")
    yield
    jobs_tool.set_jobs_provider(None)


@pytest.fixture
def mock_provider():
    def _make(**kw) -> MockAdzunaProvider:
        p = MockAdzunaProvider(**kw)
        jobs_tool.set_jobs_provider(p)
        return p
    return _make


class FakeToolModel:
    def __init__(self, turns: list[AIMessage]):
        self.turns = list(turns)
        self.seen: list[list] = []

    def invoke(self, messages):
        self.seen.append(list(messages))
        return self.turns.pop(0) if self.turns else AIMessage(content="done")


class ScriptedLLM:
    """LLMProvider stand-in. `responses` maps schema name -> list of results
    (pydantic objects, dicts or Exceptions), consumed in order."""

    available = True
    model_names = ["scripted"]

    def __init__(self, responses: dict[str, list[Any]] | None = None, tool_turns: list[AIMessage] | None = None):
        self.responses = {k: list(v) for k, v in (responses or {}).items()}
        self.tool = FakeToolModel(tool_turns or [])
        self.calls: list[str] = []

    def structured(self, schema, messages):
        self.calls.append(schema.__name__)
        queue = self.responses.get(schema.__name__)
        if not queue:
            from services.llm import LLMError
            raise LLMError(f"no scripted response for {schema.__name__}")
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, schema) else schema.model_validate(item)

    def tool_model(self, tools):
        return self.tool


@pytest.fixture
def settings():
    return get_settings()


CLEAR_REQUEST = {"role": "Data Analyst", "location": "Bangalore, India",
                 "seniority": "Entry-level / Junior", "currency": "INR"}
AMBIGUOUS_REQUEST = {"role": "Engineer", "location": "Texas, USA"}
