"""Graph nodes.

`make_nodes(llm, settings)` returns the node callables with their dependencies
closed over, so tests can inject a scripted LLM and a mocked jobs provider.

Every LLM-backed node has a rule-based fallback. When it is used, the node
records it in `llm_fallbacks` so the run notes are honest about what produced
each decision. No fallback ever produces market data: data only comes from
the jobs API through the search_jobs tool.

Note on interrupt(): LangGraph re-executes an interrupted node from its first
line on resume. The two HITL nodes (clarify, approve_plan) therefore do nothing
expensive or side-effecting before calling interrupt(); the questions and the
plan are produced by the preceding nodes and read from state.
"""
from __future__ import annotations

import json
import logging
import math
import re
from typing import Any, Optional

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.types import interrupt
from pydantic import ValidationError

from agent import prompts
from agent.schemas import (
    MAX_ALT_TITLES, BriefNarrative, BroadenProposal, ClarityAssessment, Compensation, Demand, HiringOutlook,
    HiringRequest, Insight, MarketBrief, Recommendation, RequestRefinement, RunNotes,
    SearchPlan, Skill, Source,
)
from agent.state import AgentState, BatchInput
from config.settings import Settings
from services.analysis import analyze_batch, fmt_money, merge_batches
from services.llm import LLMError, LLMProvider
from services.skills import normalise_skill_name
from tools.adzuna import COUNTRY_CURRENCY, guess_country
from tools.deduplication import core_tokens, dedupe, filter_relevant, normalize_text
from tools.jobs_tool import search_jobs

logger = logging.getLogger(__name__)

GENERIC_ROLES = {
    "engineer", "developer", "analyst", "manager", "consultant", "designer", "specialist",
    "scientist", "technician", "officer", "programmer", "architect", "administrator",
    "executive", "associate", "coordinator", "assistant", "lead", "tester",
}
ROLE_OPTIONS = {
    "engineer": "Software, Civil, Mechanical, Electrical, Data or another discipline",
    "developer": "Frontend, Backend, Full-stack, Mobile, Python, Java or another stack",
    "analyst": "Data, Business, Financial, Marketing or another type",
    "manager": "Product, Project, Engineering, Sales, Operations or another function",
    "designer": "UI/UX, Product, Graphic or another type",
    "scientist": "Data, Research or a specific scientific field",
}
BROAD_LOCATIONS = {
    "india", "usa", "us", "united states", "america", "uk", "united kingdom", "texas",
    "california", "florida", "new york state", "canada", "australia", "germany", "europe",
}
VAGUE_ANSWERS = {"", "any", "anything", "not sure", "idk", "dont know", "don't know", "no idea",
                 "whatever", "all", "either", "n/a", "na", "none", "skip"}
WHOLE_REGION_ANSWERS = ("entire", "whole", "all of", "statewide", "state-wide", "anywhere", "country-wide")
HEAD_SYNONYMS = [
    {"engineer", "developer", "programmer"},
    {"analyst"},
    {"manager"},
    {"designer"},
    {"scientist"},
]
TITLE_VARIANTS = {
    "data analyst": ["Business Data Analyst", "BI Analyst", "Reporting Analyst", "Data Analytics Analyst"],
    "business analyst": ["Business Systems Analyst", "IT Business Analyst"],
    "software engineer": ["Software Developer", "Software Development Engineer", "Application Developer"],
    "python developer": ["Python Engineer", "Python Software Engineer", "Backend Python Developer"],
    "product manager": ["Product Owner", "Associate Product Manager"],
    "civil engineer": ["Structural Engineer", "Site Engineer", "Civil Design Engineer"],
    "mechanical engineer": ["Mechanical Design Engineer", "Design Engineer"],
    "data scientist": ["Machine Learning Scientist", "Applied Scientist"],
}


def _is_vague(answer: Optional[str]) -> bool:
    return normalize_text(answer or "") in VAGUE_ANSWERS or len((answer or "").strip()) < 2


def _is_broad_location(location: str) -> bool:
    parts = [normalize_text(p) for p in location.split(",") if p.strip()]
    return bool(parts) and all(p in BROAD_LOCATIONS for p in parts)


def _head(title: str) -> Optional[str]:
    toks = [t for t in normalize_text(title).split() if t in core_tokens(title)]
    return toks[-1] if toks else None


def _same_job_family(primary: str, alt: str) -> bool:
    ph, ah = _head(primary), _head(alt)
    if not ph or not ah:
        return False
    return ph == ah or any(ph in g and ah in g for g in HEAD_SYNONYMS)


def _query_key(role: str, location: str, country: str, days: int) -> str:
    return f"{role.strip().lower()}|{(location or '').strip().lower()}|{country.lower()}|{int(days)}"


