"""Streamlit front end for the Talent Market Scout LangGraph agent.

The compiled graph (and its MemorySaver checkpointer) is cached per process with
st.cache_resource, and the active thread_id lives in st.session_state, so
Streamlit reruns never lose the paused graph. Clarification and plan approval
are LangGraph interrupt()s; the UI only renders their payloads and resumes with
Command(resume=...) on the same thread.
"""
from __future__ import annotations

import logging

import streamlit as st
from langgraph.types import Command

from agent.graph import ScoutSession
from config.settings import get_settings
from tools.adzuna import COUNTRY_CURRENCY
from ui import components as ui
from ui.dashboard import render_brief, render_dashboard, render_postings
from ui.styles import CSS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

st.set_page_config(page_title="Joveo Talent Market Scout", page_icon="◆", layout="wide")
st.markdown(CSS, unsafe_allow_html=True)

NODE_LABELS = {
    "intake": "Validated hiring request", "assess_clarity": "Assessed request clarity",
    "clarify": "Applied clarification answers", "plan_search": "Drafted search plan",
    "approve_plan": "Plan approval", "fetch_jobs": "Called search_jobs tool (Adzuna)",
    "dedupe_filter": "Deduplicated and filtered postings", "check_results": "Checked sample sufficiency",
    "broaden_search": "Broadened search", "prepare_analysis": "Split postings into batches",
    "analyze_batch": "Analysed a batch", "merge_analysis": "Merged batch results",
    "generate_brief": "Generated validated brief", "abort": "Stopped",
}
EXAMPLES = [
    {"role": "Data Analyst", "location": "Bangalore, India", "seniority": "Entry-level / Junior", "currency": "INR"},
    {"role": "Engineer", "location": "Texas, USA"},
    {"role": "Senior Python Developer", "location": "London, UK", "currency": "GBP"},
    {"role": "Junior Product Manager", "location": "Singapore", "currency": "SGD"},
]


@st.cache_resource(show_spinner=False)
def get_session() -> ScoutSession:
    return ScoutSession()


session = get_session()
settings = get_settings()
ss = st.session_state
ss.setdefault("thread_id", None)
ss.setdefault("result", None)
ss.setdefault("skipped_clarify", True)


# ---------------------------------------------------------------- execution helpers
def run_graph(payload, label: str):
    tid = ss.thread_id
    with st.status(label, expanded=True) as status:
        try:
            for update in session.stream(tid, payload):
                for node, val in update.items():
                    if node == "__interrupt__":
                        continue
                    detail = ""
                    if isinstance(val, dict) and val.get("run_log"):
                        detail = val["run_log"][-1].split(": ", 1)[-1]
                    st.write(f"**{NODE_LABELS.get(node, node)}** · {detail}")
        except Exception as exc:  # surface, never swallow
            logging.exception("Graph execution failed")
            status.update(label="Agent run failed", state="error")
            ss.result = {"status": "error", "error": f"{type(exc).__name__}: {exc}",
                         "values": session.status(tid).get("values", {})}
            return
        ss.result = session.status(tid)
        state = {"interrupted": "complete", "complete": "complete", "error": "error"}.get(ss.result["status"], "complete")
        status.update(label="Waiting for your input" if ss.result["status"] == "interrupted" else "Done",
                      state=state, expanded=False)
    st.rerun()


def start(request: dict):
    ss.thread_id = session.new_thread_id()
    ss.skipped_clarify = True
    run_graph({"thread_id": ss.thread_id, "original_request": request, "data_source": "adzuna_live"},
              "Running agent")


def resume(value, label="Resuming agent"):
    run_graph(Command(resume=value), label)


def reset():
    ss.thread_id, ss.result = None, None
    for k in list(ss.keys()):
        if k.startswith(("f_", "q_", "p_")):
            del ss[k]


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("**Talent Market Scout**")
    st.caption("Evidence-backed talent market briefs from real job postings.")
    st.markdown("**Configuration**")
    st.markdown(("✅" if settings.has_adzuna else "⚠️") + " Adzuna API " +
                ("configured" if settings.has_adzuna else "keys missing"))
    from services.llm import LLMProvider  # local import keeps startup light
    names = LLMProvider(settings).model_names
    st.markdown(("✅ LLM: " + ", ".join(names)) if names else "⚠️ No LLM key: rule-based fallbacks")
    if ss.thread_id:
        st.markdown("**Active thread**")
        st.code(ss.thread_id, language=None)
    if st.button("New analysis", width="stretch"):
        reset()
        st.rerun()
    with st.expander("Agent graph"):
        st.caption("Rendered from the compiled LangGraph.")
        st.code(session.mermaid(), language="text")


