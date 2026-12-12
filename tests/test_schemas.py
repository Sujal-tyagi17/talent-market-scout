"""Pydantic validation, LLM structured-output retry/fallback, report rendering."""
import json

import pytest
from langgraph.checkpoint.memory import MemorySaver
from pydantic import ValidationError

from agent.graph import ScoutSession, build_graph
from agent.schemas import ClarityAssessment, Compensation, HiringRequest, MarketBrief, SearchPlan
from config.settings import get_settings
from services.llm import LLMError, LLMProvider
from services.report import postings_to_csv, run_notes_markdown, to_json, to_markdown
from tests.conftest import CLEAR_REQUEST


def test_hiring_request_validation():
    r = HiringRequest(role=" Data Analyst ", location="Bangalore", currency="inr", work_mode="Any")
    assert r.role == "Data Analyst" and r.currency == "INR" and r.work_mode is None
    with pytest.raises(ValidationError):
        HiringRequest(role="", location="Bangalore")
    with pytest.raises(ValidationError):
        HiringRequest(role="Analyst", location="X", currency="RUPEES")


def test_clarity_requires_questions_when_ambiguous():
    with pytest.raises(ValidationError):
        ClarityAssessment(is_clear=False, questions=[])
    with pytest.raises(ValidationError):
        ClarityAssessment(is_clear=False, questions=["a", "b", "c", "d"])


def test_search_plan_validation():
    p = SearchPlan(primary_title="Data Analyst", alternative_titles=["BI Analyst", "bi analyst"],
                   location="Bangalore", country="IN")
    assert p.country == "in" and p.alternative_titles == ["BI Analyst"]
    with pytest.raises(ValidationError):
        SearchPlan(primary_title="X", location="Y", country="ind")


def test_compensation_ordering_enforced():
    with pytest.raises(ValidationError):
        Compensation(currency="INR", minimum_salary=10, median_salary=5, maximum_salary=20,
                     salary_disclosure_percentage=50, sample_size=3, confidence="Low")
    with pytest.raises(ValidationError):
        Compensation(currency="INR", median_salary=5, salary_disclosure_percentage=0, sample_size=0, confidence="Low")


@pytest.fixture
def brief(mock_provider):
    mock_provider(per_query=40)
    s = ScoutSession(graph=build_graph(checkpointer=MemorySaver()))
    tid = s.new_thread_id()
    s.start(tid, CLEAR_REQUEST)
    out = s.resume(tid, {"action": "approve"})
    return out["values"]


def test_market_brief_round_trip_and_consistency(brief):
    b = MarketBrief.model_validate(brief["brief"])
    assert b.compensation.sample_size <= b.demand.relevant_postings
    bad = json.loads(json.dumps(brief["brief"]))
    bad["skills"][0]["posting_count"] = 10_000
    with pytest.raises(ValidationError):
        MarketBrief.model_validate(bad)


def test_reports_render(brief):
    md = to_markdown(brief["brief"])
    for h in ["## Executive Summary", "## Demand and Volume", "## Compensation", "## Skills Intelligence",
              "## Recommendations", "## Hiring Outlook", "## Confidence and Limitations", "## Run Notes"]:
        assert h in md
    data = json.loads(to_json(brief["brief"]))
    assert "observations" not in data["compensation"]
    csv = postings_to_csv(brief["relevant_postings"])
    assert csv.splitlines()[0].startswith("id,title,company") and len(csv.splitlines()) == len(brief["relevant_postings"]) + 1
    assert "Execution log" in run_notes_markdown(brief["brief"])


# ------------------------------------------------------------- LLMProvider retry / fallback
class _Runnable:
    def __init__(self, outputs):
        self.outputs = list(outputs)

    def invoke(self, msgs):
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


class _Model:
    def __init__(self, outputs):
        self.r = _Runnable(outputs)

    def with_structured_output(self, schema):
        return self.r


def _provider(*models):
    p = LLMProvider(get_settings())
    p._models = [(f"m{i}", m) for i, m in enumerate(models)]
    return p


def test_structured_retry_after_invalid_output():
    p = _provider(_Model([{"is_clear": False, "questions": []}, {"is_clear": True}]))
    assert p.structured(ClarityAssessment, []).is_clear is True


def test_structured_falls_back_to_second_model_on_rate_limit():
    p = _provider(_Model([RuntimeError("429 rate limit")]), _Model([ClarityAssessment(is_clear=True)]))
    assert p.structured(ClarityAssessment, []).is_clear


def test_structured_raises_clear_error_when_all_fail():
    p = _provider(_Model([None, None]))
    with pytest.raises(LLMError):
        p.structured(ClarityAssessment, [])
    with pytest.raises(LLMError):
        LLMProvider(get_settings()).structured(ClarityAssessment, [])  # no keys configured


def test_settings_redact_secrets():
    red = get_settings().redacted()
    assert red["adzuna_app_key"] == "***set***" and "test-key-456" not in json.dumps(red)


def test_tool_model_falls_back_and_reports_every_error():
    from services.llm import _FallbackToolModel

    class Boom:
        def __init__(self, msg):
            self.msg = msg

        def invoke(self, m):
            raise RuntimeError(self.msg)

    class Ok:
        def invoke(self, m):
            return "ok"

    assert _FallbackToolModel([("a", Boom("429")), ("b", Ok())]).invoke([]) == "ok"
    with pytest.raises(LLMError) as e:
        _FallbackToolModel([("gemini", Boom("429 RESOURCE_EXHAUSTED")), ("groq", Boom("model decommissioned"))]).invoke([])
    assert "RESOURCE_EXHAUSTED" in str(e.value) and "decommissioned" in str(e.value)


def test_rate_limiter_configured_from_settings(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_RPM", "6")
    p = LLMProvider(get_settings())
    assert p._models[0][1].rate_limiter is not None
    monkeypatch.setenv("GEMINI_RPM", "0")
    assert LLMProvider(get_settings())._models[0][1].rate_limiter is None
