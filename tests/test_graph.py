"""Graph structure, routing, tool calling, broadening limits, batching."""
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from agent.graph import ScoutSession, build_graph
from agent.routing import make_dispatch_batches, route_clarity, route_sufficiency
from agent.schemas import BriefNarrative, SearchPlan
from config.settings import get_settings
from tests.conftest import CLEAR_REQUEST, ScriptedLLM


def _run_clear(llm=None, request=CLEAR_REQUEST, approve=None):
    s = ScoutSession(graph=build_graph(llm=llm, checkpointer=MemorySaver()))
    tid = s.new_thread_id()
    out = s.start(tid, request)
    assert out["interrupt"]["type"] == "plan_approval"
    return s.resume(tid, approve or {"action": "approve"})


def test_graph_has_required_nodes_and_edges():
    g = build_graph(checkpointer=MemorySaver()).get_graph()
    nodes = set(g.nodes)
    for n in ["intake", "assess_clarity", "clarify", "plan_search", "approve_plan", "fetch_jobs",
              "dedupe_filter", "check_results", "broaden_search", "prepare_analysis", "analyze_batch",
              "merge_analysis", "generate_brief", "abort"]:
        assert n in nodes
    edges = {(e.source, e.target, e.conditional) for e in g.edges}
    assert ("assess_clarity", "clarify", True) in edges
    assert ("assess_clarity", "plan_search", True) in edges
    assert ("check_results", "broaden_search", True) in edges
    assert ("broaden_search", "fetch_jobs", False) in edges


def test_route_functions():
    assert route_clarity({"clarity": {"is_clear": True}}) == "plan_search"
    assert route_clarity({"clarity": {"is_clear": False}}) == "clarify"
    assert route_sufficiency({"sufficiency": "insufficient"}) == "broaden_search"
    assert route_sufficiency({"sufficiency": "sufficient"}) == "prepare_analysis"
    assert route_sufficiency({"sufficiency": "exhausted"}) == "prepare_analysis"
    assert route_sufficiency({"sufficiency": "no_data"}) == "abort"
    assert route_sufficiency({"sufficiency": "error"}) == "abort"


def test_clear_request_end_to_end(mock_provider):
    mock_provider(per_query=40)
    out = _run_clear()
    assert out["status"] == "complete"
    b = out["values"]["brief"]
    assert b["demand"]["relevant_postings"] >= 50
    assert b["compensation"]["currency"] == "INR"
    assert b["hiring_outlook"]["label"] in {"Favourable", "Competitive", "Hard to fill"}
    assert all(s["url"].startswith("https://example.invalid") for s in b["sources"])


def test_model_bound_tool_calling(mock_provider):
    prov = mock_provider(per_query=60)
    call = {"name": "search_jobs", "id": "call_1",
            "args": {"role": "Data Analyst", "location": "Bangalore", "country": "gb", "pages": 2}}
    llm = ScriptedLLM(
        responses={"SearchPlan": [SearchPlan(primary_title="Data Analyst", alternative_titles=["Data Scientist"],
                                             location="Bangalore", country="in", seniority_filter="Junior")],
                   "BriefNarrative": [BriefNarrative(summary="Sample summary.", suggested_job_title="Junior Data Analyst",
                                                     priority_skills=["SQL", "Quantum Basket Weaving"],
                                                     recommendation_reasoning="Grounded.")]},
        tool_turns=[AIMessage(content="", tool_calls=[call])],
    )
    out = _run_clear(llm)
    v = out["values"]
    assert any("model-directed" in e for e in v["run_log"])
    assert prov.calls[0]["country"] == "in"          # model's wrong country overridden by plan
    assert [(c["what"], c["page"]) for c in prov.calls[:2]] == [("Data Analyst", 1), ("Data Analyst", 2)]  # pagination
    assert "Data Scientist" not in v["search_plan"]["alternative_titles"]  # unrelated variant dropped
    rec = v["brief"]["recommendations"]
    assert "Quantum Basket Weaving" not in rec["priority_skills"]  # invented skill removed
    assert v["brief"]["run_notes"]["narrative_source"] == "llm"
    # the tool result was fed back to the model as a ToolMessage
    assert any(m.type == "tool" for seen in llm.tool.seen for m in seen)


def test_broadening_limited_to_two_retries(mock_provider, monkeypatch):
    monkeypatch.setenv("TARGET_POSTINGS", "500")
    prov = mock_provider(per_query=10)
    out = _run_clear()
    v = out["values"]
    assert v["broaden_retries"] == 2
    assert v["sufficiency"] == "exhausted"
    assert out["status"] == "complete"
    assert any("Low sample size" in l for l in v["brief"]["run_notes"]["limitations"])
    assert v["fetch_attempts"] == 3  # initial + 2 retries
    assert max(c["max_days_old"] for c in prov.calls) > 30  # search period widened


