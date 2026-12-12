"""Batch analysis, merging, confidence scoring and hiring outlook.

`analyze_batch` runs per batch (<= BATCH_SIZE postings) and returns RAW
observations, not summary statistics. `merge_batches` then computes every final
statistic from the pooled observations, so batch medians are never added or
averaged, and skills/employers are counted once per posting.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Optional

import numpy as np

from config.settings import Settings
from services.salary import normalise_posting_salary, round_salary
from services.skills import extract_skills, posting_text, skill_frequencies
from tools.deduplication import normalize_company, normalize_text, seniority_of

RECENCY_BUCKETS = ["0-7 days", "8-14 days", "15-30 days", "31+ days", "unknown"]


# ----------------------------------------------------------------------------- helpers
def recency_bucket(created: Optional[str], now: datetime) -> str:
    if not created:
        return "unknown"
    try:
        ts = datetime.fromisoformat(created.replace("Z", "+00:00"))
    except ValueError:
        return "unknown"
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    days = (now - ts).days
    if days <= 7:
        return "0-7 days"
    if days <= 14:
        return "8-14 days"
    if days <= 30:
        return "15-30 days"
    return "31+ days"


def display_company(p: dict) -> str:
    return (p.get("company") or "").strip() or "Undisclosed employer"


def skills_excluding_employer(skills: dict[str, list[str]], company: Optional[str]) -> dict[str, list[str]]:
    """Drop skills whose name is part of the employer's name (e.g. "Oracle" in Oracle Corporation's
    own postings), since the description mentioning the company is not a skill requirement."""
    company_tokens = set(normalize_text(company).split()) if company else set()
    if not company_tokens:
        return skills
    return {name: raws for name, raws in skills.items()
            if not (set(normalize_text(name).split()) <= company_tokens)}


# ----------------------------------------------------------------------------- batch
def analyze_batch(batch_id: int, postings: list[dict], target_currency: str, settings: Settings,
                  now: Optional[datetime] = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    employers: Counter = Counter()
    employer_display: dict[str, str] = {}
    recency: Counter = Counter()
    seniority: Counter = Counter()
    observations: list[dict] = []
    salary_status: Counter = Counter()
    skill_hits: dict[str, dict[str, list[str]]] = {}

    for p in postings:
        key = normalize_company(p.get("company")) or "undisclosed"
        employers[key] += 1
        employer_display.setdefault(key, display_company(p))
        recency[recency_bucket(p.get("created"), now)] += 1
        seniority[seniority_of(p.get("title", ""))] += 1

        obs, status = normalise_posting_salary(p, target_currency, settings)
        salary_status[status] += 1
        if obs:
            observations.append(obs.to_dict())

        skill_hits[str(p.get("id"))] = skills_excluding_employer(extract_skills(posting_text(p)), p.get("company"))

    return {
        "batch_id": batch_id,
        "n": len(postings),
        "posting_ids": [str(p.get("id")) for p in postings],
        "employers": dict(employers),
        "employer_display": employer_display,
        "recency": dict(recency),
        "seniority": dict(seniority),
        "salary_observations": observations,
        "salary_status": dict(salary_status),
        "skill_hits": skill_hits,
    }


# ----------------------------------------------------------------------------- confidence
def confidence_label(n: int, coverage: float, settings: Settings, consistent: bool = True) -> tuple[str, str]:
    hi, med = settings.high_conf_min_n, settings.medium_conf_min_n
    if n >= hi and coverage >= 0.6 and consistent:
        return "High", f"n={n} (>= {hi}), coverage {coverage:.0%} (>= 60%), consistent evidence"
    if n >= med and coverage >= 0.3:
        why = [f"n={n}"]
        if n < hi:
            why.append(f"below {hi} for High")
        if coverage < 0.6:
            why.append(f"coverage {coverage:.0%} below 60%")
        if not consistent:
            why.append("dispersed/inconsistent values")
        return "Medium", ", ".join(why)
    why = [f"n={n}" + (f" (< {med})" if n < med else ""), f"coverage {coverage:.0%}"]
    return "Low", ", ".join(why) + "; treat as indicative only"


def _rank(label: str) -> int:
    return {"Low": 0, "Medium": 1, "High": 2}[label]


def _min_label(*labels: str) -> str:
    return min(labels, key=_rank)


# ----------------------------------------------------------------------------- merge
def merge_batches(batch_results: list[dict], *, target_currency: str, raw_count: int,
                  target_postings: int, settings: Settings) -> dict[str, Any]:
    batches = sorted(batch_results, key=lambda b: b["batch_id"])
    seen_ids: set[str] = set()
    for b in batches:
        overlap = seen_ids & set(b["posting_ids"])
        if overlap:
            raise ValueError(f"posting ids appear in more than one batch: {sorted(overlap)[:3]}")
        seen_ids |= set(b["posting_ids"])
    n = len(seen_ids)

    employers: Counter = Counter()
    display: dict[str, str] = {}
    recency: Counter = Counter()
    seniority: Counter = Counter()
    status: Counter = Counter()
    observations: list[dict] = []
    per_posting_skills: list[dict[str, list[str]]] = []
    for b in batches:
        employers.update(b["employers"])
        for k, v in b["employer_display"].items():
            display.setdefault(k, v)
        recency.update(b["recency"])
        seniority.update(b["seniority"])
        status.update(b["salary_status"])
        observations.extend(b["salary_observations"])
        per_posting_skills.extend(b["skill_hits"].values())

    # ---------------- demand
    named = {k: v for k, v in employers.items() if k != "undisclosed"}
    top = sorted(named.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    top5_share = round(100 * sum(v for _, v in top[:5]) / n, 1) if n else None
    demand_conf, demand_why = confidence_label(n, 1.0, settings)
    demand = {
        "relevant_postings": n,
        "raw_postings_retrieved": raw_count,
        "unique_employers": len(named),
        "top_employers": [{"employer": display[k], "postings": v} for k, v in top],
        "recency": {b: recency.get(b, 0) for b in RECENCY_BUCKETS if recency.get(b, 0)},
        "seniority_distribution": dict(seniority),
        "employer_concentration_top5_pct": top5_share,
        "confidence": demand_conf,
        "_confidence_reason": demand_why,
    }

    # ---------------- compensation (pooled observations, never batch medians)
    mids = np.array([o["annual_mid"] for o in observations], dtype=float)
    disclosed = n - status.get("missing", 0) - status.get("predicted", 0)
    disclosure_pct = round(100 * disclosed / n, 1) if n else 0.0
    notes = []
    if status.get("predicted"):
        notes.append(f"{status['predicted']} postings carried Adzuna-estimated salaries; excluded as not employer-disclosed.")
    for reason in ("inconsistent", "currency_unconvertible", "implausible"):
        if status.get(reason):
            notes.append(f"{status[reason]} disclosed salaries excluded ({reason.replace('_', ' ')}).")
    inferred = sum(1 for o in observations if o["period_inferred"])
    if inferred:
        notes.append(f"Pay period inferred from magnitude for {inferred} of {len(observations)} salaries (no explicit period in text).")
    periods = Counter(o["source_period"] for o in observations)
    if len(periods) > 1:
        notes.append("Source pay periods: " + ", ".join(f"{k} {v}" for k, v in periods.items()) + "; all converted to annual.")

    comp: dict[str, Any] = {
        "currency": target_currency,
        "salary_period": "annual",
        "salary_disclosure_percentage": disclosure_pct,
        "sample_size": int(len(mids)),
        "excluded_salary_count": int(sum(status.get(r, 0) for r in ("inconsistent", "currency_unconvertible", "implausible"))),
        "predicted_salary_count": int(status.get("predicted", 0)),
        "observations": [float(x) for x in mids],
        "notes": notes,
        "by_employer": [],
    }
    if len(mids):
        p25, p50, p75 = np.percentile(mids, [25, 50, 75])
        comp.update(
            minimum_salary=float(min(o["annual_min"] for o in observations)),
            maximum_salary=float(max(o["annual_max"] for o in observations)),
            median_salary=float(p50), percentile_25=float(p25), percentile_75=float(p75),
        )
        consistent = bool(p50 > 0 and (p75 - p25) / p50 < 1.0)
        comp_conf, comp_why = confidence_label(len(mids), disclosure_pct / 100, settings, consistent)
        by_emp: dict[str, list[float]] = {}
        for o in observations:
            by_emp.setdefault(o.get("company") or "Undisclosed employer", []).append(o["annual_mid"])
        comp["by_employer"] = sorted(
            [{"employer": e, "median": float(np.median(v)), "n": len(v)} for e, v in by_emp.items() if len(v) >= 3],
            key=lambda d: -d["n"],
        )[:8]
    else:
        comp.update(minimum_salary=None, maximum_salary=None, median_salary=None,
                    percentile_25=None, percentile_75=None)
        comp_conf, comp_why = "Low", "no usable employer-disclosed salaries"
        notes.append("No usable salary observations: salary statistics are not reported.")
    comp["confidence"] = comp_conf
    comp["_confidence_reason"] = comp_why

    # ---------------- skills (once per posting)
    freqs = skill_frequencies(per_posting_skills, n)
    skills = []
    for f in freqs[:20]:
        c = f["posting_count"]
        if n >= settings.high_conf_min_n and c >= 10:
            label = "Medium"  # capped: API descriptions are truncated snippets
        elif n >= settings.medium_conf_min_n and c >= 5:
            label = "Medium"
        else:
            label = "Low"
        skills.append({**f, "confidence": label})
    skills_per_posting = [len(s) for s in per_posting_skills]
    avg_skills = float(np.mean(skills_per_posting)) if skills_per_posting else 0.0

    analysis = {
        "demand": demand,
        "compensation": comp,
        "skills": skills,
        "avg_skills_per_posting": round(avg_skills, 2),
        "postings_with_no_tracked_skill": sum(1 for s in skills_per_posting if s == 0),
        "target_postings": target_postings,
        "batches": len(batches),
    }
    analysis["hiring_outlook"] = hiring_outlook(analysis, settings)
    analysis["insights"] = observed_insights(analysis, settings)
    analysis["recommended_band"] = recommended_band(comp)
    return analysis


# ----------------------------------------------------------------------------- outlook
def hiring_outlook(analysis: dict, settings: Settings) -> dict:
    """Transparent, rule-based demand-side score (0-6).

    demand vs target (0-2) + employer breadth (0-2) + recency (0-1) + skill-combination breadth (0-1).
    <=2 Favourable, 3-4 Competitive, >=5 Hard to fill.
    """
    d = analysis["demand"]
    n = d["relevant_postings"]
    target = max(analysis["target_postings"], 1)
    ratio = n / target
    s_demand = 2 if ratio >= 1 else 1 if ratio >= 0.5 else 0
    emp = d["unique_employers"]
    s_emp = 2 if emp >= 25 else 1 if emp >= 10 else 0
    fresh = d["recency"].get("0-7 days", 0) + d["recency"].get("8-14 days", 0)
    fresh_share = fresh / n if n else 0
    s_recent = 1 if fresh_share >= 0.5 else 0
    avg_sk = analysis["avg_skills_per_posting"]
    s_skills = 1 if avg_sk >= 4 else 0
    score = s_demand + s_emp + s_recent + s_skills
    label = "Favourable" if score <= 2 else "Competitive" if score <= 4 else "Hard to fill"
    conf, why = confidence_label(n, 1.0, settings)
    explanation = (
        f"{n} relevant postings from {emp} employers, {fresh_share:.0%} posted in the last 14 days, "
        f"~{avg_sk:.1f} tracked skills per posting (score {score}/6)."
    )
    return {
        "label": label,
        "explanation": explanation,
        "confidence": _min_label(conf, "Medium"),  # demand-side only, never High
        "signals": {
            "relevant_postings": n, "target_postings": target, "unique_employers": emp,
            "share_last_14_days": round(fresh_share, 3), "avg_skills_per_posting": avg_sk,
            "score": score,
        },
        "_confidence_reason": why + "; capped at Medium because postings show demand, not candidate supply",
    }


# ----------------------------------------------------------------------------- insights
def observed_insights(a: dict, settings: Settings) -> list[dict]:
    d, c, skills = a["demand"], a["compensation"], a["skills"]
    n = d["relevant_postings"]
    out = []
    small = n < settings.medium_conf_min_n
    out.append({
        "title": "Demand volume",
        "finding": (f"{n} relevant postings after deduplication and filtering "
                    f"({d['raw_postings_retrieved']} raw results retrieved)."
                    + (" Small sample: treat all findings as indicative." if small else "")),
        "confidence": d["confidence"], "postings_count": n,
        "reasoning": d["_confidence_reason"], "source": "observed",
    })
    if d["top_employers"]:
        top = d["top_employers"][0]
        out.append({
            "title": "Hiring employers",
            "finding": (f"{d['unique_employers']} named employers; top hirer {top['employer']} with "
                        f"{top['postings']} postings; top-5 employers hold {d['employer_concentration_top5_pct']}% of postings."),
            "confidence": d["confidence"], "postings_count": n,
            "reasoning": d["_confidence_reason"], "source": "observed",
        })
    recent = d["recency"].get("0-7 days", 0)
    out.append({
        "title": "Posting recency",
        "finding": f"{recent} of {n} postings ({(recent / n if n else 0):.0%}) were posted in the last 7 days.",
        "confidence": _min_label(d["confidence"], "Medium") if d["recency"].get("unknown") else d["confidence"],
        "postings_count": n, "reasoning": d["_confidence_reason"], "source": "observed",
    })
    if c["median_salary"] is not None:
        cur = c["currency"]
        out.append({
            "title": "Compensation",
            "finding": (f"Median {fmt_money(c['median_salary'], cur)}/year; middle 50% "
                        f"{fmt_money(c['percentile_25'], cur)}-{fmt_money(c['percentile_75'], cur)}; "
                        f"{c['salary_disclosure_percentage']}% of postings disclose pay."),
            "confidence": c["confidence"], "postings_count": c["sample_size"],
            "reasoning": c["_confidence_reason"], "source": "observed",
        })
    else:
        out.append({
            "title": "Compensation",
            "finding": "Not enough employer-disclosed salary data to report a salary range.",
            "confidence": "Low", "postings_count": 0,
            "reasoning": c["_confidence_reason"], "source": "observed",
        })
    if skills:
        top3 = ", ".join(f"{s['name']} ({s['percentage']}%)" for s in skills[:3])
        out.append({
            "title": "Most requested skills",
            "finding": f"Top skills: {top3}.",
            "confidence": skills[0]["confidence"], "postings_count": n,
            "reasoning": ("Counted once per posting via a fixed normalisation dictionary; API descriptions are "
                          "truncated snippets, so frequencies are lower bounds (confidence capped at Medium)."),
            "source": "observed",
        })
    return out


def recommended_band(comp: dict) -> dict:
    if comp["median_salary"] is None or comp["sample_size"] < 5:
        return {"min": None, "max": None,
                "reason": "Fewer than 5 usable salary observations; no salary band recommended."}
    cur = comp["currency"]
    return {
        "min": round_salary(comp["percentile_25"], cur),
        "max": round_salary(comp["percentile_75"], cur),
        "reason": (f"Middle 50% (P25-P75) of {comp['sample_size']} employer-disclosed salaries, "
                   "rounded; positions the offer at market without overpaying."),
    }


def fmt_money(v: Optional[float], currency: Optional[str]) -> str:
    if v is None:
        return "n/a"
    cur = currency or ""
    if cur == "INR":
        if v >= 100_000:
            return f"INR {v / 100_000:.1f} L"
        return f"INR {v:,.0f}"
    return f"{cur} {v:,.0f}".strip()
