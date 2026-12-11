"""Conditional-edge functions. Pure functions of state, so they are unit-testable."""
from __future__ import annotations

from langgraph.types import Send

from agent.state import AgentState
from config.settings import Settings


def route_after_intake(state: AgentState) -> str:
    return "abort" if state.get("fatal_error") else "assess_clarity"


def route_clarity(state: AgentState) -> str:
    """Decision 1: is the hiring request clear?"""
    return "plan_search" if (state.get("clarity") or {}).get("is_clear") else "clarify"


def route_after_approval(state: AgentState) -> str:
    if state.get("fatal_error"):
        return "abort"
    return "fetch_jobs" if state.get("plan_approved") else "approve_plan"


def route_sufficiency(state: AgentState) -> str:
    """Decision 2: are enough relevant postings available?"""
    status = state.get("sufficiency")
    if status == "insufficient":
        return "broaden_search"
    if status in ("sufficient", "exhausted"):
        return "prepare_analysis"
    return "abort"  # error | no_data


def make_dispatch_batches(settings: Settings):
    def dispatch_batches(state: AgentState) -> list[Send]:
        """Fan out: one Send per batch of <= BATCH_SIZE postings (parallel workers)."""
        postings = state["relevant_postings"]
        size = settings.batch_size
        info = state["currency_info"]
        return [
            Send("analyze_batch", {
                "batch_id": i // size,
                "postings": postings[i:i + size],
                "target_currency": info["target"],
                "native_currency": info["native"],
            })
            for i in range(0, len(postings), size)
        ]

    return dispatch_batches
