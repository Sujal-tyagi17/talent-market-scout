"""Report rendering: JSON, Markdown and CSV. Inputs are validated MarketBrief dicts."""
from __future__ import annotations

import io
import json

import pandas as pd

from agent.schemas import MarketBrief
from services.analysis import fmt_money

CSV_COLUMNS = ["id", "title", "company", "location", "salary_min", "salary_max", "salary_is_predicted",
               "currency", "created", "contract_time", "contract_type", "category", "url", "source", "query"]


def to_json(brief: dict, include_observations: bool = False) -> str:
    data = MarketBrief.model_validate(brief).model_dump(mode="json")
    if not include_observations:
        data["compensation"].pop("observations", None)
    return json.dumps(data, indent=2, ensure_ascii=False)


def postings_to_csv(postings: list[dict]) -> str:
    df = pd.DataFrame(postings)
    for col in CSV_COLUMNS:
        if col not in df.columns:
            df[col] = None
    buf = io.StringIO()
    df[CSV_COLUMNS].to_csv(buf, index=False)
    return buf.getvalue()


def to_markdown(brief: dict) -> str:
    b = MarketBrief.model_validate(brief)
    d, c, r, o, rn = b.demand, b.compensation, b.recommendations, b.hiring_outlook, b.run_notes
    cur = c.currency
    L: list[str] = []
    if rn.data_source == "mock_fixture":
        L += ["> **MOCK TEST RUN - synthetic fixture data, NOT real market findings.**", ""]
    L += [f"# Talent Market Brief: {b.role} - {b.location}", "",
          f"_Generated {b.generated_at} | thread `{rn.thread_id}` | data: {rn.data_source}_", "",
          "## Executive Summary", "", b.summary, "",
          "## Demand and Volume", "",
          f"- Relevant postings analysed: **{d.relevant_postings}** (raw retrieved: {d.raw_postings_retrieved}) "
          f"- confidence **{d.confidence}**",
          f"- Named employers hiring: **{d.unique_employers}**"
          + (f"; top-5 share {d.employer_concentration_top5_pct}%" if d.employer_concentration_top5_pct is not None else ""),
          "- Recency: " + (", ".join(f"{k}: {v}" for k, v in d.recency.items()) or "n/a"), ""]
    if d.top_employers:
        L += ["| Employer | Postings |", "|---|---|"] + [f"| {e.employer} | {e.postings} |" for e in d.top_employers] + [""]

    L += ["## Compensation", ""]
    if c.median_salary is not None:
        L += [f"- Median: **{fmt_money(c.median_salary, cur)}** per year (confidence **{c.confidence}**)",
              f"- Middle 50%: {fmt_money(c.percentile_25, cur)} - {fmt_money(c.percentile_75, cur)}",
              f"- Range: {fmt_money(c.minimum_salary, cur)} - {fmt_money(c.maximum_salary, cur)}",
              f"- Salary disclosure: {c.salary_disclosure_percentage}% of postings; usable observations n={c.sample_size}"]
    else:
        L += [f"- Not enough employer-disclosed salaries to report statistics "
              f"(disclosure {c.salary_disclosure_percentage}%, usable n={c.sample_size})."]
    L += [f"- Note: {n}" for n in c.notes] + [""]

    L += ["## Skills Intelligence", "", "| Skill | Postings | % of postings | Confidence |", "|---|---|---|---|"]
    L += [f"| {s.name} | {s.posting_count} | {s.percentage}% | {s.confidence} |" for s in b.skills[:15]]
    if not b.skills:
        L += ["| (no tracked skills found) | - | - | - |"]
    L += ["", "## Recommendations", "",
          f"- **Suggested job title:** {r.suggested_job_title}",
          "- **Salary band:** " + (f"{fmt_money(r.recommended_salary_min, r.currency)} - "
                                   f"{fmt_money(r.recommended_salary_max, r.currency)} per year"
                                   if r.recommended_salary_min is not None else "not recommended (insufficient salary data)"),
          f"- **Priority skills:** {', '.join(r.priority_skills) or 'n/a'}",
          f"- Reasoning: {r.reasoning}", "",
          "## Hiring Outlook", "", f"**{o.label}** (confidence {o.confidence}) - {o.explanation}", "", f"_{o.caveat}_", "",
          "## Insights", ""]
    for i in b.insights:
        tag = "observed" if i.source == "observed" else "LLM interpretation"
        L.append(f"- **{i.title}** [{i.confidence}, {tag}, n={i.postings_count}]: {i.finding}  \n  _Why this confidence: {i.reasoning}_")
    L += ["", "## Confidence and Limitations", ""] + [f"- {x}" for x in rn.limitations]
    L += ["", "## Run Notes", "",
          f"- Original request: `{json.dumps(rn.original_request)}`",
          f"- Final request: `{json.dumps({k: v for k, v in rn.final_request.items() if v})}`"]
    if rn.clarification_answers:
        L += ["- Clarification Q&A:"] + [f"  - Q: {q}  \n    A: {a or '(blank)'}" for q, a in rn.clarification_answers.items()]
    else:
        L += ["- Clarification: none needed (request judged clear)"]
    L += [f"- Assumptions: {'; '.join(rn.assumptions) or 'none'}",
          f"- Plan edited by user: {rn.plan_edited_by_user}",
          f"- Search broadening retries: {rn.broaden_retries}",
          f"- Queries executed ({len(rn.queries_executed)}): " + ", ".join(f"`{q}`" for q in rn.queries_executed),
          f"- Postings retrieved: {rn.postings_retrieved}; analysed: {rn.postings_analysed}; batches: {rn.batches}",
          f"- Narrative source: {rn.narrative_source}"]
    if rn.api_errors:
        L += ["- API errors:"] + [f"  - {e}" for e in rn.api_errors]
    if rn.llm_fallbacks:
        L += ["- LLM fallbacks:"] + [f"  - {e}" for e in rn.llm_fallbacks]
    L += ["", "## Sources", "", f"{len(b.sources)} postings; first 25 shown (full list in CSV/JSON).", ""]
    L += [f"- [{s.title}]({s.url}) - {s.company or 'n/a'}" if s.url else f"- {s.title} - {s.company or 'n/a'}"
          for s in b.sources[:25]]
    return "\n".join(L) + "\n"


def run_notes_markdown(brief: dict) -> str:
    rn = MarketBrief.model_validate(brief).run_notes
    lines = [f"# Run notes - thread {rn.thread_id}", "", f"Data source: **{rn.data_source}**", "",
             "## Questions asked"]
    lines += [f"- {q}\n  - Answer: {rn.clarification_answers.get(q, '(none)')}" for q in rn.clarification_questions] or ["- none"]
    lines += ["", "## Assumptions"] + ([f"- {a}" for a in rn.assumptions] or ["- none"])
    lines += ["", "## Execution log"] + [f"{i + 1}. {e}" for i, e in enumerate(rn.log)]
    lines += ["", "## LLM fallbacks"] + ([f"- {f}" for f in rn.llm_fallbacks] or ["- none"])
    return "\n".join(lines) + "\n"
