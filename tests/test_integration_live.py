"""Live integration tests against the real Adzuna API (and Gemini/Groq if configured).

Skipped unless RUN_LIVE_TESTS=1 and real Adzuna credentials are present:
    RUN_LIVE_TESTS=1 pytest tests/test_integration_live.py -v

Each scenario checks the graph checkpoint itself (where it is paused, whether
it resumed on the same thread), not just whether a report appeared.
"""
import json
import os

import pytest
from langgraph.checkpoint.memory import MemorySaver

from tests.conftest import REAL_ENV

live = pytest.mark.skipif(
    os.getenv("RUN_LIVE_TESTS") != "1" or not (REAL_ENV["ADZUNA_APP_ID"] and REAL_ENV["ADZUNA_APP_KEY"]),
    reason="set RUN_LIVE_TESTS=1 and real ADZUNA_APP_ID/ADZUNA_APP_KEY to run",
)

TEST1_CLEAR = {"role": "Data Analyst", "location": "Bangalore, India", "seniority": "Entry-level", "currency": "INR"}
TEST2_AMBIGUOUS = {"role": "Engineer", "location": "Texas, USA"}


@pytest.fixture
def real_env(monkeypatch):
    for k, v in REAL_ENV.items():
        if v:
            monkeypatch.setenv(k, v)


@pytest.fixture
def session(real_env):
    from agent.graph import ScoutSession, build_graph
    from tools.jobs_tool import set_jobs_provider
    set_jobs_provider(None)  # real Adzuna client
    return ScoutSession(graph=build_graph(checkpointer=MemorySaver()))


def _snapshot(s, tid):
    return s.graph.get_state(s.config(tid))


def _check_reports(brief):
    from services.report import to_json, to_markdown
    data = json.loads(to_json(brief))
    md = to_markdown(brief)
    assert data["run_notes"]["data_source"] == "adzuna_live"
    for section in ("Executive Summary", "Demand and Volume", "Compensation", "Skills Intelligence",
                    "Recommendations", "Hiring Outlook", "Confidence and Limitations", "Run Notes"):
        assert f"## {section}" in md
    assert all(src["url"] for src in brief["sources"])


@live
def test_live_adzuna_search(real_env):
    from tools.jobs_tool import search_jobs, set_jobs_provider
    set_jobs_provider(None)
    out = search_jobs.invoke({"role": "Data Analyst", "location": "Bangalore", "country": "in"})
    assert out["status"] in {"ok", "empty"}, out.get("error")
    if out["postings"]:
        p = out["postings"][0]
        assert p["title"] and p["url"] and p["source"] == "adzuna"


@live
def test_live_test1_clear_request_skips_clarification(session):
    s = session
    tid = s.new_thread_id()
    out = s.start(tid, TEST1_CLEAR)

    snap = _snapshot(s, tid)
    print(f"\n[Test 1] paused at {snap.next}; questions asked: {snap.values.get('clarification_questions')}")
    assert out["status"] == "interrupted"
    assert out["interrupt"]["type"] == "plan_approval", "clear request must not pause for clarification"
    assert snap.next == ("approve_plan",)
    assert not any(e.startswith("clarify:") for e in snap.values["run_log"])
    assert snap.values["search_plan"]["primary_title"]
    assert not snap.values.get("raw_postings"), "no jobs may be fetched before the plan is approved"

    out = s.resume(tid, {"action": "approve"})
    assert out["status"] == "complete", out.get("error")
    brief = out["values"]["brief"]
    print(f"[Test 1] {brief['demand']['relevant_postings']} relevant postings, "
          f"{brief['compensation']['sample_size']} salaries, top skills "
          f"{[x['name'] for x in brief['skills'][:3]]}, outlook {brief['hiring_outlook']['label']}")
    assert brief["demand"]["relevant_postings"] > 0
    assert "salary_disclosure_percentage" in brief["compensation"]
    assert brief["run_notes"]["clarification_questions"] == []
    _check_reports(brief)


@live
def test_live_test2_ambiguous_request_pauses_and_resumes(session):
    s = session
    tid = s.new_thread_id()
    out = s.start(tid, TEST2_AMBIGUOUS)

    snap = _snapshot(s, tid)
    print(f"\n[Test 2] paused at {snap.next}; questions: {out['interrupt'].get('questions')}")
    assert out["status"] == "interrupted" and out["interrupt"]["type"] == "clarification"
    assert snap.next == ("clarify",), "graph must be paused inside the clarify node"
    assert snap.interrupts, "LangGraph interrupt must be stored in the checkpoint"
    assert 1 <= len(out["interrupt"]["questions"]) <= 3
    assert not snap.values.get("raw_postings") and "search_plan" not in snap.values

    answers = {}
    for q in out["interrupt"]["questions"]:
        ql = q.lower()
        answers[q] = ("Austin" if any(w in ql for w in ("city", "metro", "entire", "all of")) else
                      "Mid-level" if any(w in ql for w in ("senior", "level", "experience")) else "Software")
    out = s.resume(tid, answers)
    while out["status"] == "interrupted" and out["interrupt"]["type"] == "clarification":
        out = s.resume(tid, {q: "Software" for q in out["interrupt"]["questions"]})

    v = out["values"]
    print(f"[Test 2] resumed on {v['thread_id']} -> {v['request']['role']} @ {v['request']['location']}")
    assert v["thread_id"] == tid, "must resume the same thread"
    assert sum(e.startswith("intake:") for e in v["run_log"]) == 1, "graph restarted instead of resuming"
    assert "software" in v["request"]["role"].lower()
    assert out["interrupt"]["type"] == "plan_approval"

    out = s.resume(tid, {"action": "approve"})
    assert out["status"] == "complete", out.get("error")
    brief = out["values"]["brief"]
    assert brief["run_notes"]["thread_id"] == tid
    assert brief["run_notes"]["clarification_answers"]
    _check_reports(brief)
