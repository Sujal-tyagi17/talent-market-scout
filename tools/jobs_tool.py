"""LangChain @tool exposing job search to the LLM.

The tool is provider-agnostic: it calls whatever `JobsProvider` is registered
(Adzuna by default). To add another public jobs API, implement `search_page`
with the same signature/return type and call `set_jobs_provider(...)`.

The tool never raises into the model loop. It returns a structured dict with a
`status` field so the fetch node can record API errors faithfully instead of
replacing them with invented data.
"""
from __future__ import annotations

import logging
from typing import Optional, Protocol

from langchain_core.tools import tool

from agent.schemas import JobPosting
from config.settings import get_settings
from tools.adzuna import AdzunaClient, JobsAPIError

logger = logging.getLogger(__name__)


class JobsProvider(Protocol):
    def search_page(self, *, what: str, where: str, country: str, page: int = 1,
                    results_per_page: int = 50, max_days_old: Optional[int] = None,
                    **filters) -> tuple[list[JobPosting], int]: ...


_provider: Optional[JobsProvider] = None


def set_jobs_provider(provider: Optional[JobsProvider]) -> None:
    global _provider
    _provider = provider


def get_jobs_provider() -> JobsProvider:
    global _provider
    if _provider is None:
        _provider = AdzunaClient()
    return _provider


@tool
def search_jobs(
    role: str,
    location: str,
    country: str,
    page: int = 1,
    pages: int = 1,
    results_per_page: int = 50,
    max_days_old: int = 30,
    employment_type: Optional[str] = None,
) -> dict:
    """Search REAL job postings from the configured jobs API (Adzuna).

    Args:
        role: Job title keywords to search for, e.g. "Data Analyst".
        location: City/region text, e.g. "Bangalore". Use "" for whole country.
        country: Two-letter Adzuna country code, e.g. "in", "us", "gb", "sg".
        page: First results page to fetch (1-based).
        pages: How many consecutive pages to fetch (pagination), 1-3.
        results_per_page: Results per page, max 50.
        max_days_old: Only postings newer than this many days.
        employment_type: Optional: full_time, part_time, contract or permanent.

    Returns a dict with status ("ok" | "empty" | "error"), postings, the API's
    reported total, pages fetched and any error message.
    """
    settings = get_settings()
    pages = max(1, min(int(pages), settings.max_pages_per_query))
    filters = {}
    if employment_type in ("full_time", "part_time", "contract", "permanent"):
        filters[employment_type] = True

    provider = get_jobs_provider()
    postings: list[dict] = []
    total = 0
    fetched = 0
    error: Optional[str] = None
    error_kind: Optional[str] = None
    for p in range(int(page), int(page) + pages):
        try:
            batch, total = provider.search_page(
                what=role, where=location, country=country, page=p,
                results_per_page=results_per_page, max_days_old=max_days_old, **filters,
            )
        except JobsAPIError as exc:
            error, error_kind = str(exc), exc.kind
            logger.warning("search_jobs failed (%s): %s", exc.kind, exc)
            break
        fetched += 1
        postings.extend(pj.model_dump() for pj in batch)
        if len(batch) < results_per_page:  # last page reached
            break

    if error and not postings:
        status = "error"
    elif not postings:
        status = "empty"
    else:
        status = "ok"
    return {
        "status": status,
        "query": f"{role} | {location or '(country-wide)'} | {country} | {max_days_old}d",
        "postings": postings,
        "total_available": total,
        "pages_fetched": fetched,
        "error": error,
        "error_kind": error_kind,
    }