def test_no_results_aborts_without_fabrication(mock_provider):
    mock_provider(per_query=0)
    out = _run_clear()
    assert out["status"] == "error"
    assert "No relevant postings" in out["error"]
    assert not out["values"].get("brief")


def test_missing_credentials_abort(mock_provider, monkeypatch):
    mock_provider(fail_with="missing_credentials")
    out = _run_clear()
    assert out["status"] == "error" and "credentials" in out["error"].lower()


def test_more_than_200_postings_are_batched(mock_provider, monkeypatch):
    monkeypatch.setenv("TARGET_POSTINGS", "150")
    mock_provider(per_query=150)
    out = _run_clear()
    v = out["values"]
    n = len(v["relevant_postings"])
    assert n > 200
    expected_batches = -(-n // 200)
    assert len(v["batch_results"]) == expected_batches >= 2
    assert v["brief"]["run_notes"]["batches"] == expected_batches
    assert v["brief"]["demand"]["relevant_postings"] == n == sum(b["n"] for b in v["batch_results"])


def test_dispatch_batches_sends_bounded_batches(settings):
    postings = [{"id": str(i)} for i in range(450)]
    sends = make_dispatch_batches(get_settings())({"relevant_postings": postings,
                                                  "currency_info": {"target": "INR", "native": "INR"}})
    assert [len(s.arg["postings"]) for s in sends] == [200, 200, 50]
    assert all(s.node == "analyze_batch" for s in sends)


def test_broadening_respects_title_cap(mock_provider, monkeypatch):
    """Regression: live run failed when broadening pushed alternative_titles past the schema limit."""
    from agent.schemas import MAX_ALT_TITLES, BroadenProposal
    monkeypatch.setenv("TARGET_POSTINGS", "500")
    mock_provider(per_query=5)
    many = [f"{x} Analyst" for x in ["Insights", "Analytics", "MIS", "Marketing Data", "Operations Data",
                                      "Sales Data", "Finance Data", "Reporting Data", "Dashboard", "Quantitative"]]
    llm = ScriptedLLM(responses={
        "SearchPlan": [SearchPlan(primary_title="Data Analyst",
                                  alternative_titles=["BI Analyst", "Reporting Analyst", "Junior Data Analyst",
                                                      "Business Data Analyst", "Product Data Analyst"],
                                  location="Bangalore", country="in")],
        "BroadenProposal": [BroadenProposal(additional_titles=many[:5]), BroadenProposal(additional_titles=many[5:])],
    })
    out = _run_clear(llm)
    assert out["status"] == "complete", out.get("error")
    titles = out["values"]["search_plan"]["alternative_titles"]
    assert len(titles) == MAX_ALT_TITLES and len(set(t.lower() for t in titles)) == len(titles)
    assert out["values"]["broaden_retries"] == 2
    assert any("title cap" in e for e in out["values"]["run_log"])


def test_brief_discloses_scope_and_seniority_broadening(mock_provider, monkeypatch):
    """QA fix: widening location or relaxing seniority must be stated in the brief's limitations."""
    from agent.schemas import BroadenProposal
    monkeypatch.setenv("TARGET_POSTINGS", "500")
    mock_provider(per_query=5)
    llm = ScriptedLLM(responses={
        "SearchPlan": [SearchPlan(primary_title="Data Analyst", location="Bangalore", country="in",
                                  geographic_scope="city", seniority_filter="Junior")],
        "BroadenProposal": [BroadenProposal(), BroadenProposal(broader_location="Karnataka")],
    })
    out = _run_clear(llm)
    lim = " ".join(out["values"]["brief"]["run_notes"]["limitations"])
    assert "widened from 'Bangalore' to 'Karnataka'" in lim
    assert "'Junior' seniority filter was relaxed" in lim
    assert "broadened 2 time(s)" in lim


def test_llm_interpretation_never_exceeds_underlying_confidence():
    """QA fix: a salary interpretation built on Low-confidence pay data must be Low."""
    from agent.nodes import _interpretation_confidence
    d, c = {"confidence": "Medium"}, {"confidence": "Low"}
    skills = [{"confidence": "Low"}]
    assert _interpretation_confidence("Limited Salary Disclosures: only 2 salaries", d, c, skills) == "Low"
    assert _interpretation_confidence("Employer Distribution across 38 employers", d, c, skills) == "Medium"
    assert _interpretation_confidence("Core Skill Demand: SQL leads", d, c, skills) == "Low"
    assert _interpretation_confidence("Hiring is spread out", {"confidence": "High"}, c, skills) == "Medium"


def test_architecture_dot_renders_all_nodes():
    s = ScoutSession(graph=build_graph(checkpointer=MemorySaver()))
    dot = s.dot()
    assert dot.startswith("digraph") and '"clarify"' in dot and "style=dashed" in dot
    assert dot.count("->") == len(s.graph.get_graph().edges)
