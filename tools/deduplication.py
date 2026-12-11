"""Deduplication and relevance filtering of retrieved postings.

Dedup keys (a posting is a duplicate if ANY key was already seen):
  1. normalised job URL (scheme/host/path, tracking query stripped) or API id
  2. (normalised title, normalised employer, normalised location)

Relevance: a posting is kept when its title contains every core token of at
least one planned title variant (after abbreviation expansion), and it does
not contradict the requested seniority. Location filtering is delegated to the
API's `where` parameter; we do not second-guess it with brittle string checks.

Every kept or dropped posting keeps its original URL for traceability.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional
from urllib.parse import urlsplit

COMPANY_SUFFIXES = {
    "ltd", "limited", "pvt", "private", "inc", "llc", "llp", "plc", "corp", "corporation",
    "co", "company", "gmbh", "pte", "technologies", "technology", "solutions", "services",
    "india", "group",
}
SENIORITY_WORDS = {
    "junior", "jr", "senior", "sr", "lead", "principal", "staff", "head", "chief", "director",
    "intern", "internship", "trainee", "graduate", "entry", "level", "associate", "mid", "i",
    "ii", "iii", "iv", "manager", "fresher", "vp",
}
STOPWORDS = {"and", "of", "the", "for", "in", "at", "with", "to", "a", "an", "-", "&", "/"}
ABBREVIATIONS = {
    "bi": "business intelligence",
    "ml": "machine learning",
    "ai": "artificial intelligence",
    "qa": "quality assurance",
    "ui": "user interface",
    "ux": "user experience",
    "swe": "software engineer",
    "sde": "software development engineer",
    "devops": "devops",
}
SENIOR_MARKERS = {"senior", "sr", "lead", "principal", "staff", "head", "director", "chief", "vp", "manager"}
JUNIOR_MARKERS = {"junior", "jr", "intern", "internship", "trainee", "graduate", "entry", "fresher"}


def normalize_text(text: Optional[str]) -> str:
    if not text:
        return ""
    text = text.lower()
    text = re.sub(r"[^a-z0-9+#]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_company(name: Optional[str]) -> str:
    tokens = [t for t in normalize_text(name).split() if t not in COMPANY_SUFFIXES]
    return " ".join(tokens)


def normalize_url(url: Optional[str]) -> str:
    if not url:
        return ""
    parts = urlsplit(url)
    return f"{parts.netloc.lower()}{parts.path.rstrip('/')}"


def title_tokens(title: str) -> set[str]:
    text = normalize_text(title)
    for abbr, full in ABBREVIATIONS.items():
        text = re.sub(rf"\b{abbr}\b", full, text)
    return {t for t in text.split() if t not in STOPWORDS}


def core_tokens(title: str) -> set[str]:
    return title_tokens(title) - SENIORITY_WORDS


def seniority_of(title: str) -> str:
    toks = set(normalize_text(title).split())
    if toks & JUNIOR_MARKERS:
        return "junior"
    if toks & SENIOR_MARKERS:
        return "senior"
    return "unspecified"


def dedupe(postings: Iterable[dict]) -> tuple[list[dict], int]:
    seen_urls: set[str] = set()
    seen_ids: set[str] = set()
    seen_keys: set[tuple[str, str, str]] = set()
    kept: list[dict] = []
    dropped = 0
    for p in postings:
        url_key = normalize_url(p.get("url"))
        id_key = str(p.get("id") or "")
        combo = (normalize_text(p.get("title")), normalize_company(p.get("company")),
                 normalize_text(p.get("location")))
        if (url_key and url_key in seen_urls) or (id_key and id_key in seen_ids) or combo in seen_keys:
            dropped += 1
            continue
        if url_key:
            seen_urls.add(url_key)
        if id_key:
            seen_ids.add(id_key)
        seen_keys.add(combo)
        kept.append(p)
    return kept, dropped


def requested_seniority(seniority: Optional[str]) -> Optional[str]:
    if not seniority:
        return None
    s = normalize_text(seniority)
    if any(w in s.split() for w in ("junior", "jr", "entry", "intern", "graduate", "trainee", "fresher")):
        return "junior"
    if any(w in s.split() for w in ("senior", "sr", "lead", "principal", "staff")):
        return "senior"
    return None


def is_relevant(posting: dict, titles: list[str], seniority: Optional[str]) -> tuple[bool, str]:
    ptoks = title_tokens(posting.get("title", ""))
    matched = any(core and core <= ptoks for core in (core_tokens(t) for t in titles))
    if not matched:
        return False, "title_mismatch"
    want = requested_seniority(seniority)
    have = seniority_of(posting.get("title", ""))
    if want == "junior" and have == "senior":
        return False, "seniority_mismatch"
    if want == "senior" and have == "junior":
        return False, "seniority_mismatch"
    return True, "ok"


def filter_relevant(postings: list[dict], titles: list[str], seniority: Optional[str]) -> tuple[list[dict], dict[str, int]]:
    kept, reasons = [], {"title_mismatch": 0, "seniority_mismatch": 0}
    for p in postings:
        ok, reason = is_relevant(p, titles, seniority)
        if ok:
            kept.append(p)
        else:
            reasons[reason] += 1
    return kept, reasons
