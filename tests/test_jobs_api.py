"""Adzuna client, @tool behaviour, error handling, deduplication."""
from unittest.mock import MagicMock

import pytest
import requests

from config.settings import get_settings
from tools.adzuna import AdzunaClient, JobsAPIError, guess_country, parse_posting
from tools.deduplication import dedupe, filter_relevant, normalize_company
from tools.jobs_tool import search_jobs

RAW = {
    "id": "42", "title": "<strong>Data</strong> Analyst", "company": {"display_name": "Acme Pvt Ltd"},
    "location": {"display_name": "Bangalore, Karnataka", "area": ["India", "Karnataka", "Bangalore"]},
    "description": "Need SQL and <b>Power BI</b>.", "salary_min": 400000, "salary_max": 600000,
    "salary_is_predicted": "0", "created": "2026-12-01T10:00:00Z",
    "redirect_url": "https://www.adzuna.in/details/42?utm=x", "contract_time": "full_time",
}


def _resp(status=200, payload=None, headers=None, text=""):
    r = MagicMock()
    r.status_code = status
    r.headers = headers or {}
    r.text = text
    if isinstance(payload, Exception):
        r.json.side_effect = payload
    else:
        r.json.return_value = payload
    return r


def _client(responses):
    session = MagicMock()
    session.get.side_effect = responses
    sleeps = []
    return AdzunaClient(get_settings(), session=session, sleep=sleeps.append), session, sleeps


def test_parse_posting_extracts_fields():
    p = parse_posting(RAW, country="in", query="Data Analyst")
    assert p.title == "Data Analyst" and p.company == "Acme Pvt Ltd"
    assert p.salary_min == 400000 and p.salary_max == 600000 and p.currency == "INR"
    assert p.url.startswith("https://www.adzuna.in") and p.source == "adzuna"
    assert p.description == "Need SQL and Power BI ."
    assert parse_posting({"id": 1}, country="in") is None


def test_missing_salary_is_none_not_zero():
    raw = {**RAW, "salary_min": None, "salary_max": 0}
    p = parse_posting(raw, country="in")
    assert p.salary_min is None and p.salary_max is None


def test_client_success_and_params():
    client, session, _ = _client([_resp(payload={"count": 1, "results": [RAW]})])
    postings, total = client.search_page(what="Data Analyst", where="Bangalore", country="IN", max_days_old=30)
    assert total == 1 and len(postings) == 1
    url = session.get.call_args.args[0]
    params = session.get.call_args.kwargs["params"]
    assert url.endswith("/in/search/1")
    assert params["what"] == "Data Analyst" and params["where"] == "Bangalore" and params["max_days_old"] == 30
    assert session.get.call_args.kwargs["timeout"] == get_settings().http_timeout_s


def test_rate_limit_then_success_retries_with_backoff():
    client, session, sleeps = _client([_resp(429), _resp(429, headers={"Retry-After": "2"}),
                                       _resp(payload={"count": 0, "results": []})])
    postings, _ = client.search_page(what="x", where="", country="gb")
    assert postings == [] and session.get.call_count == 3
    assert sleeps[0] == pytest.approx(get_settings().http_backoff_base_s) and sleeps[1] == 2.0


def test_rate_limit_exhausts_bounded_retries():
    n = get_settings().http_max_retries + 1
    client, session, sleeps = _client([_resp(429)] * n)
    with pytest.raises(JobsAPIError) as e:
        client.search_page(what="x", where="", country="gb")
    assert e.value.kind == "rate_limited" and session.get.call_count == n and len(sleeps) == n - 1


def test_timeout_raises_timeout_error():
    n = get_settings().http_max_retries + 1
    client, _, _ = _client([requests.Timeout()] * n)
    with pytest.raises(JobsAPIError) as e:
        client.search_page(what="x", where="", country="gb")
    assert e.value.kind == "timeout"


