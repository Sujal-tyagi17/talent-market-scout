from __future__ import annotations

import operator
from typing import Annotated, Any, Optional, TypedDict


class AgentState(TypedDict, total=False):
    thread_id: str

    # request
    original_request: dict[str, Any]
    request: dict[str, Any]
    input_errors: list[str]

    # clarification (HITL #1)
    clarity: dict[str, Any]
    clarification_round: int
    clarification_questions: list[str]
    clarification_answers: dict[str, str]
    assumptions: list[str]

    # planning (HITL #2)
    search_plan: dict[str, Any]
    plan_approved: bool
    plan_edited: bool
    plan_error: Optional[str]

    # retrieval
    raw_postings: list[dict[str, Any]]
    relevant_postings: list[dict[str, Any]]
    executed_queries: list[str]
    fetch_attempts: int
    broaden_retries: int
    sufficiency: str  # "sufficient" | "insufficient" | "exhausted" | "no_data" | "error"
    fatal_error: Optional[str]

    # analysis
    currency_info: dict[str, Any]
    batch_results: Annotated[list[dict[str, Any]], operator.add]
    analysis: dict[str, Any]
    brief: dict[str, Any]

    # notes
    run_log: Annotated[list[str], operator.add]
    llm_fallbacks: Annotated[list[str], operator.add]
    api_errors: Annotated[list[str], operator.add]
    data_source: str


class BatchInput(TypedDict):
    """Payload sent to each parallel analyze_batch worker via Send()."""

    batch_id: int
    postings: list[dict[str, Any]]
    target_currency: Optional[str]
    native_currency: Optional[str]
