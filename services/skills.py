"""Deterministic skill extraction with a single normalisation dictionary.

Each canonical skill maps to regex variants. Matching runs on title +
description; a skill is counted AT MOST ONCE per posting, and the raw text
that matched is preserved for traceability (e.g. "PowerBI" -> "Power BI").

Deterministic extraction (rather than LLM extraction) is deliberate: counts are
reproducible, testable and auditable. The trade-off is coverage: skills not in
the dictionary are not counted. See docs/writeup.md.
"""
from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache
from typing import Iterable

SKILL_VARIANTS: dict[str, list[str]] = {
    # data / analytics
    "SQL": [r"\bsql\b", r"\bt-sql\b", r"\btsql\b", r"\bpl/sql\b"],
    "Python": [r"\bpython\b"],
    "R": [r"\bR programming\b", r"\bRStudio\b", r"\bR language\b", r"(?:python|sql|sas)\s*(?:,|/|and|or)\s*R\b"],
    "Excel": [r"\bms[- ]?excel\b", r"\bmicrosoft excel\b", r"\bexcel\b", r"\badvanced excel\b"],
    "Power BI": [r"\bpower ?bi\b"],
    "Tableau": [r"\btableau\b"],
    "Looker": [r"\blooker\b"],
    "Statistics": [r"\bstatistic(?:s|al)\b"],
    "Machine Learning": [r"\bmachine learning\b", r"\bml models?\b"],
    "Data Visualization": [r"\bdata visuali[sz]ation\b", r"\bdashboards?\b"],
    "ETL": [r"\betl\b", r"\belt\b", r"\bdata pipelines?\b"],
    "Pandas": [r"\bpandas\b"],
    "Spark": [r"\bapache spark\b", r"\bpyspark\b", r"\bspark\b"],
    "Snowflake": [r"\bsnowflake\b"],
    "BigQuery": [r"\bbig ?query\b"],
    "PostgreSQL": [r"\bpostgres(?:ql)?\b"],
    "MySQL": [r"\bmysql\b"],
    "Oracle": [r"\boracle\b"],
    "MongoDB": [r"\bmongo ?db\b"],
    "SAS": [r"\bsas\b"],
    "Google Analytics": [r"\bgoogle analytics\b", r"\bga4\b"],
    "A/B Testing": [r"\ba/b test(?:ing)?\b", r"\bab testing\b", r"\bexperimentation\b"],
    # software
    "Java": [r"\bjava\b(?!\s*script)"],
    "JavaScript": [r"\bjavascript\b", r"\bjs\b"],
    "TypeScript": [r"\btypescript\b"],
    "React": [r"\breact(?:\.?js)?\b"],
    "Node.js": [r"\bnode(?:\.?js)?\b"],
    "C++": [r"\bc\+\+"],
    "C#": [r"\bc#", r"\.net\b", r"\bdotnet\b"],
    "Go": [r"\bgolang\b"],
    "AWS": [r"\baws\b", r"\bamazon web services\b"],
    "Azure": [r"\bazure\b"],
    "GCP": [r"\bgcp\b", r"\bgoogle cloud\b"],
    "Docker": [r"\bdocker\b"],
    "Kubernetes": [r"\bkubernetes\b", r"\bk8s\b"],
    "Git": [r"\bgit\b", r"\bgithub\b", r"\bgitlab\b"],
    "REST APIs": [r"\brest(?:ful)? apis?\b", r"\brestful\b"],
    "Linux": [r"\blinux\b", r"\bunix\b"],
    "CI/CD": [r"\bci/cd\b", r"\bcontinuous integration\b", r"\bjenkins\b"],
    "Agile": [r"\bagile\b", r"\bscrum\b"],
    # engineering disciplines
    "AutoCAD": [r"\bauto ?cad\b"],
    "Civil 3D": [r"\bcivil ?3d\b"],
    "Revit": [r"\brevit\b"],
    "SolidWorks": [r"\bsolid ?works\b"],
    "CATIA": [r"\bcatia\b"],
    "ANSYS": [r"\bansys\b"],
    "MATLAB": [r"\bmatlab\b"],
    "GD&T": [r"\bgd&t\b", r"\bgeometric dimensioning\b"],
    "PLC": [r"\bplcs?\b", r"\bprogrammable logic\b"],
    "PE License": [r"\bp\.?e\.? licen[sc]e\b", r"\bprofessional engineer\b", r"\bpe certification\b"],
    "Project Management": [r"\bproject management\b", r"\bpmp\b"],
    # business
    "Stakeholder Management": [r"\bstakeholders?\b"],
    "Communication": [r"\bcommunication skills\b", r"\bcommunicat(?:e|ion)\b"],
    "SAP": [r"\bsap\b"],
    "Salesforce": [r"\bsalesforce\b"],
    "Jira": [r"\bjira\b"],
}


@lru_cache(maxsize=1)
def _compiled() -> list[tuple[str, list[re.Pattern]]]:
    out = []
    for canonical, variants in SKILL_VARIANTS.items():
        flags = 0 if canonical == "R" else re.IGNORECASE
        out.append((canonical, [re.compile(v, flags) for v in variants]))
    return out


def normalise_skill_name(raw: str) -> str:
    """Map a free-text skill (e.g. from an LLM) onto the canonical dictionary."""
    for canonical, patterns in _compiled():
        if raw.strip().lower() == canonical.lower() or any(p.fullmatch(raw.strip()) for p in patterns):
            return canonical
    return raw.strip()


def extract_skills(text: str) -> dict[str, list[str]]:
    """Return {canonical_skill: [raw variants matched]} for one posting."""
    found: dict[str, list[str]] = {}
    for canonical, patterns in _compiled():
        raws = []
        for p in patterns:
            raws.extend(m.group(0) for m in p.finditer(text or ""))
        if raws:
            found[canonical] = sorted(set(r.strip() for r in raws))
    return found


def posting_text(posting: dict) -> str:
    return f"{posting.get('title', '')}\n{posting.get('description', '')}"


def skill_frequencies(per_posting: Iterable[dict[str, list[str]]], total_postings: int) -> list[dict]:
    """Count each skill once per posting. Returns sorted dicts with count and %."""
    counts: Counter = Counter()
    variants: dict[str, set[str]] = {}
    for skills in per_posting:
        for name, raws in skills.items():
            counts[name] += 1
            variants.setdefault(name, set()).update(raws)
    if total_postings <= 0:
        return []
    return [
        {
            "name": name,
            "posting_count": c,
            "percentage": round(100 * c / total_postings, 1),
            "variants_seen": sorted(variants[name]),
        }
        for name, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