# ---------------------------------------------------------------- pages
def page_home():
    ui.stepper(0)
    st.markdown('<div class="ts-hero">Know the market before you post the job.</div>', unsafe_allow_html=True)
    st.markdown('<div class="ts-sub">Describe a hire. The agent asks when it is unsure, lets you approve its '
                'search plan, pulls live postings from Adzuna, and returns demand, pay, skills and a hiring '
                'outlook, each with a confidence label.</div>', unsafe_allow_html=True)
    if not settings.has_adzuna:
        ui.banner("ADZUNA_APP_ID / ADZUNA_APP_KEY are not set. The agent will stop at the fetch step with a "
                  "clear error instead of inventing data. Add them to .env and restart.")

    ui.section("Try an example")
    cols = st.columns(len(EXAMPLES))
    for col, ex in zip(cols, EXAMPLES):
        if col.button(f"{ex['role']} · {ex['location']}", width="stretch"):
            for k in ("role", "location", "seniority", "currency"):
                ss[f"f_{k}"] = ex.get(k, "")
            ss["f_employment"], ss["f_mode"], ss["f_extra"] = "", "Any", ""
            st.rerun()

    with st.form("request"):
        c1, c2 = st.columns(2)
        role = c1.text_input("Job role *", key="f_role", placeholder="e.g. Data Analyst")
        location = c2.text_input("Location *", key="f_location", placeholder="e.g. Bangalore, India")
        c3, c4, c5, c6 = st.columns(4)
        seniority = c3.text_input("Seniority", key="f_seniority", placeholder="e.g. Junior")
        employment = c4.text_input("Employment type", key="f_employment", placeholder="e.g. Full-time")
        mode = c5.selectbox("Work mode", ["Any", "Remote", "Hybrid", "On-site"], key="f_mode")
        currency = c6.text_input("Currency", key="f_currency", placeholder="e.g. INR", max_chars=3)
        extra = st.text_area("Additional requirements", key="f_extra", height=70,
                             placeholder="Optional: must-have skills, industry, etc.")
        submitted = st.form_submit_button("Analyze market", type="primary")
    if submitted:
        if len(role.strip()) < 2 or len(location.strip()) < 2:
            st.error("Job role and location are required.")
            return
        start({"role": role, "location": location, "seniority": seniority or None,
               "employment_type": employment or None, "work_mode": None if mode == "Any" else mode,
               "currency": currency or None, "additional_requirements": extra or None})


def page_clarify(intr: dict):
    ss.skipped_clarify = False
    ui.stepper(1)
    st.markdown("### The agent needs a little more detail")
    st.markdown("**Your request** " + " ".join(ui.chip(f"{k}: {v}") for k, v in intr["original_request"].items() if v),
                unsafe_allow_html=True)
    if intr.get("round", 1) > 1:
        st.caption(f"Clarification round {intr['round']}. The graph is paused at the same checkpoint.")
    with st.form("clarify"):
        answers = {}
        for i, q in enumerate(intr["questions"]):
            ui.agent_says(q)
            answers[q] = st.text_input("Your answer", key=f"q_{intr.get('round', 1)}_{i}", label_visibility="collapsed")
        ok = st.form_submit_button("Submit answers and resume", type="primary")
    st.caption(f"Paused with LangGraph interrupt() on thread {ss.thread_id}. Submitting resumes the same thread "
               "with Command(resume=...).")
    if ok:
        resume(answers, "Resuming from clarification")


