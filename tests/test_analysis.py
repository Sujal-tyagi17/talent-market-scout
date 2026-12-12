"""Skills, batch merging, confidence and outlook."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from config.settings import get_settings
from services.analysis import analyze_batch, confidence_label, merge_batches, recency_bucket
from services.skills import extract_skills, normalise_skill_name, skill_frequencies

NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)


def post(i, salary=None, desc="", company=None, days=1, title="Data Analyst"):
    return {"id": str(i), "title": title, "company": company or f"Co {i % 7}", "description": desc,
            "salary_min": salary, "salary_max": salary, "currency": "INR",
            "created": (NOW - timedelta(days=days)).isoformat()}


def test_skill_variants_merge():
    s = extract_skills("Postgres and PostgreSQL, MS Excel / Microsoft Excel, PowerBI and Power BI")
    assert set(s) >= {"PostgreSQL", "Excel", "Power BI"}
    assert set(s["Power BI"]) == {"PowerBI", "Power BI"}  # raw terms preserved
    assert "REST APIs" not in extract_skills("the rest of the team")
    assert "Java" not in extract_skills("JavaScript only")
    assert normalise_skill_name("PowerBI") == "Power BI"


def test_skill_counted_once_per_posting():
    per = [extract_skills("SQL SQL sql t-sql"), extract_skills("SQL and Python"), extract_skills("Excel")]
    f = {x["name"]: x for x in skill_frequencies(per, 3)}
    assert f["SQL"]["posting_count"] == 2 and f["SQL"]["percentage"] == pytest.approx(66.7)
    assert f["Python"]["posting_count"] == 1


def test_recency_buckets():
    assert recency_bucket((NOW - timedelta(days=3)).isoformat(), NOW) == "0-7 days"
    assert recency_bucket((NOW - timedelta(days=20)).isoformat(), NOW) == "15-30 days"
    assert recency_bucket(None, NOW) == "unknown"
    assert recency_bucket("garbage", NOW) == "unknown"


def test_merge_uses_pooled_observations_not_batch_medians():
    s = get_settings()
    b1 = analyze_batch(0, [post(i, 300000) for i in range(3)], "INR", s, NOW)
    b2 = analyze_batch(1, [post(i, 1000000) for i in range(3, 4)], "INR", s, NOW)
    a = merge_batches([b1, b2], target_currency="INR", raw_count=4, target_postings=50, settings=s)
    pooled = np.median([300000, 300000, 300000, 1000000])
    mean_of_medians = (300000 + 1000000) / 2
    assert a["compensation"]["median_salary"] == pooled != mean_of_medians
    assert a["demand"]["relevant_postings"] == 4


def test_merge_rejects_overlapping_batches():
    s = get_settings()
    b = analyze_batch(0, [post(1)], "INR", s, NOW)
    with pytest.raises(ValueError):
        merge_batches([b, {**b, "batch_id": 1}], target_currency="INR", raw_count=2, target_postings=50, settings=s)


def test_missing_salaries_not_counted_as_zero():
    s = get_settings()
    b = analyze_batch(0, [post(1, 500000), post(2, None), post(3, None)], "INR", s, NOW)
    a = merge_batches([b], target_currency="INR", raw_count=3, target_postings=50, settings=s)
    c = a["compensation"]
    assert c["sample_size"] == 1 and c["median_salary"] == 500000
    assert c["salary_disclosure_percentage"] == pytest.approx(33.3)


def test_no_salary_data_reports_none_and_low_confidence():
    s = get_settings()
    b = analyze_batch(0, [post(i) for i in range(5)], "INR", s, NOW)
    a = merge_batches([b], target_currency="INR", raw_count=5, target_postings=50, settings=s)
    assert a["compensation"]["median_salary"] is None and a["compensation"]["confidence"] == "Low"
    assert a["recommended_band"]["min"] is None


def test_confidence_thresholds():
    s = get_settings()
    assert confidence_label(60, 0.8, s)[0] == "High"
    assert confidence_label(60, 0.8, s, consistent=False)[0] == "Medium"
    assert confidence_label(30, 0.4, s)[0] == "Medium"
    assert confidence_label(10, 1.0, s)[0] == "Low"


def test_outlook_labels_and_employer_counts():
    s = get_settings()
    many = [post(i, 500000, desc="SQL Python Excel Power BI Tableau", company=f"Co {i}", days=2) for i in range(80)]
    a = merge_batches([analyze_batch(0, many, "INR", s, NOW)], target_currency="INR", raw_count=80,
                      target_postings=50, settings=s)
    assert a["hiring_outlook"]["label"] == "Hard to fill"
    assert a["hiring_outlook"]["confidence"] != "High"  # demand-side only, capped
    assert a["demand"]["unique_employers"] == 80
    few = [post(i, 500000, company="Same Co", days=40) for i in range(5)]
    a = merge_batches([analyze_batch(0, few, "INR", s, NOW)], target_currency="INR", raw_count=5,
                      target_postings=50, settings=s)
    assert a["hiring_outlook"]["label"] == "Favourable"
    assert a["demand"]["top_employers"][0] == {"employer": "Same Co", "postings": 5}
    assert all(i["confidence"] in {"High", "Medium", "Low"} for i in a["insights"])


def test_employer_name_not_counted_as_skill():
    """QA fix: Oracle Corporation's own postings mention 'Oracle' - that is the employer, not a skill."""
    s = get_settings()
    posts = [post(1, desc="Join Oracle to build cloud services in Java and SQL", company="Oracle Corporation"),
             post(2, desc="We need Oracle database and SQL experience", company="Acme Bank")]
    a = merge_batches([analyze_batch(0, posts, "INR", s, NOW)], target_currency="INR", raw_count=2,
                      target_postings=50, settings=s)
    counts = {x["name"]: x["posting_count"] for x in a["skills"]}
    assert counts["Oracle"] == 1      # only the non-Oracle employer's requirement counts
    assert counts["SQL"] == 2 and counts["Java"] == 1
