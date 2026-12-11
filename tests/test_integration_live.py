"""Live integration test against the real Adzuna API (and LLM if configured).

Skipped unless RUN_LIVE_TESTS=1 and real Adzuna credentials are present:
    RUN_LIVE_TESTS=1 pytest tests/test_integration_live.py -v
"""
import os

import pytest
from langgraph.checkpoint.memory import MemorySaver

from tests.conftest import CLEAR_REQUEST, REAL_ENV

live = pytest.mark.skipif(
    os.getenv("RUN_LIVE_TESTS") != "1" or not (REAL_ENV["ADZUNA_APP_ID"] and REAL_ENV["ADZUNA_APP_KEY"]),
    reason="set RUN_LIVE_TESTS=1 and real ADZUNA_APP_ID/ADZUNA_APP_KEY to run",
)


@pytest.fixture
def real_env(monkeypatch):
    for k, v in REAL_ENV.items():
        if v:
            monkeypatch.setenv(k, v)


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
def test_live_clear_request_end_to_end(real_env):
    from agent.graph import ScoutSession, build_graph
    from tools.jobs_tool import set_jobs_provider
    set_jobs_provider(None)
    s = ScoutSession(graph=build_graph(checkpointer=MemorySaver()))
    tid = s.new_thread_id()
    out = s.start(tid, CLEAR_REQUEST)
    assert out["interrupt"]["type"] == "plan_approval"
    out = s.resume(tid, {"action": "approve"})
    assert out["status"] in {"complete", "error"}
    if out["status"] == "complete":
        assert out["values"]["brief"]["run_notes"]["data_source"] == "adzuna_live"