def page_plan(intr: dict):
    ui.stepper(2, skipped={1} if ss.skipped_clarify else set())
    plan = intr["plan"]
    st.markdown("### Review the search plan")
    if intr.get("error"):
        st.error(intr["error"])
    st.caption(plan.get("rationale") or "")
    cols = st.columns(4)
    with cols[0]:
        ui.kpi("Primary title", plan["primary_title"])
    with cols[1]:
        ui.kpi("Location", plan["location"] or "Whole country", f"{plan['country'].upper()} · {plan['geographic_scope']}")
    with cols[2]:
        ui.kpi("Target postings", str(plan["target_postings"]), f"last {plan['max_days_old']} days")
    with cols[3]:
        ui.kpi("Filters", plan.get("seniority_filter") or "No seniority filter",
               plan.get("employment_type_filter") or plan.get("work_mode_filter") or "")
    ui.section("Title variants and keywords")
    st.markdown(" ".join(ui.chip(t) for t in [plan["primary_title"]] + plan["alternative_titles"]), unsafe_allow_html=True)
    if plan.get("keywords"):
        st.markdown(" ".join(ui.chip(k) for k in plan["keywords"]), unsafe_allow_html=True)

    c1, c2 = st.columns([1, 1])
    if c1.button("Approve and search", type="primary", width="stretch"):
        resume({"action": "approve"}, "Fetching real postings and analysing")
    if c2.button("Cancel analysis", width="stretch"):
        resume({"action": "cancel"})

    with st.expander("Edit plan"):
        with st.form("edit_plan"):
            primary = st.text_input("Primary title", plan["primary_title"])
            alts = st.text_area("Alternative titles (one per line)", "\n".join(plan["alternative_titles"]))
            e1, e2, e3 = st.columns(3)
            location = e1.text_input("Location ('where', blank = whole country)", plan["location"])
            countries = sorted(COUNTRY_CURRENCY)
            country = e2.selectbox("Country", countries, index=countries.index(plan["country"]) if plan["country"] in countries else 0)
            days = e3.number_input("Max days old", 1, 365, int(plan["max_days_old"]))
            e4, e5 = st.columns(2)
            seniority = e4.text_input("Seniority filter (blank = none)", plan.get("seniority_filter") or "")
            emp_opts = ["", "full_time", "part_time", "contract", "permanent"]
            emp = e5.selectbox("Employment type", emp_opts, index=emp_opts.index(plan.get("employment_type_filter") or ""))
            keywords = st.text_input("Keywords (comma separated)", ", ".join(plan.get("keywords", [])))
            if st.form_submit_button("Approve with edits", type="primary"):
                resume({"action": "edit", "plan": {
                    "primary_title": primary,
                    "alternative_titles": [t.strip() for t in alts.splitlines() if t.strip()],
                    "location": location, "country": country, "max_days_old": int(days),
                    "seniority_filter": seniority or None, "employment_type_filter": emp or None,
                    "keywords": [k.strip() for k in keywords.split(",") if k.strip()],
                }}, "Fetching real postings with your edited plan")


def page_done(values: dict):
    ui.stepper(4, skipped={1} if ss.skipped_clarify else set())
    brief = values["brief"]
    tabs = st.tabs(["Market dashboard", "Market brief", "Postings", "Architecture"])
    with tabs[0]:
        render_dashboard(brief)
    with tabs[1]:
        render_brief(brief, values.get("relevant_postings", []))
    with tabs[2]:
        st.caption(f"{len(values.get('relevant_postings', []))} relevant postings (deduplicated) of "
                   f"{len(values.get('raw_postings', []))} retrieved. Each links to the original advert.")
        render_postings(values.get("relevant_postings", []))
    with tabs[3]:
        st.caption("Rendered from the compiled StateGraph. Dashed edges are conditional routes; "
                   "highlighted nodes pause with interrupt().")
        st.graphviz_chart(session.dot())
        with st.expander("Mermaid source"):
            st.code(session.mermaid(), language="text")


def page_error(result: dict):
    ui.stepper(3)
    ui.banner(f"The agent stopped: {result.get('error')}")
    st.markdown("No report was produced, and no data was invented to fill the gap.")
    log = (result.get("values") or {}).get("run_log", [])
    if log:
        with st.expander("Execution log", expanded=True):
            st.markdown("\n".join(f"{i + 1}. `{ui.esc(e)}`" for i, e in enumerate(log)))
    errs = (result.get("values") or {}).get("api_errors", [])
    if errs:
        st.markdown("**API errors**\n" + "\n".join(f"- {ui.esc(e)}" for e in errs))
    if st.button("Start a new analysis", type="primary"):
        reset()
        st.rerun()


# ---------------------------------------------------------------- router
ui.brand()
result = ss.result
if ss.thread_id and result:
    fresh = session.status(ss.thread_id)  # re-read the checkpoint rather than trusting stale UI state
    if fresh["status"] in ("interrupted", "complete") or (fresh["status"] == "error" and result["status"] != "error"):
        ss.result = result = fresh
if not ss.thread_id or not result:
    page_home()
elif result["status"] == "interrupted":
    intr = result["interrupt"]
    if intr["type"] == "clarification":
        page_clarify(intr)
    else:
        page_plan(intr)
elif result["status"] == "complete":
    page_done(result["values"])
else:
    page_error(result)
