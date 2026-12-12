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
from ui.dashboard import download_buttons, render_brief, render_overview, render_postings, render_run_details
from ui.styles import CSS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

st.set_page_config(page_title="Talent Market Scout", page_icon="◆", layout="wide")
st.markdown(CSS, unsafe_allow_html=True)

NODE_LABELS = {
    "intake": "Checked your request", "assess_clarity": "Checked whether the request is specific enough",
    "clarify": "Applied your answers", "plan_search": "Drafted a search plan",
    "approve_plan": "Plan approved", "fetch_jobs": "Searched Adzuna for live postings",
    "dedupe_filter": "Removed duplicates and unrelated jobs", "check_results": "Checked there is enough data",
    "broaden_search": "Widened the search", "prepare_analysis": "Prepared the analysis",
    "analyze_batch": "Analysed a batch of postings", "merge_analysis": "Combined the results",
    "generate_brief": "Wrote and validated the brief", "abort": "Stopped",
}
EXAMPLES = [
    ({"role": "Data Analyst", "location": "Bangalore, India", "seniority": "Entry-level / Junior", "currency": "INR"},
     "Clear request: goes straight to the plan"),
    ({"role": "Engineer", "location": "Texas, USA"}, "Vague request: the agent asks questions first"),
    ({"role": "Senior Python Developer", "location": "London, UK", "currency": "GBP"}, "Senior role in the UK"),
    ({"role": "Junior Product Manager", "location": "Singapore", "currency": "SGD"}, "Entry-level role in Singapore"),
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
ss.setdefault("current_request", None)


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
                    st.markdown(f"✓ **{NODE_LABELS.get(node, node)}**  \n"
                                f"<span class='ts-mono'>{ui.esc(detail)}</span>", unsafe_allow_html=True)
        except Exception as exc:  # surface, never swallow
            logging.exception("Graph execution failed")
            status.update(label="Agent run failed", state="error")
            ss.result = {"status": "error", "error": f"{type(exc).__name__}: {exc}",
                         "values": session.status(tid).get("values", {})}
            return
        ss.result = session.status(tid)
        state = {"interrupted": "complete", "complete": "complete", "error": "error"}.get(ss.result["status"], "complete")
        status.update(label={"interrupted": "Waiting for your input", "complete": "Brief ready",
                             "error": "Stopped"}.get(ss.result["status"], "Done"),
                      state=state, expanded=False)
    st.rerun()


def start(request: dict):
    ss.thread_id = session.new_thread_id()
    ss.skipped_clarify = True
    ss.current_request = request
    run_graph({"thread_id": ss.thread_id, "original_request": request, "data_source": "adzuna_live"},
              "Reading your request")


def resume(value, label="Resuming agent"):
    run_graph(Command(resume=value), label)


def reset():
    ss.thread_id, ss.result, ss.current_request = None, None, None
    for k in list(ss.keys()):
        if k.startswith(("f_", "q_", "p_")):
            del ss[k]


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("**Talent Market Scout**")
    st.caption("Talent market briefs from real job postings.")
    if st.button("＋ New analysis", width="stretch", type="primary" if ss.thread_id else "secondary"):
        reset()
        st.rerun()
    if ss.current_request:
        ui.section("Current request")
        latest = session.status(ss.thread_id).get("values", {}).get("request") if ss.thread_id else None
        req = latest or ss.current_request  # reflects clarification answers once applied
        st.markdown(f"**{ui.esc(req['role'])}**  \n{ui.esc(req['location'])}"
                    + (f"  \n{ui.esc(req['seniority'])}" if req.get("seniority") else ""))
        st.caption(f"Thread {ss.thread_id}")
    ui.section("How it works")
    st.markdown('<div class="ts-howto">1. Describe the hire<br>2. Answer questions if it is vague<br>'
                '3. Approve the search plan<br>4. The agent searches live postings<br>'
                '5. Read the brief and download it</div>', unsafe_allow_html=True)
    ui.section("Setup")
    from services.llm import LLMProvider  # local import keeps startup light
    names = LLMProvider(settings).model_names
    st.caption(("✅ Adzuna connected" if settings.has_adzuna else "⚠️ Adzuna keys missing") + "  \n" +
               (("✅ " + ", ".join(n.split(":", 1)[1] for n in names)) if names else "⚠️ No LLM key: rule-based mode"))


# ---------------------------------------------------------------- pages
def fill_example(ex: dict):
    """Button callback: runs before the form is drawn, so it may set the form's widget values."""
    for k in ("role", "location", "seniority", "currency"):
        ss[f"f_{k}"] = ex.get(k, "")
    ss["f_employment"], ss["f_mode"], ss["f_extra"] = "", "Any", ""


def page_home():
    ui.stepper(0)
    st.markdown('<div class="ts-hero">Know the market before you post the job.</div>', unsafe_allow_html=True)
    st.markdown('<div class="ts-sub">Describe a hire. The agent asks when it is unsure, lets you approve its '
                'search plan, pulls live postings from Adzuna, and returns demand, pay, skills and a hiring '
                'outlook, each with a confidence label.</div>', unsafe_allow_html=True)
    if not settings.has_adzuna:
        ui.banner("ADZUNA_APP_ID / ADZUNA_APP_KEY are not set. The agent will stop at the fetch step with a "
                  "clear error instead of inventing data. Add them to .env and restart.")

    with st.form("request"):
        c1, c2 = st.columns(2)
        role = c1.text_input("Job role *", key="f_role", placeholder="e.g. Data Analyst")
        location = c2.text_input("Location *", key="f_location", placeholder="e.g. Bangalore, India")
        with st.expander("More options (seniority, currency, work mode…)"):
            c3, c4 = st.columns(2)
            seniority = c3.text_input("Seniority", key="f_seniority", placeholder="e.g. Junior")
            currency = c4.text_input("Currency", key="f_currency", placeholder="e.g. INR", max_chars=3)
            c5, c6 = st.columns(2)
            employment = c5.text_input("Employment type", key="f_employment", placeholder="e.g. Full-time")
            mode = c6.selectbox("Work mode", ["Any", "Remote", "Hybrid", "On-site"], key="f_mode")
            extra = st.text_area("Additional requirements", key="f_extra", height=70,
                                 placeholder="Must-have skills, industry, etc.")
        submitted = st.form_submit_button("Analyze market", type="primary")

    ui.section("Or try an example")
    cols = st.columns(2)
    for i, (ex, hint) in enumerate(EXAMPLES):
        with cols[i % 2].container(border=True):
            st.markdown(f'<div class="ts-ex-title">{ui.esc(ex["role"])} · {ui.esc(ex["location"])}</div>'
                        f'<div class="ts-ex-hint">{ui.esc(hint)}</div>', unsafe_allow_html=True)
            st.button("Use this example", key=f"ex_{i}", width="stretch", on_click=fill_example, args=(ex,))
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
        ui.kpi("Primary title", plan["primary_title"], small=len(plan["primary_title"]) > 14)
    with cols[1]:
        loc = plan["location"] or "Whole country"
        ui.kpi("Location", loc, f"{plan['country'].upper()} · {plan['geographic_scope']}", small=len(loc) > 14)
    with cols[2]:
        ui.kpi("Target postings", str(plan["target_postings"]), f"last {plan['max_days_old']} days")
    with cols[3]:
        ui.kpi("Seniority filter", plan.get("seniority_filter") or "None", small=True, foot=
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
            emp = e5.selectbox("Employment type", emp_opts, index=emp_opts.index(plan.get("employment_type_filter") or ""),
                               format_func=lambda o: {"": "Any", "full_time": "Full-time", "part_time": "Part-time",
                                                      "contract": "Contract", "permanent": "Permanent"}[o])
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
    postings = values.get("relevant_postings", [])
    head, actions = st.columns([5, 1.3])
    with head:
        ui.result_header(brief["role"], brief["location"], brief["run_notes"]["data_source"] == "adzuna_live",
                         brief["hiring_outlook"]["label"])
    with actions:
        st.write("")
        with st.popover("Download", width="stretch"):
            download_buttons(brief, postings, "hdr")
    tabs = st.tabs(["Overview", "Full brief", f"Postings ({len(postings)})", "How it ran"])
    with tabs[0]:
        render_overview(brief)
    with tabs[1]:
        render_brief(brief, postings)
    with tabs[2]:
        render_postings(postings, len(values.get("raw_postings", [])))
    with tabs[3]:
        render_run_details(brief, session.dot(), session.mermaid())


def page_error(result: dict):
    ui.stepper(3)
    ui.banner(f"The agent stopped: {result.get('error')}")
    st.markdown("No report was produced, and no data was invented to fill the gap.")
    log = (result.get("values") or {}).get("run_log", [])
    if log:
        with st.expander("Execution log", expanded=True):
            st.markdown("\n".join(f"{i + 1}. `{e.replace('`', chr(39))}`" for i, e in enumerate(log)))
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
