"""Market dashboard and final brief views."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from services.analysis import RECENCY_BUCKETS, fmt_money
from services.report import postings_to_csv, run_notes_markdown, to_json, to_markdown
from ui.components import agent_says, banner, chip, esc, kpi, outlook_badge, section
from ui.styles import BORDER, MUTED, SERIES

MIN_N_FOR_CHART = 3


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


def render_dashboard(brief: dict):
    d, c, o, rn = brief["demand"], brief["compensation"], brief["hiring_outlook"], brief["run_notes"]
    cur = c["currency"]
    if rn["data_source"] == "mock_fixture":
        banner("MOCK TEST RUN: synthetic fixture data, not real market findings.")

    cols = st.columns(4)
    with cols[0]:
        kpi("Relevant postings", f"{d['relevant_postings']}", f"{d['raw_postings_retrieved']} raw retrieved", d["confidence"])
    with cols[1]:
        kpi("Employers hiring", f"{d['unique_employers']}",
            f"top-5 share {d['employer_concentration_top5_pct']}%" if d["employer_concentration_top5_pct"] is not None else "")
    with cols[2]:
        kpi("Median salary", fmt_money(c["median_salary"], cur) if c["median_salary"] is not None else "n/a",
            f"annual, n={c['sample_size']}", c["confidence"])
    with cols[3]:
        kpi("Salary disclosure", f"{c['salary_disclosure_percentage']:.0f}%",
            f"{c['predicted_salary_count']} estimated salaries excluded")
    st.write("")
    outlook_badge(o["label"], o["explanation"], o["confidence"])
    st.caption(o["caveat"])

    left, right = st.columns(2)
    with left:
        section("Job postings by employer")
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
            for val, name in ((c["percentile_25"], "P25"), (c["median_salary"], "Median"), (c["percentile_75"], "P75")):
                fig.add_vline(x=val / scale, line_dash="dot", line_color="#A1A1AA",
                              annotation_text=name, annotation_font_color=MUTED)
            st.plotly_chart(_layout(fig, x_title=unit, y_title="Postings"), width="stretch")
        else:
            st.info(f"Only {len(obs)} usable salary observations, not enough to chart a distribution.")

    left, right = st.columns(2)
    with left:
        section("Most requested skills (% of postings)")
        sk = brief["skills"][:12]
        if sk:
            st.plotly_chart(_hbar([s["name"] for s in sk], [s["percentage"] for s in sk],
                                  [f"{s['percentage']}% ({s['posting_count']})" for s in sk], "% of relevant postings"),
                            width="stretch")
        else:
            st.info("No tracked skills were found in the posting text.")
    with right:
        section("Posting recency")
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
            section("Demand by seniority (from job titles)")
            fig = go.Figure(go.Bar(x=list(sen), y=list(sen.values()), marker_color="#5B5B66",
                                   text=list(sen.values()), textposition="outside", cliponaxis=False))
            st.plotly_chart(_layout(fig, height=220), width="stretch")

    if c.get("by_employer"):
        section("Median salary by employer (employers with >= 3 disclosed salaries)")
        st.dataframe(pd.DataFrame([{"Employer": e["employer"], "Median (annual)": fmt_money(e["median"], cur),
                                    "Salaries": e["n"]} for e in c["by_employer"]]),
                     hide_index=True, width="stretch")

    section("Search execution")
    cols = st.columns(4)
    cols[0].metric("Queries executed", len(rn["queries_executed"]))
    cols[1].metric("Broadening retries", rn["broaden_retries"])
    cols[2].metric("Analysis batches", rn["batches"])
    cols[3].metric("Narrative", rn["narrative_source"])
    with st.expander("Execution log and fallbacks"):
        st.markdown("\n".join(f"{i + 1}. `{esc(e)}`" for i, e in enumerate(rn["log"])))
        if rn["llm_fallbacks"]:
            st.markdown("**LLM fallbacks**\n" + "\n".join(f"- {esc(f)}" for f in rn["llm_fallbacks"]))
        if rn["api_errors"]:
            st.markdown("**API errors**\n" + "\n".join(f"- {esc(f)}" for f in rn["api_errors"]))


def render_brief(brief: dict, postings: list[dict]):
    d, c, r, o, rn = (brief["demand"], brief["compensation"], brief["recommendations"],
                      brief["hiring_outlook"], brief["run_notes"])
    cur = c["currency"]
    if rn["data_source"] == "mock_fixture":
        banner("MOCK TEST RUN: synthetic fixture data, not real market findings.")

    st.markdown(f"### {esc(brief['role'])} · {esc(brief['location'])}")
    section("Executive summary")
    agent_says(brief["summary"], "Summary" + (" (LLM)" if rn["narrative_source"] == "llm" else " (template)"))

    section("Demand and volume")
    st.markdown(
        f"- **{d['relevant_postings']}** relevant postings ({d['raw_postings_retrieved']} retrieved) "
        f"{chip(d['confidence'], d['confidence'])}\n"
        f"- **{d['unique_employers']}** named employers; top hirers: "
        + ", ".join(f"{esc(e['employer'])} ({e['postings']})" for e in d["top_employers"][:5]) + "\n"
        f"- Recency: " + ", ".join(f"{k}: {v}" for k, v in d["recency"].items()), unsafe_allow_html=True)

    section("Compensation")
    if c["median_salary"] is not None:
        st.markdown(
            f"- Median **{fmt_money(c['median_salary'], cur)}**/year {chip(c['confidence'], c['confidence'])}\n"
            f"- Middle 50%: {fmt_money(c['percentile_25'], cur)} - {fmt_money(c['percentile_75'], cur)}\n"
            f"- Range: {fmt_money(c['minimum_salary'], cur)} - {fmt_money(c['maximum_salary'], cur)}\n"
            f"- Disclosure: {c['salary_disclosure_percentage']}% of postings (usable n={c['sample_size']})",
            unsafe_allow_html=True)
    else:
        st.markdown("Not enough employer-disclosed salary data to report statistics.")
    for n in c["notes"]:
        st.caption(n)

    section("Skills intelligence")
    if brief["skills"]:
        st.dataframe(pd.DataFrame([{"Skill": s["name"], "Postings": s["posting_count"], "% of postings": s["percentage"],
                                    "Confidence": s["confidence"], "Variants seen": ", ".join(s["variants_seen"])}
                                   for s in brief["skills"][:15]]), hide_index=True, width="stretch")
    else:
        st.markdown("No tracked skills found.")

    section("Recommendations")
    band = (f"{fmt_money(r['recommended_salary_min'], r['currency'])} - {fmt_money(r['recommended_salary_max'], r['currency'])} / year"
            if r["recommended_salary_min"] is not None else "No band (insufficient salary data)")
    cols = st.columns(3)
    with cols[0]:
        kpi("Advert title", r["suggested_job_title"])
    with cols[1]:
        kpi("Salary band", band)
    with cols[2]:
        kpi("Priority skills", ", ".join(r["priority_skills"][:4]) or "n/a")
    st.caption(r["reasoning"])

    section("Hiring outlook")
    outlook_badge(o["label"], o["explanation"], o["confidence"])
    st.caption(o["caveat"])

    section("Insights")
    for i in brief["insights"]:
        tag = "observed" if i["source"] == "observed" else "LLM interpretation"
        st.markdown(f"**{esc(i['title'])}** {chip(i['confidence'], i['confidence'])}{chip(tag)} "
                    f"<span class='ts-mono'>n={i['postings_count']}</span><br>{esc(i['finding'])}<br>"
                    f"<span class='ts-mono'>why: {esc(i['reasoning'])}</span>", unsafe_allow_html=True)

    section("Confidence and limitations")
    st.markdown("\n".join(f"- {esc(x)}" for x in rn["limitations"]))

    section("Run notes")
    if rn["clarification_answers"]:
        for q, a in rn["clarification_answers"].items():
            st.markdown(f"- **Q:** {esc(q)}  \n  **A:** {esc(a) or '(blank)'}")
    else:
        st.markdown("- No clarification needed: the request was judged clear.")
    st.markdown(f"- Assumptions: {esc('; '.join(rn['assumptions']) or 'none')}\n"
                f"- Plan edited by user: {rn['plan_edited_by_user']}\n"
                f"- Broadening retries: {rn['broaden_retries']}\n"
                f"- Postings analysed: {rn['postings_analysed']} (retrieved {rn['postings_retrieved']})\n"
                f"- Thread: `{esc(rn['thread_id'])}`")

    section("Downloads")
    slug = f"{brief['role']}-{brief['location']}".lower().replace(" ", "-").replace(",", "")
    cols = st.columns(4)
    cols[0].download_button("JSON report", to_json(brief), f"{slug}-brief.json", "application/json", width="stretch")
    cols[1].download_button("Markdown report", to_markdown(brief), f"{slug}-brief.md", "text/markdown", width="stretch")
    cols[2].download_button("Postings CSV", postings_to_csv(postings), f"{slug}-postings.csv", "text/csv", width="stretch")
    cols[3].download_button("Run notes", run_notes_markdown(brief), f"{slug}-run-notes.md", "text/markdown", width="stretch")


def render_postings(postings: list[dict]):
    if not postings:
        st.info("No postings.")
        return
    df = pd.DataFrame(postings)
    cols = [c for c in ["title", "company", "location", "salary_min", "salary_max", "salary_is_predicted",
                        "currency", "created", "url", "query"] if c in df.columns]
    st.dataframe(df[cols], hide_index=True, width="stretch",
                 column_config={"url": st.column_config.LinkColumn("url", display_text="open")})
