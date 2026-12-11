"""Human-in-the-loop: real interrupt() pauses and Command(resume=...) on the same thread."""
from langgraph.checkpoint.memory import MemorySaver

from agent.graph import ScoutSession, build_graph
from agent.schemas import ClarityAssessment, RequestRefinement
from tests.conftest import AMBIGUOUS_REQUEST, CLEAR_REQUEST, ScriptedLLM


def _session(llm=None):
    return ScoutSession(graph=build_graph(llm=llm, checkpointer=MemorySaver()))


def test_ambiguous_request_triggers_real_interrupt(mock_provider):
    mock_provider()
    s = _session()
    tid = s.new_thread_id()
    out = s.start(tid, AMBIGUOUS_REQUEST)
    assert out["status"] == "interrupted"
    assert out["interrupt"]["type"] == "clarification"
    assert 1 <= len(out["interrupt"]["questions"]) <= 3
    assert any("engineer" in q.lower() for q in out["interrupt"]["questions"])
    snap = s.graph.get_state(s.config(tid))
    assert snap.next == ("clarify",)  # paused INSIDE the clarify node
    assert snap.interrupts, "LangGraph interrupt must be recorded in the checkpoint"


def test_resume_continues_same_thread_without_restart(mock_provider):
    mock_provider()
    s = _session()
    tid = s.new_thread_id()
    q = s.start(tid, AMBIGUOUS_REQUEST)["interrupt"]["questions"]
    out = s.resume(tid, {q[0]: "Civil", q[1]: "Houston"})
    assert out["status"] == "interrupted" and out["interrupt"]["type"] == "plan_approval"
    v = out["values"]
    assert v["thread_id"] == tid
    assert v["request"]["role"] == "Civil Engineer"
    assert "Houston" in v["request"]["location"]
    assert v["clarification_round"] == 1
    # intake ran exactly once: the graph was not restarted on resume
    assert sum(1 for e in v["run_log"] if e.startswith("intake:")) == 1
    done = s.resume(tid, {"action": "approve"})
    assert done["status"] == "complete"
    assert done["values"]["brief"]["run_notes"]["clarification_answers"]


def test_other_thread_is_isolated(mock_provider):
    mock_provider()
    s = _session()
    a = s.new_thread_id()
    s.start(a, AMBIGUOUS_REQUEST)
    assert s.status("scout-unknown")["status"] == "idle"
    assert s.status(a)["status"] == "interrupted"


def test_vague_answers_hit_round_limit_and_document_assumptions(mock_provider):
    mock_provider()
    s = _session()
    tid = s.new_thread_id()
    out = s.start(tid, AMBIGUOUS_REQUEST)
    for _ in range(2):  # MAX_CLARIFICATION_ROUNDS default = 2
        assert out["interrupt"]["type"] == "clarification"
        out = s.resume(tid, {q: "not sure" for q in out["interrupt"]["questions"]})
    assert out["interrupt"]["type"] == "plan_approval"
    assumptions = out["values"]["assumptions"]
    assert any("still ambiguous" in a for a in assumptions)
    assert out["values"]["request"]["role"] == "Engineer"  # no invented discipline


def test_clear_request_skips_clarification(mock_provider):
    mock_provider()
    s = _session()
    out = s.start(s.new_thread_id(), CLEAR_REQUEST)
    assert out["interrupt"]["type"] == "plan_approval"
    assert not out["values"].get("clarification_answers")


def test_llm_driven_clarification(mock_provider):
    mock_provider()
    llm = ScriptedLLM(responses={
        "ClarityAssessment": [
            ClarityAssessment(is_clear=False, ambiguity_reasons=["generic"], questions=["Which discipline?"]),
            ClarityAssessment(is_clear=True),
        ],
        "RequestRefinement": [RequestRefinement(role="Software Engineer", location="Austin, Texas")],
    })
    s = _session(llm)
    tid = s.new_thread_id()
    out = s.start(tid, AMBIGUOUS_REQUEST)
    assert out["interrupt"]["questions"] == ["Which discipline?"]
    out = s.resume(tid, {"Which discipline?": "Software, in Austin"})
    assert out["values"]["request"]["role"] == "Software Engineer"
    assert llm.calls[:3] == ["ClarityAssessment", "RequestRefinement", "ClarityAssessment"]


# ---------------------------------------------------------------- plan approval (HITL #2)
def test_plan_edit_is_validated_and_applied(mock_provider):
    prov = mock_provider()
    s = _session()
    tid = s.new_thread_id()
    s.start(tid, CLEAR_REQUEST)
    out = s.resume(tid, {"action": "edit", "plan": {"alternative_titles": ["BI Analyst"], "max_days_old": 14}})
    assert out["status"] == "complete"
    plan = out["values"]["brief"]["run_notes"]["search_plan"]
    assert plan["max_days_old"] >= 14 and out["values"]["brief"]["run_notes"]["plan_edited_by_user"] is True
    assert {c["what"] for c in prov.calls} >= {"Data Analyst", "BI Analyst"}


def test_invalid_plan_edit_reasks(mock_provider):
    mock_provider()
    s = _session()
    tid = s.new_thread_id()
    s.start(tid, CLEAR_REQUEST)
    out = s.resume(tid, {"action": "edit", "plan": {"country": "xx"}})
    assert out["status"] == "interrupted" and out["interrupt"]["type"] == "plan_approval"
    assert "not supported" in out["interrupt"]["error"]
    out = s.resume(tid, {"action": "approve"})
    assert out["status"] == "complete"


def test_cancel_at_plan_approval(mock_provider):
    mock_provider()
    s = _session()
    tid = s.new_thread_id()
    s.start(tid, CLEAR_REQUEST)
    out = s.resume(tid, {"action": "cancel"})
    assert out["status"] == "error" and "cancelled" in out["error"]
