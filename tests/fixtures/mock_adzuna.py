"""SYNTHETIC Adzuna-shaped responses for tests and clearly-labelled mock runs.

Nothing here is real market data. Employers are named "Mock Employer NN" and
URLs point to example.invalid so a mock result can never be mistaken for a
real posting. Used ONLY by tests and by `scripts/run_sample.py --mock`.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Optional

from tools.adzuna import COUNTRY_CURRENCY, JobsAPIError, parse_posting

SKILL_SNIPPETS = {
    "analyst": ["SQL", "Python", "Excel", "Power BI", "Tableau", "MS Excel", "PowerBI", "statistics",
                "dashboards", "stakeholders", "communication skills", "Postgres"],
    "engineer": ["AutoCAD", "Civil 3D", "PE license", "project management", "MATLAB", "Revit",
                 "stakeholders", "SolidWorks", "Python", "communication skills"],
    "developer": ["Python", "AWS", "Docker", "REST APIs", "Git", "SQL", "Kubernetes", "React"],
}
SALARY_BASE = {"INR": (300_000, 900_000), "USD": (60_000, 130_000), "GBP": (30_000, 70_000)}


def make_raw_result(i: int, what: str, country: str, rng: random.Random, now: datetime) -> dict:
    family = next((k for k in SKILL_SNIPPETS if k in what.lower()), "developer")
    skills = rng.sample(SKILL_SNIPPETS[family], k=min(4, len(SKILL_SNIPPETS[family])))
    cur = COUNTRY_CURRENCY.get(country, "USD")
    lo_base, hi_base = SALARY_BASE.get(cur, (50_000, 100_000))
    r = rng.random()
    salary: dict = {}
    if r < 0.55:  # employer-disclosed annual
        lo = rng.randint(lo_base, hi_base)
        salary = {"salary_min": lo, "salary_max": int(lo * rng.uniform(1.1, 1.4)), "salary_is_predicted": "0"}
    elif r < 0.65:  # adzuna-estimated
        salary = {"salary_min": rng.randint(lo_base, hi_base), "salary_is_predicted": "1"}
    title = what if i % 3 else f"{what} - {rng.choice(['Reporting', 'Operations', 'Analytics'])}"
    return {
        "id": f"mock-{abs(hash((what, i))) % 10**9}",
        "title": title,
        "company": {"display_name": f"Mock Employer {rng.randint(1, 30):02d}"},
        "location": {"display_name": "Mock City", "area": ["Mock Region", "Mock City"]},
        "description": f"Synthetic posting. Requires {', '.join(skills)}.",
        "created": (now - timedelta(days=rng.randint(0, 40))).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "redirect_url": f"https://example.invalid/mock/{what.replace(' ', '-').lower()}/{i}",
        "contract_time": "full_time",
        **salary,
    }


class MockAdzunaProvider:
    """Implements the JobsProvider protocol with deterministic synthetic data."""

    def __init__(self, per_query: int = 40, seed: int = 7, fail_with: Optional[str] = None,
                 empty_queries: tuple[str, ...] = ()):
        self.per_query = per_query
        self.seed = seed
        self.fail_with = fail_with
        self.empty_queries = {q.lower() for q in empty_queries}
        self.calls: list[dict] = []

    def search_page(self, *, what, where, country, page=1, results_per_page=50, max_days_old=None, **filters):
        self.calls.append({"what": what, "where": where, "country": country, "page": page,
                           "max_days_old": max_days_old, **filters})
        if self.fail_with:
            raise JobsAPIError(self.fail_with, f"simulated {self.fail_with}")
        if what.lower() in self.empty_queries:
            return [], 0
        rng = random.Random(f"{self.seed}-{what}-{country}")
        now = datetime.now(timezone.utc)
        start = (page - 1) * results_per_page
        end = min(start + results_per_page, self.per_query)
        raws = [make_raw_result(i, what, country, rng, now) for i in range(self.per_query)][start:end]
        return [p for p in (parse_posting(r, country=country, query=what) for r in raws) if p], self.per_query
