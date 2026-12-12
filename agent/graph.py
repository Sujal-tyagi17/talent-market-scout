"""LangGraph StateGraph assembly.

    START -> intake -> assess_clarity -?-> clarify (interrupt) -> assess_clarity
                                     \\-> plan_search -> approve_plan (interrupt) -?-> fetch_jobs
    fetch_jobs -> dedupe_filter -> check_results -?-> broaden_search -> fetch_jobs   (max 2 retries)
                                               \\-> prepare_analysis =Send=> analyze_batch x N -> merge_analysis
    merge_analysis -> generate_brief -> END
    any fatal path -> abort -> END
"""
from __future__ import annotations

import uuid
from typing import Any, Iterator, Optional

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from agent.nodes import make_nodes
from agent.routing import (
    make_dispatch_batches, route_after_approval, route_after_intake, route_clarity, route_sufficiency,
)
from agent.state import AgentState
from config.settings import Settings, get_settings
from services.llm import LLMProvider


def build_graph(llm: Optional[LLMProvider] = None, settings: Optional[Settings] = None,
                checkpointer: Any = None):
    settings = settings or get_settings()
    if llm is None:
        llm = LLMProvider(settings)
    n = make_nodes(llm, settings)

    g = StateGraph(AgentState)
    for name, fn in n.items():
        g.add_node(name, fn)

    g.add_edge(START, "intake")
    g.add_conditional_edges("intake", route_after_intake, ["assess_clarity", "abort"])
    g.add_conditional_edges("assess_clarity", route_clarity, ["clarify", "plan_search"])
    g.add_edge("clarify", "assess_clarity")
    g.add_edge("plan_search", "approve_plan")
    g.add_conditional_edges("approve_plan", route_after_approval, ["fetch_jobs", "approve_plan", "abort"])
    g.add_edge("fetch_jobs", "dedupe_filter")
    g.add_edge("dedupe_filter", "check_results")
    g.add_conditional_edges("check_results", route_sufficiency,
                            ["broaden_search", "prepare_analysis", "abort"])
    g.add_edge("broaden_search", "fetch_jobs")
    g.add_conditional_edges("prepare_analysis", make_dispatch_batches(settings), ["analyze_batch"])
    g.add_edge("analyze_batch", "merge_analysis")
    g.add_edge("merge_analysis", "generate_brief")
    g.add_conditional_edges("generate_brief", lambda s: "abort" if s.get("fatal_error") else END,
                            ["abort", END])
    g.add_edge("abort", END)

    return g.compile(checkpointer=checkpointer if checkpointer is not None else MemorySaver())


class ScoutSession:
    """Thin driver used by the UI, the sample runner and tests.

    Holds one compiled graph (and therefore one MemorySaver). Each analysis gets
    its own thread_id; resuming always uses the same thread_id so LangGraph
    continues from the checkpoint at the interrupted node.
    """

    def __init__(self, graph=None, **kwargs):
        self.graph = graph or build_graph(**kwargs)

    @staticmethod
    def new_thread_id() -> str:
        return f"scout-{uuid.uuid4().hex[:12]}"

    def config(self, thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}

    def start(self, thread_id: str, request: dict, data_source: str = "adzuna_live") -> dict:
        state = {"thread_id": thread_id, "original_request": request, "data_source": data_source}
        return self._run(state, thread_id)

    def resume(self, thread_id: str, value: Any) -> dict:
        return self._run(Command(resume=value), thread_id)

    def stream(self, thread_id: str, payload: Any) -> Iterator[dict]:
        """Yield per-node updates (for live progress in the UI)."""
        yield from self.graph.stream(payload, self.config(thread_id), stream_mode="updates")

    def _run(self, payload: Any, thread_id: str) -> dict:
        self.graph.invoke(payload, self.config(thread_id))
        return self.status(thread_id)

    def status(self, thread_id: str) -> dict:
        snap = self.graph.get_state(self.config(thread_id))
        values = snap.values or {}
        if snap.interrupts:
            intr = snap.interrupts[0]
            return {"status": "interrupted", "interrupt": intr.value, "next": list(snap.next), "values": values}
        if values.get("brief"):
            return {"status": "complete", "values": values}
        if values.get("fatal_error"):
            return {"status": "error", "error": values["fatal_error"], "values": values}
        return {"status": "running" if snap.next else "idle", "next": list(snap.next), "values": values}

    def mermaid(self) -> str:
        return self.graph.get_graph().draw_mermaid()

    def dot(self) -> str:
        """Graphviz DOT of the compiled graph; conditional edges are dashed."""
        g = self.graph.get_graph()
        hitl = {"clarify", "approve_plan"}
        lines = ['digraph G {', 'bgcolor="transparent"; rankdir=TB; nodesep=0.3; ranksep=0.3; size="7,9";',
                 'node [shape=box style="rounded,filled" fillcolor="#1c1b2e" color="#7C6CF2" '
                 'fontcolor="#EDEDEF" fontname="Helvetica" fontsize=11];',
                 'edge [color="#8A8A93" fontname="Helvetica" fontsize=9];']
        for node in g.nodes:
            if node in ("__start__", "__end__"):
                label = "START" if node == "__start__" else "END"
                lines.append(f'"{node}" [label="{label}" shape=ellipse fillcolor="#2a2a33" color="#5B5B66"];')
            elif node in hitl:
                lines.append(f'"{node}" [label="{node}\\n(interrupt)" fillcolor="#2d2450" penwidth=2];')
            else:
                lines.append(f'"{node}";')
        for e in g.edges:
            style = ' [style=dashed]' if e.conditional else ''
            lines.append(f'"{e.source}" -> "{e.target}"{style};')
        lines.append('}')
        return "\n".join(lines)
