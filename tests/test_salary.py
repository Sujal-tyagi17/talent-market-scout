"""Salary normalisation."""
import pytest

from config.settings import get_settings
from services.salary import detect_period_from_text, infer_period_from_magnitude, normalise_posting_salary


def P(**kw):
    base = {"id": "1", "title": "Data Analyst", "description": "", "currency": "INR", "company": "A"}
    return {**base, **kw}


def test_annual_salary_unchanged():
    obs, st = normalise_posting_salary(P(salary_min=400000, salary_max=600000), "INR", get_settings())
    assert st == "ok" and obs.annual_mid == 500000 and obs.source_period == "annual"


def test_monthly_inr_annualised():
    obs, _ = normalise_posting_salary(P(salary_min=40000, salary_max=50000), "INR", get_settings())
    assert obs.source_period == "monthly" and obs.annual_min == 480000 and obs.period_inferred


def test_hourly_from_text_uses_configured_hours(monkeypatch):
    monkeypatch.setenv("HOURS_PER_YEAR", "2000")
    obs, _ = normalise_posting_salary(P(salary_min=30, salary_max=40, currency="USD",
                                        description="Pay: $30-$40 per hour"), "USD", get_settings())
    assert obs.source_period == "hourly" and not obs.period_inferred
    assert obs.annual_min == 60000 and obs.annual_max == 80000


def test_weekly_and_daily_text():
    assert detect_period_from_text("GBP 500 per week") == "weekly"
    assert detect_period_from_text("day rate of 450") == "daily"
    assert detect_period_from_text("12 LPA CTC") == "annual"
    assert detect_period_from_text("per hour or per year") is None  # ambiguous -> no decision


def test_magnitude_bounds():
    assert infer_period_from_magnitude(25, "USD") == "hourly"
    assert infer_period_from_magnitude(5000, "USD") == "monthly"
    assert infer_period_from_magnitude(85000, "USD") == "annual"
    assert infer_period_from_magnitude(600000, "INR") == "annual"


def test_missing_salary_not_zero():
    obs, st = normalise_posting_salary(P(salary_min=None, salary_max=None), "INR", get_settings())
    assert obs is None and st == "missing"


def test_predicted_salary_excluded():
    obs, st = normalise_posting_salary(P(salary_min=500000, salary_is_predicted=True), "INR", get_settings())
    assert obs is None and st == "predicted"


def test_single_bound_and_swapped_bounds():
    obs, _ = normalise_posting_salary(P(salary_min=500000), "INR", get_settings())
    assert obs.annual_min == obs.annual_max == 500000
    obs, _ = normalise_posting_salary(P(salary_min=700000, salary_max=500000), "INR", get_settings())
    assert obs.annual_min == 500000 and obs.corrected_swap


def test_inconsistent_range_excluded():
    _, st = normalise_posting_salary(P(salary_min=100000, salary_max=2000000), "INR", get_settings())
    assert st == "inconsistent"


def test_no_currency_mixing_without_fx():
    _, st = normalise_posting_salary(P(salary_min=80000, salary_max=90000, currency="USD"), "INR", get_settings())
    assert st == "currency_unconvertible"


def test_fx_conversion_with_configured_rate(monkeypatch):
    monkeypatch.setenv("FX_RATES_JSON", '{"USD->INR": 80}')
    obs, st = normalise_posting_salary(P(salary_min=80000, salary_max=90000, currency="USD"), "INR", get_settings())
    assert st == "ok" and obs.annual_min == pytest.approx(6_400_000) and obs.converted_from == "USD"
    # inverse rate also usable
    obs, _ = normalise_posting_salary(P(salary_min=800000, salary_max=800000, currency="INR"), "USD", get_settings())
    assert obs.annual_mid == pytest.approx(10000)
