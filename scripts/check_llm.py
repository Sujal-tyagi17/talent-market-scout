"""Check each configured LLM separately: structured output and tool calling.

    python -m scripts.check_llm
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from langchain_core.messages import HumanMessage  # noqa: E402

from agent.schemas import ClarityAssessment  # noqa: E402
from config.settings import get_settings  # noqa: E402
from services.llm import LLMProvider  # noqa: E402
from tools.jobs_tool import search_jobs  # noqa: E402


def main() -> int:
    provider = LLMProvider(get_settings())
    if not provider.available:
        print("No LLM key configured (GEMINI_API_KEY / GROQ_API_KEY).")
        return 1
    msg = [HumanMessage("Is the hiring request 'Data Analyst, Bangalore' specific enough to search? "
                        "Use is_clear and questions.")]
    ok = True
    for name, model in provider._models:
        try:
            out = model.with_structured_output(ClarityAssessment).invoke(msg)
            print(f"[OK]   {name} structured output -> is_clear={getattr(out, 'is_clear', out)}")
        except Exception as exc:
            ok = False
            print(f"[FAIL] {name} structured output -> {type(exc).__name__}: {str(exc)[:500]}")
        try:
            ai = model.bind_tools([search_jobs]).invoke(
                [HumanMessage("Search for Data Analyst jobs in Bangalore, country code in. Call the tool.")])
            print(f"[OK]   {name} tool calling -> {[c['name'] for c in ai.tool_calls] or 'no tool call'}")
        except Exception as exc:
            ok = False
            print(f"[FAIL] {name} tool calling -> {type(exc).__name__}: {str(exc)[:500]}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