def make_nodes(llm: Optional[LLMProvider], settings: Settings) -> dict[str, Any]:
    def llm_ok() -> bool:
        return llm is not None and llm.available

    # ------------------------------------------------------------------ 1. intake
    def intake(state: AgentState) -> dict:
        raw = state.get("original_request") or {}
        try:
            req = HiringRequest.model_validate(raw)
        except ValidationError as exc:
            errs = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
            return {"input_errors": errs, "fatal_error": "Invalid hiring request: " + "; ".join(errs),
                    "run_log": ["intake: request failed validation"]}
        return {
            "request": req.model_dump(),
            "input_errors": [],
            "clarification_round": 0,
            "clarification_questions": [],
            "clarification_answers": {},
            "assumptions": [],
            "executed_queries": [],
            "raw_postings": [],
            "relevant_postings": [],
            "fetch_attempts": 0,
            "broaden_retries": 0,
            "plan_edited": False,
            "fatal_error": None,
            "data_source": state.get("data_source") or "adzuna_live",
            "run_log": [f"intake: {req.role} @ {req.location}"],
        }

    # ------------------------------------------------------------------ 2. clarity
    def heuristic_clarity(req: dict) -> ClarityAssessment:
        role_core = [t for t in normalize_text(req["role"]).split() if t in core_tokens(req["role"])]
        generic = len(role_core) == 1 and role_core[0] in GENERIC_ROLES
        if not generic:
            return ClarityAssessment(is_clear=True)
        word = role_core[0]
        qs = [f"Which kind of {word} do you mean? For example: {ROLE_OPTIONS.get(word, 'please name the specialisation')}."]
        if _is_broad_location(req["location"]):
            qs.append(f"Should I search all of {req['location']}, or focus on a particular city or metro area?")
        if not req.get("seniority"):
            qs.append("What seniority level are you hiring for (e.g. junior, mid, senior)? Leave blank if any.")
        return ClarityAssessment(is_clear=False, ambiguity_reasons=[f"'{req['role']}' is a generic role family"],
                                 questions=qs[:3])

    def assess_clarity(state: AgentState) -> dict:
        req = state["request"]
        rnd = state.get("clarification_round", 0)
        fallbacks, log = [], []
        if llm_ok():
            try:
                msgs = [SystemMessage(prompts.CLARITY_SYSTEM),
                        HumanMessage(f"Hiring request (JSON):\n{json.dumps(req)}\n"
                                     f"Clarification answers so far: {json.dumps(state.get('clarification_answers', {}))}")]
                assessment = llm.structured(ClarityAssessment, msgs)
            except LLMError as exc:
                fallbacks.append(f"assess_clarity: LLM failed ({_err(exc)}); used rule-based check")
                assessment = heuristic_clarity(req)
        else:
            fallbacks.append("assess_clarity: no LLM configured; used rule-based check")
            assessment = heuristic_clarity(req)

        # Still ambiguous after the maximum number of rounds -> proceed with documented defaults.
        if not assessment.is_clear and rnd >= settings.max_clarification_rounds:
            assumption = (f"Request still ambiguous after {rnd} clarification round(s); searching for "
                          f"'{req['role']}' in '{req['location']}' as stated. Results may mix specialisations, "
                          "so confidence is reduced.")
            log.append("assess_clarity: max rounds reached, proceeding with documented assumptions")
            return {"clarity": {"is_clear": True, "forced": True, "reasons": assessment.ambiguity_reasons},
                    "assumptions": state.get("assumptions", []) + [assumption],
                    "llm_fallbacks": fallbacks, "run_log": log}
        log.append(f"assess_clarity: {'clear' if assessment.is_clear else 'ambiguous'} (round {rnd})")
        return {
            "clarity": {"is_clear": assessment.is_clear, "reasons": assessment.ambiguity_reasons},
            "clarification_questions": assessment.questions,
            "llm_fallbacks": fallbacks, "run_log": log,
        }

    # ------------------------------------------------------------------ 3. clarify (HITL #1)
    def heuristic_refine(req: dict, answers: dict[str, str]) -> RequestRefinement:
        role, location, seniority = req["role"], req["location"], req.get("seniority")
        assumptions, vague = [], False
        for q, a in answers.items():
            ql, a = q.lower(), (a or "").strip()
            if "which kind" in ql or "specialis" in ql or "discipline" in ql or "type of" in ql:
                if _is_vague(a):
                    vague = True
                else:
                    role = a if normalize_text(role) in normalize_text(a) else f"{a.rstrip('.')} {role}"
            elif "city" in ql or "search all" in ql or "location" in ql:
                if _is_vague(a) or any(w in a.lower() for w in WHOLE_REGION_ANSWERS):
                    assumptions.append(f"Searching all of {location} (no city specified).")
                elif normalize_text(location) not in normalize_text(a):
                    location = f"{a.rstrip('.')}, {location}"
                else:
                    location = a
            elif "seniority" in ql:
                if not _is_vague(a):
                    seniority = a
        return RequestRefinement(role=role.strip().title() if role.islower() else role.strip(),
                                 location=location, seniority=seniority, still_vague=vague,
                                 assumptions=assumptions)

    def clarify(state: AgentState) -> dict:
        questions = state.get("clarification_questions") or []
        payload = {
            "type": "clarification",
            "questions": questions,
            "original_request": state.get("original_request"),
            "current_request": state["request"],
            "round": state.get("clarification_round", 0) + 1,
        }
        # ---- genuine HITL pause: execution stops here until Command(resume=...) ----
        response = interrupt(payload)
        if isinstance(response, str):
            answers = {questions[0] if questions else "answer": response}
        elif isinstance(response, dict):
            answers = {str(k): str(v or "") for k, v in response.items()}
        else:
            answers = {}

        req = dict(state["request"])
        fallbacks = []
        refinement: Optional[RequestRefinement] = None
        if llm_ok():
            try:
                refinement = llm.structured(RequestRefinement, [
                    SystemMessage(prompts.REFINE_SYSTEM),
                    HumanMessage(f"Request: {json.dumps(req)}\nQ&A: {json.dumps(answers)}"),
                ])
            except LLMError as exc:
                fallbacks.append(f"clarify: LLM refinement failed ({_err(exc)}); used rule-based merge")
        else:
            fallbacks.append("clarify: no LLM configured; used rule-based merge")
        if refinement is None:
            refinement = heuristic_refine(req, answers)

        req.update(role=refinement.role, location=refinement.location,
                   seniority=refinement.seniority or req.get("seniority"))
        try:
            req = HiringRequest.model_validate(req).model_dump()
        except ValidationError:
            req = dict(state["request"])  # keep the last valid request rather than corrupt state
        all_answers = {**state.get("clarification_answers", {}), **answers}
        return {
            "request": req,
            "clarification_round": state.get("clarification_round", 0) + 1,
            "clarification_answers": all_answers,
            "assumptions": state.get("assumptions", []) + refinement.assumptions,
            "llm_fallbacks": fallbacks,
            "run_log": [f"clarify: resumed with {len(answers)} answer(s) -> {req['role']} @ {req['location']}"],
        }

    # ------------------------------------------------------------------ 4. plan
    def heuristic_plan(req: dict) -> SearchPlan:
        role = req["role"].strip()
        alts = list(TITLE_VARIANTS.get(normalize_text(role), []))
        sen = req.get("seniority")
        if sen and normalize_text(sen).split()[0] in {"junior", "entry", "jr", "graduate"}:
            alts = [f"Junior {role}"] + alts
        country = guess_country(req["location"]) or "us"
        countries = {"india", "usa", "us", "united states", "uk", "united kingdom", "singapore", "canada", "australia"}
        first = normalize_text(req["location"].split(",")[0])
        scope = "country" if first in countries else ("region" if _is_broad_location(req["location"]) else "city")
        where = "" if scope == "country" and first != "singapore" else req["location"].split(",")[0].strip()
        return SearchPlan(
            primary_title=role, alternative_titles=alts, location=where, country=country,
            geographic_scope=scope, seniority_filter=sen, work_mode_filter=req.get("work_mode"),
            employment_type_filter=None, max_days_old=settings.default_max_days_old,
            target_postings=settings.target_postings, keywords=[],
            rationale="Rule-based plan (LLM unavailable): role as stated plus known title variants.",
        )

    def _sanitise_plan(plan: SearchPlan, req: dict, log: list[str]) -> SearchPlan:
        kept = [t for t in plan.alternative_titles if _same_job_family(plan.primary_title, t)]
        dropped = [t for t in plan.alternative_titles if t not in kept]
        if dropped:
            log.append(f"plan: dropped unrelated title variants {dropped}")
        data = plan.model_dump()
        data["alternative_titles"] = kept[:6]
        data["target_postings"] = settings.target_postings
        if data["country"] not in COUNTRY_CURRENCY:
            guessed = guess_country(req["location"])
            log.append(f"plan: unsupported country '{data['country']}', replaced with '{guessed}'")
            data["country"] = guessed or "us"
        return SearchPlan.model_validate(data)

    def plan_search(state: AgentState) -> dict:
        req = state["request"]
        log, fallbacks = [], []
        plan: Optional[SearchPlan] = None
        if llm_ok():
            try:
                plan = llm.structured(SearchPlan, [
                    SystemMessage(prompts.PLAN_SYSTEM),
                    HumanMessage(f"Hiring request: {json.dumps(req)}\nTarget postings: {settings.target_postings}\n"
                                 f"Assumptions: {state.get('assumptions', [])}"),
                ])
            except LLMError as exc:
                fallbacks.append(f"plan_search: LLM failed ({_err(exc)}); used rule-based plan")
        else:
            fallbacks.append("plan_search: no LLM configured; used rule-based plan")
        if plan is None:
            plan = heuristic_plan(req)
        plan = _sanitise_plan(plan, req, log)
        log.append(f"plan_search: {len(plan.all_titles)} titles, country={plan.country}, where='{plan.location}'")
        return {"search_plan": plan.model_dump(), "plan_approved": False, "plan_error": None,
                "llm_fallbacks": fallbacks, "run_log": log}

    # ------------------------------------------------------------------ 5. approve plan (HITL #2)
    def approve_plan(state: AgentState) -> dict:
        payload = {"type": "plan_approval", "plan": state["search_plan"],
                   "error": state.get("plan_error"),
                   "supported_countries": sorted(COUNTRY_CURRENCY)}
        response = interrupt(payload)
        action = (response or {}).get("action", "approve") if isinstance(response, dict) else "approve"
        if action == "cancel":
            return {"fatal_error": "Analysis cancelled by user at plan approval.",
                    "plan_approved": False, "run_log": ["approve_plan: cancelled by user"]}
        if action == "edit":
            try:
                edited = SearchPlan.model_validate({**state["search_plan"], **(response.get("plan") or {})})
                if edited.country not in COUNTRY_CURRENCY:
                    raise ValueError(f"country '{edited.country}' is not supported by Adzuna")
            except (ValidationError, ValueError) as exc:
                msg = str(exc).splitlines()[0] if isinstance(exc, ValueError) else "; ".join(
                    f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
                return {"plan_approved": False, "plan_error": f"Invalid plan edit: {msg}",
                        "run_log": ["approve_plan: edit rejected by validation; asking again"]}
            return {"search_plan": edited.model_dump(), "plan_approved": True, "plan_edited": True,
                    "plan_error": None, "run_log": ["approve_plan: user edited and approved plan"]}
        return {"plan_approved": True, "plan_error": None, "run_log": ["approve_plan: approved as proposed"]}

    # ------------------------------------------------------------------ 6. fetch (tool calling)
    def _run_tool_call(args: dict, plan: dict, executed: set[str], log: list[str]) -> Optional[dict]:
        args = dict(args)
        if args.get("country", "").lower() != plan["country"]:
            log.append(f"fetch: model used country '{args.get('country')}', enforced plan country '{plan['country']}'")
            args["country"] = plan["country"]
        args.setdefault("location", plan["location"])
        args.setdefault("max_days_old", plan["max_days_old"])
        if plan.get("employment_type_filter"):
            args.setdefault("employment_type", plan["employment_type_filter"])
        key = _query_key(args.get("role", ""), args.get("location", ""), args["country"], args["max_days_old"])
        if key in executed or not args.get("role"):
            return None
        executed.add(key)
        return search_jobs.invoke(args)

    def fetch_jobs(state: AgentState) -> dict:
        plan = state["search_plan"]
        executed = set(state.get("executed_queries", []))
        before = set(executed)
        log, fallbacks, errors = [], [], []
        results: list[dict] = []
        budget = settings.max_tool_calls_per_fetch

        pending = [t for t in SearchPlan.model_validate(plan).all_titles
                   if _query_key(t, plan["location"], plan["country"], plan["max_days_old"]) not in executed]
        used_model = False
        model = llm.tool_model([search_jobs]) if llm_ok() else None
        if model is not None and pending:
            messages = [
                SystemMessage(prompts.FETCH_SYSTEM),
                HumanMessage(
                    f"Approved plan: {json.dumps(plan)}\nTitles not yet searched: {pending}\n"
                    f"Already executed: {sorted(executed)}\nTool-call budget: {budget}"),
            ]
            try:
                for _turn in range(3):
                    ai: AIMessage = model.invoke(messages)
                    calls = getattr(ai, "tool_calls", None) or []
                    if not calls:
                        break
                    used_model = True
                    messages.append(ai)
                    for call in calls:
                        if budget <= 0:
                            out = {"status": "skipped", "error": "tool-call budget exhausted"}
                        else:
                            out = _run_tool_call(call["args"], plan, executed, log)
                            if out is None:
                                out = {"status": "skipped", "error": "duplicate or empty query"}
                            else:
                                budget -= 1
                                results.append(out)
                        summary = {k: v for k, v in out.items() if k != "postings"}
                        summary["postings_returned"] = len(out.get("postings", []))
                        messages.append(ToolMessage(content=json.dumps(summary), tool_call_id=call["id"]))
                    if budget <= 0:
                        break
            except Exception as exc:  # model/tool-binding failure: fall back, never invent
                fallbacks.append(f"fetch_jobs: tool-calling model failed ({_err(exc)})")
            if not used_model:
                fallbacks.append("fetch_jobs: model issued no tool calls; executed plan queries directly")
        elif model is None and pending:
            fallbacks.append("fetch_jobs: no LLM configured; executed plan queries directly")

        # Fallback path only: if the model did not drive retrieval, execute the approved plan's
        # queries directly. These are still real API calls through the same tool.
        for i, title in enumerate([] if used_model else pending):
            if budget <= 0:
                break
            pages = max(1, min(settings.max_pages_per_query,
                               math.ceil(plan["target_postings"] / settings.results_per_page))) if i == 0 else 1
            out = _run_tool_call({"role": title, "location": plan["location"], "country": plan["country"],
                                  "pages": pages, "results_per_page": settings.results_per_page},
                                 plan, executed, log)
            if out is not None:
                budget -= 1
                results.append(out)

        new_postings: list[dict] = []
        fatal = None
        for r in results:
            new_postings.extend(r.get("postings", []))
            if r.get("error"):
                errors.append(f"{r.get('query')}: {r.get('error_kind')}: {r.get('error')}")
                if r.get("error_kind") == "missing_credentials":
                    fatal = "Adzuna credentials are missing or invalid. Set ADZUNA_APP_ID and ADZUNA_APP_KEY."
        all_raw = list(state.get("raw_postings", [])) + new_postings
        if results and all(r["status"] == "error" for r in results) and not all_raw:
            fatal = fatal or "All job searches failed: " + "; ".join(errors[:3])
        new_queries = sorted(executed - before)
        log.append(f"fetch_jobs: {len(results)} tool call(s), {len(new_postings)} postings "
                   f"({'model-directed' if used_model else 'plan-directed'})")
        return {"raw_postings": all_raw, "executed_queries": sorted(executed),
                "fetch_attempts": state.get("fetch_attempts", 0) + 1, "fatal_error": fatal,
                "api_errors": errors, "llm_fallbacks": fallbacks,
                "run_log": log + [f"fetch_jobs: queries {new_queries}"]}

    # ------------------------------------------------------------------ 7. dedupe + relevance
    def dedupe_filter(state: AgentState) -> dict:
        plan = SearchPlan.model_validate(state["search_plan"])
        unique, dupes = dedupe(state.get("raw_postings", []))
        relevant, reasons = filter_relevant(unique, plan.all_titles, plan.seniority_filter)
        return {"relevant_postings": relevant,
                "run_log": [f"dedupe_filter: {len(state.get('raw_postings', []))} raw -> {len(unique)} unique "
                            f"({dupes} duplicates) -> {len(relevant)} relevant (dropped {reasons})"]}

    # ------------------------------------------------------------------ 8. sufficiency check
    def check_results(state: AgentState) -> dict:
        n = len(state.get("relevant_postings", []))
        target = state["search_plan"]["target_postings"]
        retries = state.get("broaden_retries", 0)
        if state.get("fatal_error"):
            status = "error"
        elif n >= target:
            status = "sufficient"
        elif retries < settings.max_broaden_retries:
            status = "insufficient"
        elif n > 0:
            status = "exhausted"
        else:
            status = "no_data"
        return {"sufficiency": status,
                "run_log": [f"check_results: {n}/{target} relevant postings, retries={retries} -> {status}"]}

    # ------------------------------------------------------------------ 9. broaden
    def heuristic_broaden(plan: dict) -> BroadenProposal:
        primary = plan["primary_title"]
        stripped = " ".join(t for t in primary.split() if normalize_text(t) not in
                            {"junior", "jr", "senior", "sr", "lead", "entry", "level", "graduate"})
        extra = [stripped] if stripped and stripped.lower() != primary.lower() else []
        extra += [v for v in TITLE_VARIANTS.get(normalize_text(stripped), [])
                  if v not in plan["alternative_titles"]]
        return BroadenProposal(additional_titles=extra[:5], broader_location=None,
                               reasoning="Rule-based: removed seniority words and added known variants.")

    def broaden_search(state: AgentState) -> dict:
        plan = dict(state["search_plan"])
        retry = state.get("broaden_retries", 0) + 1
        log, fallbacks = [], []
        proposal: Optional[BroadenProposal] = None
        if llm_ok():
            try:
                proposal = llm.structured(BroadenProposal, [
                    SystemMessage(prompts.BROADEN_SYSTEM),
                    HumanMessage(f"Plan: {json.dumps(plan)}\nRelevant postings found: "
                                 f"{len(state.get('relevant_postings', []))} of target {plan['target_postings']}\n"
                                 f"Retry number: {retry}"),
                ])
            except LLMError as exc:
                fallbacks.append(f"broaden_search: LLM failed ({_err(exc)}); used rule-based broadening")
        else:
            fallbacks.append("broaden_search: no LLM configured; used rule-based broadening")
        if proposal is None:
            proposal = heuristic_broaden(plan)

        existing = {t.strip().lower() for t in [plan["primary_title"], *plan["alternative_titles"]]}
        new_titles = []
        for t in proposal.additional_titles:
            key = t.strip().lower()
            if key and key not in existing and _same_job_family(plan["primary_title"], t):
                existing.add(key)
                new_titles.append(t.strip())
        room = MAX_ALT_TITLES - len(plan["alternative_titles"])
        if len(new_titles) > room:
            log.append(f"broaden_search: title cap {MAX_ALT_TITLES} reached; skipped {new_titles[max(room, 0):]}")
            new_titles = new_titles[:max(room, 0)]
        plan["alternative_titles"] = plan["alternative_titles"] + new_titles
        plan["max_days_old"] = min(max(plan["max_days_old"] * 2, 60), 180)
        changes = [f"+titles {new_titles}" if new_titles else "no new titles",
                   f"max_days_old -> {plan['max_days_old']}"]
        if retry >= 2:
            if plan.get("seniority_filter"):
                changes.append(f"relaxed seniority filter '{plan['seniority_filter']}'")
                plan["seniority_filter"] = None
            plan["employment_type_filter"] = None
            if proposal.broader_location and plan["geographic_scope"] == "city":
                changes.append(f"location '{plan['location']}' -> '{proposal.broader_location}'")
                plan["location"], plan["geographic_scope"] = proposal.broader_location, "region"
        plan = SearchPlan.model_validate(plan).model_dump()
        log.append(f"broaden_search: retry {retry}: " + "; ".join(changes))
        return {"search_plan": plan, "broaden_retries": retry, "llm_fallbacks": fallbacks, "run_log": log}

    # ------------------------------------------------------------------ 10. analysis (batched)
    def prepare_analysis(state: AgentState) -> dict:
        plan = state["search_plan"]
        native = COUNTRY_CURRENCY.get(plan["country"])
        requested = (state["request"].get("currency") or native or "").upper()
        target = requested
        notes = []
        if requested != native and not (settings.fx_rates.get(f"{native}->{requested}")
                                        or settings.fx_rates.get(f"{requested}->{native}")):
            target = native
            notes.append(f"Requested currency {requested} differs from market currency {native} and no FX rate "
                         f"is configured (FX_RATES_JSON); salaries reported in {native}.")
        n = len(state["relevant_postings"])
        batches = max(1, math.ceil(n / settings.batch_size))
        return {"currency_info": {"native": native, "requested": requested, "target": target, "notes": notes},
                "run_log": [f"prepare_analysis: {n} postings -> {batches} batch(es) of <= {settings.batch_size}"]}

    def analyze_batch_node(payload: BatchInput) -> dict:
        result = analyze_batch(payload["batch_id"], payload["postings"], payload["target_currency"], settings)
        return {"batch_results": [result],
                "run_log": [f"analyze_batch[{payload['batch_id']}]: {result['n']} postings, "
                            f"{len(result['salary_observations'])} salary observations"]}

    def merge_analysis(state: AgentState) -> dict:
        analysis = merge_batches(
            state.get("batch_results", []),
            target_currency=state["currency_info"]["target"],
            raw_count=len(state.get("raw_postings", [])),
            target_postings=state["search_plan"]["target_postings"],
            settings=settings,
        )
        analysis["compensation"]["notes"] = state["currency_info"]["notes"] + analysis["compensation"]["notes"]
        if analysis["demand"]["relevant_postings"] != len(state["relevant_postings"]):
            raise ValueError("merged posting count does not match relevant postings")
        return {"analysis": analysis,
                "run_log": [f"merge_analysis: merged {analysis['batches']} batch(es); outlook "
                            f"{analysis['hiring_outlook']['label']}"]}

    # ------------------------------------------------------------------ 11. brief
    def _facts(state: AgentState) -> dict:
        a = state["analysis"]
        c = a["compensation"]
        return {
            "role": state["request"]["role"], "location": state["request"]["location"],
            "seniority": state["request"].get("seniority"),
            "planned_titles": SearchPlan.model_validate(state["search_plan"]).all_titles,
            "relevant_postings": a["demand"]["relevant_postings"],
            "unique_employers": a["demand"]["unique_employers"],
            "top_employers": a["demand"]["top_employers"][:5],
            "recency": a["demand"]["recency"],
            "salary": {k: c.get(k) for k in ("currency", "median_salary", "percentile_25", "percentile_75",
                                             "salary_disclosure_percentage", "sample_size")},
            "recommended_band": a["recommended_band"],
            "money_display": {
                "median": fmt_money(c.get("median_salary"), c.get("currency")),
                "middle_50": (f"{fmt_money(c.get('percentile_25'), c.get('currency'))} to "
                              f"{fmt_money(c.get('percentile_75'), c.get('currency'))}"),
                "recommended_band": (f"{fmt_money(a['recommended_band']['min'], c.get('currency'))} to "
                                     f"{fmt_money(a['recommended_band']['max'], c.get('currency'))}"
                                     if a["recommended_band"]["min"] is not None else "none"),
            },
            "top_skills": [{"name": s["name"], "pct": s["percentage"]} for s in a["skills"][:10]],
            "hiring_outlook": {k: a["hiring_outlook"][k] for k in ("label", "explanation")},
            "small_sample": a["demand"]["relevant_postings"] < settings.medium_conf_min_n,
        }

    def template_narrative(facts: dict) -> BriefNarrative:
        sal = facts["salary"]
        sal_txt = (f"employer-disclosed median pay is {fmt_money(sal['median_salary'], sal['currency'])} per year "
                   f"(n={sal['sample_size']})" if sal["median_salary"] is not None
                   else "too few postings disclose salary to estimate pay")
        top = ", ".join(s["name"] for s in facts["top_skills"][:3]) or "no tracked skills"
        summary = (f"{facts['relevant_postings']} relevant postings from {facts['unique_employers']} employers were "
                   f"analysed for {facts['role']} in {facts['location']}; {sal_txt}. Most requested: {top}. "
                   f"Directional outlook: {facts['hiring_outlook']['label']}.")
        title = facts["role"]
        if facts.get("seniority") and normalize_text(facts["seniority"]).split()[0] in {"junior", "entry", "jr"}:
            title = f"Junior {facts['role']}" if "junior" not in facts["role"].lower() else facts["role"]
        return BriefNarrative(
            summary=summary, insights=[], suggested_job_title=title,
            priority_skills=[s["name"] for s in facts["top_skills"][:5]],
            recommendation_reasoning=("Title mirrors the most common planned title; salary band is the observed "
                                      "P25-P75; skills are the most frequent in the retrieved postings."),
        )

    def generate_brief(state: AgentState) -> dict:
        a = state["analysis"]
        facts = _facts(state)
        fallbacks, narrative_source = [], "llm"
        narrative: Optional[BriefNarrative] = None
        observed_skill_names = {s["name"] for s in a["skills"]}
        if llm_ok():
            try:
                narrative = llm.structured(BriefNarrative, [
                    SystemMessage(prompts.NARRATIVE_SYSTEM),
                    HumanMessage("FACTS:\n" + json.dumps(facts, default=str)),
                ])
                narrative.priority_skills = [normalise_skill_name(s) for s in narrative.priority_skills]
                invented = [s for s in narrative.priority_skills if s not in observed_skill_names]
                if invented:
                    fallbacks.append(f"generate_brief: removed skills not observed in postings {invented}")
                    narrative.priority_skills = [s for s in narrative.priority_skills if s in observed_skill_names]
                if _mentions_unknown_numbers(narrative.summary, facts):
                    fallbacks.append("generate_brief: LLM summary cited numbers not in FACTS; used template summary")
                    narrative.summary = template_narrative(facts).summary
            except LLMError as exc:
                fallbacks.append(f"generate_brief: LLM failed ({_err(exc)}); used template narrative")
        else:
            fallbacks.append("generate_brief: no LLM configured; used template narrative")
        if narrative is None:
            narrative, narrative_source = template_narrative(facts), "template"

        d, c = a["demand"], a["compensation"]
        band = a["recommended_band"]
        insights = [Insight(**{k: v for k, v in i.items()}) for i in a["insights"]]
        for ni in narrative.insights[:4]:
            llm_conf = _interpretation_confidence(f"{ni.title} {ni.finding}", d, c, a["skills"])
            insights.append(Insight(title=ni.title, finding=ni.finding, confidence=llm_conf,
                                    postings_count=d["relevant_postings"],
                                    reasoning="LLM interpretation of the observed statistics above; not an independent data point.",
                                    source="llm_interpretation"))
        limitations = [
            "Based only on postings returned by the Adzuna API for the executed queries; not the entire job market.",
            "Outlook reflects demand-side posting evidence only, not candidate supply or applicant ratios.",
            "Adzuna returns truncated description snippets, so skill frequencies are lower bounds.",
        ]
        if d["relevant_postings"] < settings.target_postings:
            limitations.append(f"Low sample size: {d['relevant_postings']} relevant postings vs target "
                               f"{settings.target_postings}.")
        if c["sample_size"] < settings.medium_conf_min_n:
            limitations.append(f"Only {c['sample_size']} postings had usable employer-disclosed salaries.")
        limitations += [n for n in c["notes"] if "FX" in n or "currency" in n.lower()]
        limitations += _broadening_limitations(state)
        if state.get("data_source") == "mock_fixture":
            limitations.insert(0, "MOCK TEST RUN: postings come from a synthetic fixture, NOT real market data.")

        plan = state["search_plan"]
        try:
            brief = MarketBrief(
                role=state["request"]["role"],
                location=state["request"]["location"],
                summary=narrative.summary,
                demand=Demand(**{k: v for k, v in d.items() if not k.startswith("_")}),
                compensation=Compensation(**{k: v for k, v in c.items() if not k.startswith("_")}),
                skills=[Skill(**s) for s in a["skills"]],
                insights=insights,
                recommendations=Recommendation(
                    suggested_job_title=narrative.suggested_job_title,
                    recommended_salary_min=band["min"], recommended_salary_max=band["max"],
                    currency=c["currency"], salary_period="annual",
                    priority_skills=narrative.priority_skills,
                    reasoning=narrative.recommendation_reasoning + " " + band["reason"],
                ),
                hiring_outlook=HiringOutlook(**{k: v for k, v in a["hiring_outlook"].items() if not k.startswith("_")}),
                run_notes=RunNotes(
                    thread_id=state.get("thread_id", ""),
                    original_request=state.get("original_request", {}),
                    final_request=state["request"],
                    clarification_questions=_all_questions(state),
                    clarification_answers=state.get("clarification_answers", {}),
                    assumptions=state.get("assumptions", []),
                    search_plan=plan, plan_edited_by_user=bool(state.get("plan_edited")),
                    broaden_retries=state.get("broaden_retries", 0),
                    queries_executed=state.get("executed_queries", []),
                    postings_retrieved=len(state.get("raw_postings", [])),
                    postings_analysed=d["relevant_postings"], batches=a["batches"],
                    api_errors=state.get("api_errors", []),
                    llm_fallbacks=state.get("llm_fallbacks", []) + fallbacks,
                    narrative_source=narrative_source,
                    data_source=state.get("data_source") or "adzuna_live",
                    limitations=limitations,
                    log=state.get("run_log", []) + [f"generate_brief: validated MarketBrief ({narrative_source} narrative)"],
                ),
                sources=[Source(title=p["title"], company=p.get("company"), url=p.get("url"),
                                provider=p.get("source", "adzuna")) for p in state["relevant_postings"]],
            )
        except ValidationError as exc:
            return {"fatal_error": f"Brief failed validation; no report produced: {exc.errors()[:3]}",
                    "llm_fallbacks": fallbacks, "run_log": ["generate_brief: validation failed"]}
        return {"brief": brief.model_dump(mode="json"), "llm_fallbacks": fallbacks,
                "run_log": [f"generate_brief: validated MarketBrief ({narrative_source} narrative)"]}

    def abort(state: AgentState) -> dict:
        reason = state.get("fatal_error")
        if not reason and state.get("sufficiency") == "no_data":
            reason = ("No relevant postings found after the initial search and "
                      f"{state.get('broaden_retries', 0)} broadening retries. No statistics were produced.")
        return {"fatal_error": reason or "Run stopped.", "run_log": [f"abort: {reason}"]}

    return {
        "intake": intake, "assess_clarity": assess_clarity, "clarify": clarify,
        "plan_search": plan_search, "approve_plan": approve_plan, "fetch_jobs": fetch_jobs,
        "dedupe_filter": dedupe_filter, "check_results": check_results,
        "broaden_search": broaden_search, "prepare_analysis": prepare_analysis,
        "analyze_batch": analyze_batch_node, "merge_analysis": merge_analysis,
        "generate_brief": generate_brief, "abort": abort,
    }


def _err(exc: Exception, limit: int = 600) -> str:
    """Error text for run notes: long enough to show every model's failure reason."""
    text = str(exc).replace("\n", " ")
    return text[:limit] + ("..." if len(text) > limit else "")


def _interpretation_confidence(text: str, demand: dict, comp: dict, skills: list[dict]) -> str:
    """An LLM interpretation never carries more confidence than the data it talks about.

    Uses the lowest confidence among the evidence areas the text mentions (salary,
    skills, demand), and is capped at Medium because it is not an independent data point.
    """
    t = text.lower()
    rank = {"Low": 0, "Medium": 1, "High": 2}
    labels = []
    if re.search(r"salar|pay|compensation|median|ctc|lakh|\binr\b|\busd\b|\bgbp\b", t):
        labels.append(comp["confidence"])
    if re.search(r"skill|sql|python|excel|power bi|tableau", t):
        labels.append(skills[0]["confidence"] if skills else "Low")
    if not labels or re.search(r"posting|employer|demand|recen|hiring", t):
        labels.append(demand["confidence"])
    return min(labels + ["Medium"], key=rank.get)


def _broadening_limitations(state: AgentState) -> list[str]:
    """Surface in the brief any broadening that changed WHAT was measured (scope or seniority)."""
    out = []
    for line in state.get("run_log", []):
        if not line.startswith("broaden_search: retry"):
            continue
        loc = re.search(r"location '([^']*)' -> '([^']*)'", line)
        if loc:
            out.append(f"To reach the sample target, the search area was widened from '{loc.group(1)}' to "
                       f"'{loc.group(2)}', so figures are not specific to {loc.group(1)}.")
        sen = re.search(r"relaxed seniority filter '([^']*)'", line)
        if sen:
            out.append(f"To reach the sample target, the '{sen.group(1)}' seniority filter was relaxed, so postings "
                       "of other seniority levels are included.")
    retries = state.get("broaden_retries", 0)
    if retries:
        out.append(f"The search was broadened {retries} time(s) (extra title variants and a longer date range); "
                   "see Run Notes for each change.")
    return out


def _all_questions(state: AgentState) -> list[str]:
    answers = state.get("clarification_answers", {}) or {}
    return list(answers.keys()) or list(state.get("clarification_questions", []) or [])


def _mentions_unknown_numbers(text: str, facts: dict) -> bool:
    """Reject summaries that cite integers not present anywhere in FACTS (light hallucination guard)."""
    blob = json.dumps(facts, default=str)
    known = set(re.findall(r"\d+", blob))
    # also accept rounded salary forms such as "4.5 L" or "65,000"
    for v in re.findall(r"\d[\d,]*\.?\d*", blob):
        try:
            f = float(v.replace(",", ""))
        except ValueError:
            continue
        known.update({str(int(f)), f"{f / 100_000:.1f}".split(".")[0], str(round(f / 1000))})
    cited = [n.replace(",", "") for n in re.findall(r"\b\d[\d,]*\b", text)]
    return any(n not in known and len(n) > 1 for n in cited)
