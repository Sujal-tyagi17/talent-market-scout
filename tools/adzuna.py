"""Adzuna Jobs API client (https://developer.adzuna.com/).

Endpoint: GET {base}/{country}/search/{page}?app_id=..&app_key=..&what=..&where=..

Design notes
* Bounded retries with exponential backoff on 429 / 5xx / timeouts.
* 4xx other than 429 are not retried (bad credentials, bad params).
* Errors are raised as `JobsAPIError` with a machine-readable `kind`; callers
  decide what to do. Nothing here ever invents a posting.
* API keys are only ever placed in query params of the outgoing request and are
  scrubbed from every error message.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Optional

import requests

from agent.schemas import JobPosting
from config.settings import Settings, get_settings

logger = logging.getLogger(__name__)

# Countries Adzuna serves, with the currency its salaries are quoted in.
COUNTRY_CURRENCY: dict[str, str] = {
    "at": "EUR", "au": "AUD", "be": "EUR", "br": "BRL", "ca": "CAD", "ch": "CHF",
    "de": "EUR", "es": "EUR", "fr": "EUR", "gb": "GBP", "in": "INR", "it": "EUR",
    "mx": "MXN", "nl": "EUR", "nz": "NZD", "pl": "PLN", "sg": "SGD", "us": "USD",
    "za": "ZAR",
}

# Best-effort lookup used when the LLM is unavailable or returns an unsupported
# country. Keys are lower-case location tokens.
LOCATION_COUNTRY_HINTS: dict[str, str] = {
    "india": "in", "bangalore": "in", "bengaluru": "in", "mumbai": "in", "delhi": "in",
    "new delhi": "in", "hyderabad": "in", "pune": "in", "chennai": "in", "gurgaon": "in",
    "gurugram": "in", "noida": "in", "kolkata": "in", "ahmedabad": "in",
    "usa": "us", "united states": "us", "us": "us", "texas": "us", "california": "us",
    "new york": "us", "austin": "us", "houston": "us", "dallas": "us", "san francisco": "us",
    "seattle": "us", "chicago": "us", "boston": "us",
    "uk": "gb", "united kingdom": "gb", "england": "gb", "london": "gb", "manchester": "gb",
    "scotland": "gb", "edinburgh": "gb", "birmingham": "gb",
    "singapore": "sg", "australia": "au", "sydney": "au", "melbourne": "au",
    "canada": "ca", "toronto": "ca", "vancouver": "ca", "germany": "de", "berlin": "de",
    "munich": "de", "france": "fr", "paris": "fr", "netherlands": "nl", "amsterdam": "nl",
    "new zealand": "nz", "auckland": "nz", "south africa": "za", "brazil": "br",
    "mexico": "mx", "poland": "pl", "spain": "es", "italy": "it", "switzerland": "ch",
    "austria": "at", "belgium": "be",
}


class JobsAPIError(RuntimeError):
    def __init__(self, kind: str, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.kind = kind  # missing_credentials | rate_limited | http_error | timeout | network | invalid_response | bad_request
        self.status = status


def guess_country(location: str) -> Optional[str]:
    loc = location.lower()
    # longest hint first so "new york" wins over "york"-like partial overlaps
    for hint in sorted(LOCATION_COUNTRY_HINTS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(hint)}\b", loc):
            return LOCATION_COUNTRY_HINTS[hint]
    return None


def _scrub(text: str, settings: Settings) -> str:
    for secret in (settings.adzuna_app_id, settings.adzuna_app_key):
        if secret:
            text = text.replace(secret, "***")
    return re.sub(r"(app_(?:id|key)=)[^&\s]+", r"\1***", text)


class AdzunaClient:
    def __init__(self, settings: Optional[Settings] = None, session: Optional[requests.Session] = None,
                 sleep=time.sleep):
        self.settings = settings or get_settings()
        self.session = session or requests.Session()
        self._sleep = sleep

    def search_page(
        self,
        *,
        what: str,
        where: str,
        country: str,
        page: int = 1,
        results_per_page: int = 50,
        max_days_old: Optional[int] = None,
        full_time: Optional[bool] = None,
        part_time: Optional[bool] = None,
        contract: Optional[bool] = None,
        permanent: Optional[bool] = None,
        sort_by: str = "date",
    ) -> tuple[list[JobPosting], int]:
        """Fetch one page. Returns (postings, total_count_reported_by_api)."""
        s = self.settings
        if not s.has_adzuna:
            raise JobsAPIError("missing_credentials", "ADZUNA_APP_ID / ADZUNA_APP_KEY are not set")
        country = country.lower()
        if country not in COUNTRY_CURRENCY:
            raise JobsAPIError("bad_request", f"Unsupported Adzuna country code '{country}'")

        params: dict[str, Any] = {
            "app_id": s.adzuna_app_id,
            "app_key": s.adzuna_app_key,
            "what": what,
            "results_per_page": max(1, min(int(results_per_page), 50)),
            "sort_by": sort_by,
        }
        if where:
            params["where"] = where
        if max_days_old:
            params["max_days_old"] = int(max_days_old)
        for flag, val in (("full_time", full_time), ("part_time", part_time),
                          ("contract", contract), ("permanent", permanent)):
            if val:
                params[flag] = 1

        url = f"{s.adzuna_base_url}/{country}/search/{int(page)}"
        data = self._get_json(url, params)
        try:
            results = data["results"]
            count = int(data.get("count", len(results)))
            if not isinstance(results, list):
                raise TypeError("results is not a list")
        except (KeyError, TypeError, ValueError) as exc:
            raise JobsAPIError("invalid_response", f"Unexpected Adzuna payload: {exc}") from exc

        postings = []
        for raw in results:
            parsed = parse_posting(raw, country=country, query=what)
            if parsed is not None:
                postings.append(parsed)
        return postings, count

    def _get_json(self, url: str, params: dict) -> dict:
        s = self.settings
        last: Optional[JobsAPIError] = None
        for attempt in range(s.http_max_retries + 1):
            try:
                resp = self.session.get(url, params=params, timeout=s.http_timeout_s,
                                        headers={"Accept": "application/json"})
            except requests.Timeout:
                last = JobsAPIError("timeout", f"Adzuna request timed out after {s.http_timeout_s}s")
            except requests.RequestException as exc:
                last = JobsAPIError("network", _scrub(f"Network error: {exc}", s))
            else:
                if resp.status_code == 200:
                    try:
                        return resp.json()
                    except ValueError as exc:
                        raise JobsAPIError("invalid_response", "Adzuna returned non-JSON body") from exc
                if resp.status_code == 429:
                    last = JobsAPIError("rate_limited", "Adzuna rate limit hit (HTTP 429)", 429)
                    retry_after = resp.headers.get("Retry-After")
                    if retry_after and retry_after.isdigit() and attempt < s.http_max_retries:
                        self._sleep(min(float(retry_after), 30.0))
                        continue
                elif resp.status_code >= 500:
                    last = JobsAPIError("http_error", f"Adzuna server error HTTP {resp.status_code}", resp.status_code)
                else:
                    kind = "missing_credentials" if resp.status_code in (401, 403) else "bad_request"
                    raise JobsAPIError(kind, _scrub(f"Adzuna HTTP {resp.status_code}: {resp.text[:200]}", s),
                                       resp.status_code)
            if attempt < s.http_max_retries:
                delay = s.http_backoff_base_s * (2 ** attempt)
                logger.info("Adzuna %s; retrying in %.1fs (attempt %d)", last.kind, delay, attempt + 1)
                self._sleep(delay)
        assert last is not None
        raise last


def parse_posting(raw: dict, *, country: str, query: Optional[str] = None) -> Optional[JobPosting]:
    """Map one Adzuna result to JobPosting. Returns None if it lacks a title."""
    if not isinstance(raw, dict) or not raw.get("title"):
        return None

    def _num(v):
        try:
            f = float(v)
            return f if f > 0 else None
        except (TypeError, ValueError):
            return None

    loc = raw.get("location") or {}
    company = (raw.get("company") or {}).get("display_name")
    category = (raw.get("category") or {}).get("label")
    predicted = str(raw.get("salary_is_predicted", "0")) in ("1", "true", "True")
    return JobPosting(
        id=str(raw.get("id") or raw.get("redirect_url") or raw["title"]),
        title=_clean_html(str(raw["title"])),
        company=company,
        location=loc.get("display_name"),
        location_area=[str(a) for a in loc.get("area", []) if a],
        description=_clean_html(str(raw.get("description") or "")),
        salary_min=_num(raw.get("salary_min")),
        salary_max=_num(raw.get("salary_max")),
        salary_is_predicted=predicted,
        currency=COUNTRY_CURRENCY.get(country),
        created=raw.get("created"),
        url=raw.get("redirect_url"),
        contract_time=raw.get("contract_time"),
        contract_type=raw.get("contract_type"),
        category=category,
        source="adzuna",
        query=query,
    )


def _clean_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()