def test_auth_error_not_retried_and_secret_scrubbed():
    client, session, _ = _client([_resp(401, text="bad app_key=test-key-456")])
    with pytest.raises(JobsAPIError) as e:
        client.search_page(what="x", where="", country="gb")
    assert e.value.kind == "missing_credentials" and session.get.call_count == 1
    assert "test-key-456" not in str(e.value)


def test_invalid_payload():
    client, _, _ = _client([_resp(payload={"unexpected": True})])
    with pytest.raises(JobsAPIError) as e:
        client.search_page(what="x", where="", country="gb")
    assert e.value.kind == "invalid_response"
    client, _, _ = _client([_resp(payload=ValueError("not json"))])
    with pytest.raises(JobsAPIError):
        client.search_page(what="x", where="", country="gb")


def test_missing_credentials(monkeypatch):
    monkeypatch.delenv("ADZUNA_APP_ID")
    with pytest.raises(JobsAPIError) as e:
        AdzunaClient(get_settings(), session=MagicMock()).search_page(what="x", where="", country="gb")
    assert e.value.kind == "missing_credentials"


def test_unsupported_country():
    with pytest.raises(JobsAPIError) as e:
        AdzunaClient(get_settings(), session=MagicMock()).search_page(what="x", where="", country="jp")
    assert e.value.kind == "bad_request"


def test_tool_returns_structured_error_never_fake_data(mock_provider):
    mock_provider(fail_with="timeout")
    out = search_jobs.invoke({"role": "Data Analyst", "location": "Bangalore", "country": "in"})
    assert out["status"] == "error" and out["postings"] == [] and out["error_kind"] == "timeout"


def test_tool_paginates_and_reports_empty(mock_provider):
    prov = mock_provider(per_query=120)
    out = search_jobs.invoke({"role": "Data Analyst", "location": "Bangalore", "country": "in", "pages": 3})
    assert out["status"] == "ok" and out["pages_fetched"] == 3 and len(out["postings"]) == 120
    assert [c["page"] for c in prov.calls] == [1, 2, 3]
    mock_provider(per_query=0)
    assert search_jobs.invoke({"role": "x", "location": "", "country": "in"})["status"] == "empty"


def test_tool_is_a_langchain_tool():
    assert search_jobs.name == "search_jobs"
    assert {"role", "location", "country", "page", "pages"} <= set(search_jobs.args)


def test_guess_country():
    assert guess_country("Bangalore, India") == "in"
    assert guess_country("Texas, USA") == "us"
    assert guess_country("London") == "gb"
    assert guess_country("Atlantis") is None


# ------------------------------------------------------------------ dedup
def test_dedupe_by_url_and_title_company_location():
    a = {"id": "1", "title": "Data Analyst", "company": "Acme Pvt Ltd", "location": "Bangalore",
         "url": "https://x.com/job/1?src=a"}
    b = {**a, "id": "2", "url": "https://x.com/job/1?src=b"}                       # same URL path
    c = {"id": "3", "title": "DATA ANALYST", "company": "ACME Private Limited", "location": "bangalore",
         "url": "https://x.com/job/3"}                                              # same normalised combo
    d = {"id": "4", "title": "Data Analyst", "company": "Other", "location": "Bangalore", "url": "https://x.com/job/4"}
    kept, dropped = dedupe([a, b, c, d])
    assert [p["id"] for p in kept] == ["1", "4"] and dropped == 2
    assert normalize_company("Acme Technologies Pvt. Ltd.") == "acme"


def test_relevance_filter_titles_and_seniority():
    posts = [{"title": "Junior Data Analyst"}, {"title": "Senior Data Analyst"},
             {"title": "Business Intelligence Analyst"}, {"title": "Sales Executive"}]
    kept, reasons = filter_relevant(posts, ["Data Analyst", "BI Analyst"], "Entry-level / Junior")
    assert [p["title"] for p in kept] == ["Junior Data Analyst", "Business Intelligence Analyst"]
    assert reasons == {"title_mismatch": 1, "seniority_mismatch": 1}
