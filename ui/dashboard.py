"""Results views: overview dashboard, written brief, postings table and run details."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from services.analysis import RECENCY_BUCKETS, fmt_money
from services.report import postings_to_csv, run_notes_markdown, to_json, to_markdown
from ui.components import agent_says, banner, callout, chip, esc, kpi, outlook_badge, section
from ui.styles import BORDER, MUTED, SERIES

MIN_N_FOR_CHART = 3
WARNING_MARKERS = ("widened", "relaxed", "Low sample size", "usable employer-disclosed", "MOCK")


def _layout(fig: go.Figure, height=320, x_title=None, y_title=None) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=8, r=8, t=8, b=8), paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", font=dict(family="Inter", color="#D4D4D8", size=12),
        showlegend=False, bargap=0.25,
    )
    fig.update_xaxes(gridcolor=BORDER, zeroline=False, title=x_title, title_font_color=MUTED)
    fig.update_yaxes(gridcolor=BORDER, zeroline=False, title=y_title, title_font_color=MUTED)
    return fig


def _hbar(labels, values, text, x_title):
    fig = go.Figure(go.Bar(x=values[::-1], y=labels[::-1], orientation="h", marker_color=SERIES,
                           text=text[::-1], textposition="outside", cliponaxis=False,
                           hovertemplate="%{y}: %{x}<extra></extra>"))
    return _layout(fig, height=max(220, 30 * len(labels) + 40), x_title=x_title)


def _band(r: dict) -> str:
    if r["recommended_salary_min"] is None:
        return "Not enough salary data"
    return f"{fmt_money(r['recommended_salary_min'], r['currency'])} – {fmt_money(r['recommended_salary_max'], r['currency'])}"


def _slug(brief: dict) -> str:
    return f"{brief['role']}-{brief['location']}".lower().replace(" ", "-").replace(",", "")


def download_buttons(brief: dict, postings: list[dict], key: str):
    slug = _slug(brief)
    st.download_button("Brief (Markdown)", to_markdown(brief), f"{slug}-brief.md", "text/markdown",
                       width="stretch", key=f"{key}_md")
    st.download_button("Brief (JSON)", to_json(brief), f"{slug}-brief.json", "application/json",
                       width="stretch", key=f"{key}_json")
    st.download_button("Postings (CSV)", postings_to_csv(postings), f"{slug}-postings.csv", "text/csv",
                       width="stretch", key=f"{key}_csv")
    st.download_button("Run notes", run_notes_markdown(brief), f"{slug}-run-notes.md", "text/markdown",
                       width="stretch", key=f"{key}_notes")


def warnings_for(brief: dict) -> list[str]:
    return [x for x in brief["run_notes"]["limitations"] if any(m in x for m in WARNING_MARKERS)]


# ----------------------------------------------------------------------------- overview
def render_overview(brief: dict):
    d, c, o, r, rn = (brief["demand"], brief["compensation"], brief["hiring_outlook"],
                      brief["recommendations"], brief["run_notes"])
    cur = c["currency"]
    if rn["data_source"] == "mock_fixture":
        banner("MOCK TEST RUN: synthetic fixture data, not real market findings.")

    agent_says(brief["summary"], "Summary" + (" · written by the LLM from computed figures"
                                              if rn["narrative_source"] == "llm" else " · template"))
    warns = warnings_for(brief)
    if warns:
        callout("Read before using these numbers", warns)

    section("What to put in the job advert")
    cols = st.columns(3)
    with cols[0]:
        kpi("Advert title", r["suggested_job_title"])
    with cols[1]:
        kpi("Salary band (annual)", _band(r), small=True, foot="middle 50% of disclosed pay" if r["recommended_salary_min"] else
            f"only {c['sample_size']} postings disclosed pay")
    with cols[2]:
        kpi("Skills to prioritise", ", ".join(r["priority_skills"][:4]) or "No clear signal",
            "most frequent in the postings", small=True)

    section("Market at a glance")
    n = d["relevant_postings"]
    disclosed = round(c["salary_disclosure_percentage"] * n / 100)
    cols = st.columns(4)
    with cols[0]:
        kpi("Relevant postings", f"{n}", f"from {d['raw_postings_retrieved']} retrieved", d["confidence"])
    with cols[1]:
        kpi("Employers hiring", f"{d['unique_employers']}",
            f"top 5 hold {d['employer_concentration_top5_pct']}%" if d["employer_concentration_top5_pct"] is not None else "")
    with cols[2]:
        kpi("Median salary", fmt_money(c["median_salary"], cur) if c["median_salary"] is not None else "n/a",
            f"per year · from {c['sample_size']} postings", c["confidence"])
    with cols[3]:
        kpi("Pay disclosed", f"{c['salary_disclosure_percentage']:.0f}%", f"{disclosed} of {n} postings")
    st.write("")
    outlook_badge(o["label"], o["explanation"], o["confidence"])
    st.caption(o["caveat"])

    left, right = st.columns(2)
    with left:
        section("Postings by employer")
        emps = d["top_employers"]
        if len(emps) >= 2:
            st.plotly_chart(_hbar([e["employer"] for e in emps], [e["postings"] for e in emps],
                                  [str(e["postings"]) for e in emps], "Postings"), width="stretch")
        else:
            st.info("Too few named employers to chart.")
    with right:
        section("Salary distribution (annual, employer-disclosed)")
        obs = c.get("observations") or []
        if len(obs) >= MIN_N_FOR_CHART:
            scale, unit = (100_000, "lakh INR") if cur == "INR" else (1_000, f"thousand {cur}")
            fig = go.Figure(go.Histogram(x=[v / scale for v in obs], nbinsx=min(20, max(5, len(obs) // 4)),
                                         marker_color=SERIES, hovertemplate="%{x}: %{y} postings<extra></extra>"))
            for val in (c["percentile_25"], c["median_salary"], c["percentile_75"]):
                fig.add_vline(x=val / scale, line_dash="dot", line_color="#A1A1AA")
            st.plotly_chart(_layout(fig, x_title=unit, y_title="Postings"), width="stretch")
            st.caption(f"Dotted lines: 25th percentile {fmt_money(c['percentile_25'], cur)} · median "
                       f"{fmt_money(c['median_salary'], cur)} · 75th percentile {fmt_money(c['percentile_75'], cur)}")
        else:
            st.info(f"Only {len(obs)} postings disclosed a usable salary, which is too few to chart.")

    left, right = st.columns(2)
    with left:
        section("Most requested skills (% of postings)")
        sk = brief["skills"][:12]
        if sk:
            st.plotly_chart(_hbar([s["name"] for s in sk], [s["percentage"] for s in sk],
                                  [f"{s['percentage']}% ({s['posting_count']})" for s in sk], "% of relevant postings"),
                            width="stretch")
            st.caption("Job descriptions from the API are short snippets, so these are lower bounds.")
        else:
            st.info("No tracked skills were found in the posting text.")
    with right:
        section("How recently jobs were posted")
        rec = d["recency"]
        if sum(rec.values()) >= MIN_N_FOR_CHART:
            buckets = [b for b in RECENCY_BUCKETS if b in rec]
            fig = go.Figure(go.Bar(x=buckets, y=[rec[b] for b in buckets], marker_color=SERIES,
                                   text=[rec[b] for b in buckets], textposition="outside", cliponaxis=False))
            st.plotly_chart(_layout(fig, y_title="Postings"), width="stretch")
        else:
            st.info("Not enough dated postings to chart recency.")
        sen = {k: v for k, v in d["seniority_distribution"].items() if v}
        if len(sen) > 1:
            section("Seniority (from job titles)")
            fig = go.Figure(go.Bar(x=list(sen), y=list(sen.values()), marker_color="#5B5B66",
                                   text=list(sen.values()), textposition="outside", cliponaxis=False))
            st.plotly_chart(_layout(fig, height=220), width="stretch")

    if c.get("by_employer"):
        section("Median salary by employer (3+ disclosed salaries)")
        st.dataframe(pd.DataFrame([{"Employer": e["employer"], "Median (annual)": fmt_money(e["median"], cur),
                                    "Salaries": e["n"]} for e in c["by_employer"]]),
                     hide_index=True, width="stretch")


# ----------------------------------------------------------------------------- brief
def _insight_card(i: dict):
    with st.container(border=True):
        st.markdown(f"**{esc(i['title'])}** &nbsp;{chip(i['confidence'], i['confidence'])}"
                    f"<span class='ts-mono'>n={i['postings_count']}</span>", unsafe_allow_html=True)
        st.markdown(esc(i["finding"]))
        st.caption(f"Why this confidence: {i['reasoning']}")


def render_brief(brief: dict, postings: list[dict]):
    d, c, r, o, rn = (brief["demand"], brief["compensation"], brief["recommendations"],
                      brief["hiring_outlook"], brief["run_notes"])
    cur = c["currency"]
    if rn["data_source"] == "mock_fixture":
        banner("MOCK TEST RUN: synthetic fixture data, not real market findings.")

    section("Executive summary")
    agent_says(brief["summary"], "Summary")

    left, right = st.columns(2)
    with left:
        section("Demand and volume")
        st.markdown(
            f"- **{d['relevant_postings']}** relevant postings ({d['raw_postings_retrieved']} retrieved) "
            f"{chip(d['confidence'], d['confidence'])}\n"
            f"- **{d['unique_employers']}** employers; top hirers: "
            + (", ".join(f"{esc(e['employer'])} ({e['postings']})" for e in d["top_employers"][:5]) or "n/a") + "\n"
            f"- Posted: " + ", ".join(f"{k}: {v}" for k, v in d["recency"].items()), unsafe_allow_html=True)
    with right:
        section("Compensation")
        if c["median_salary"] is not None:
            st.markdown(
                f"- Median **{fmt_money(c['median_salary'], cur)}** per year {chip(c['confidence'], c['confidence'])}\n"
                f"- Middle 50%: {fmt_money(c['percentile_25'], cur)} – {fmt_money(c['percentile_75'], cur)}\n"
                f"- Range: {fmt_money(c['minimum_salary'], cur)} – {fmt_money(c['maximum_salary'], cur)}\n"
                f"- {c['salary_disclosure_percentage']}% of postings disclose pay ({c['sample_size']} usable)",
                unsafe_allow_html=True)
        else:
            st.markdown("Not enough employer-disclosed salary data to report pay.")
        for n in c["notes"]:
            st.caption(n)

    section("Skills intelligence")
    if brief["skills"]:
        st.dataframe(pd.DataFrame([{"Skill": s["name"], "Postings": s["posting_count"], "% of postings": s["percentage"],
                                    "Confidence": s["confidence"], "Wording seen": ", ".join(s["variants_seen"])}
                                   for s in brief["skills"][:15]]), hide_index=True, width="stretch")
    else:
        st.markdown("No tracked skills found.")

    section("Recommendation")
    st.markdown(f"**{esc(r['suggested_job_title'])}** · {esc(_band(r))} · "
                f"{esc(', '.join(r['priority_skills']) or 'no clear skill signal')}")
    st.caption(r["reasoning"])

    section("Hiring outlook")
    outlook_badge(o["label"], o["explanation"], o["confidence"])
    st.caption(o["caveat"])

    observed = [i for i in brief["insights"] if i["source"] == "observed"]
    interpreted = [i for i in brief["insights"] if i["source"] != "observed"]
    section("Insights from the data")
    cols = st.columns(2)
    for k, i in enumerate(observed):
        with cols[k % 2]:
            _insight_card(i)
    if interpreted:
        section("AI interpretation (based on the figures above, not new data)")
        cols = st.columns(2)
        for k, i in enumerate(interpreted):
            with cols[k % 2]:
                _insight_card(i)

    section("Confidence and limitations")
    st.markdown("\n".join(f"- {esc(x)}" for x in rn["limitations"]))

    section("Download")
    cols = st.columns(4)
    slug = _slug(brief)
    cols[0].download_button("Brief (Markdown)", to_markdown(brief), f"{slug}-brief.md", "text/markdown", width="stretch")
    cols[1].download_button("Brief (JSON)", to_json(brief), f"{slug}-brief.json", "application/json", width="stretch")
    cols[2].download_button("Postings (CSV)", postings_to_csv(postings), f"{slug}-postings.csv", "text/csv", width="stretch")
    cols[3].download_button("Run notes", run_notes_markdown(brief), f"{slug}-run-notes.md", "text/markdown", width="stretch")


# ----------------------------------------------------------------------------- postings
def _salary_text(p: dict) -> str:
    lo, hi, cur = p.get("salary_min"), p.get("salary_max"), p.get("currency")
    if not lo and not hi:
        return "—"
    text = fmt_money(lo or hi, cur) if not (lo and hi) or lo == hi else f"{fmt_money(lo, cur)} – {fmt_money(hi, cur)}"
    return text + (" (estimate)" if p.get("salary_is_predicted") else "")


def render_postings(postings: list[dict], raw_count: int):
    if not postings:
        st.info("No postings.")
        return
    query = st.text_input("Filter postings", placeholder="Search title, company or location",
                          label_visibility="collapsed")
    rows = [{
        "Title": p.get("title"), "Company": p.get("company") or "—", "Location": p.get("location") or "—",
        "Salary": _salary_text(p), "Posted": (p.get("created") or "")[:10] or "—", "Link": p.get("url"),
    } for p in postings]
    df = pd.DataFrame(rows)
    if query:
        mask = df[["Title", "Company", "Location"]].apply(
            lambda col: col.str.contains(query, case=False, na=False, regex=False)).any(axis=1)
        df = df[mask]
    st.caption(f"Showing {len(df)} of {len(postings)} relevant postings ({raw_count} retrieved before "
               "deduplication and filtering). Salaries marked estimate are excluded from pay statistics.")
    st.dataframe(df, hide_index=True, width="stretch",
                 column_config={"Link": st.column_config.LinkColumn("Link", display_text="Open advert")})


# ----------------------------------------------------------------------------- run details
def render_run_details(brief: dict, dot: str, mermaid: str):
    rn = brief["run_notes"]
    cols = st.columns(4)
    cols[0].metric("Searches run", len(rn["queries_executed"]))
    cols[1].metric("Broadening retries", rn["broaden_retries"])
    cols[2].metric("Analysis batches", rn["batches"])
    cols[3].metric("Clarification questions", len(rn["clarification_questions"]))

    left, right = st.columns([3, 2])
    with left:
        section("Agent graph")
        st.caption("Dashed edges are conditional routes; highlighted nodes pause for your input with interrupt().")
        st.graphviz_chart(dot)
    with right:
        section("Your answers")
        if rn["clarification_answers"]:
            for q, a in rn["clarification_answers"].items():
                st.markdown(f"**Q:** {esc(q)}  \n**A:** {esc(a) or '(blank)'}")
        else:
            st.markdown("No questions were needed: the request was judged clear.")
        if rn["assumptions"]:
            st.markdown("**Assumptions:** " + esc("; ".join(rn["assumptions"])))
        st.markdown(f"**Plan edited by you:** {'yes' if rn['plan_edited_by_user'] else 'no'}")
        section("Execution log")
        st.markdown("\n".join(f"{i + 1}. `{e.replace('`', chr(39))}`" for i, e in enumerate(rn["log"])))
        if rn["llm_fallbacks"]:
            section("LLM fallbacks")
            st.markdown("\n".join(f"- {esc(f)}" for f in rn["llm_fallbacks"]))
        if rn["api_errors"]:
            section("API errors")
            st.markdown("\n".join(f"- {esc(f)}" for f in rn["api_errors"]))
        st.caption(f"Thread {rn['thread_id']}")
    with st.expander("Mermaid source of the graph"):
        st.code(mermaid, language="text")
