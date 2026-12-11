"""Salary normalisation to ONE currency and ONE period (annual).

Rules (all documented in docs/architecture.md):
* Missing salary is "not disclosed", never zero.
* Adzuna-estimated salaries (`salary_is_predicted`) are excluded from the
  statistics and counted separately: they are model estimates, not employer
  disclosures.
* Period detection: explicit text in the description wins ("per hour",
  "per month", "p.a."...). Otherwise a per-currency magnitude heuristic is used
  and the observation is flagged `period_inferred=True`.
* Conversion to annual uses configurable HOURS/DAYS/WEEKS/MONTHS per year.
* Currency conversion happens only with an explicit FX_RATES_JSON rate.
  Otherwise the observation is excluded with reason "currency_unconvertible".
* min > max is treated as a swapped pair; max/min > 5 is "inconsistent".
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from typing import Optional

from config.settings import Settings

# Upper bounds (inclusive) for magnitude-based period inference, per currency.
# value <= hourly_max -> hourly; <= daily_max -> daily; <= monthly_max -> monthly; else annual.
_DEFAULT_BOUNDS = (250, 1_500, 20_000)
PERIOD_BOUNDS: dict[str, tuple[float, float, float]] = {
    "USD": _DEFAULT_BOUNDS, "GBP": _DEFAULT_BOUNDS, "EUR": _DEFAULT_BOUNDS,
    "AUD": _DEFAULT_BOUNDS, "CAD": _DEFAULT_BOUNDS, "SGD": _DEFAULT_BOUNDS,
    "NZD": _DEFAULT_BOUNDS, "CHF": _DEFAULT_BOUNDS,
    "INR": (2_000, 8_000, 150_000),
    "BRL": (300, 1_500, 40_000), "MXN": (1_000, 5_000, 120_000),
    "PLN": (300, 2_000, 40_000), "ZAR": (1_000, 5_000, 150_000),
}

_TEXT_PATTERNS: list[tuple[str, str]] = [
    ("hourly", r"(per|an|/)\s*(hour|hr)\b|\bhourly\b|\bp/?h\b"),
    ("daily", r"(per|a|/)\s*day\b|\bdaily rate\b|\bday rate\b"),
    ("weekly", r"(per|a|/)\s*week\b|\bweekly\b|\bp/?w\b"),
    ("monthly", r"(per|a|/)\s*month\b|\bmonthly\b|\bp/?m\b(?!\w)"),
    ("annual", r"(per|a|/)\s*(year|annum)\b|\bannual(ly)?\b|\bp\.?a\.?\b|\blpa\b|\bctc\b|\byearly\b"),
]


@dataclass
class SalaryObservation:
    posting_id: str
    company: Optional[str]
    annual_min: float
    annual_max: float
    annual_mid: float
    currency: str
    source_period: str
    period_inferred: bool
    converted_from: Optional[str] = None
    corrected_swap: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def detect_period_from_text(text: str) -> Optional[str]:
    t = (text or "").lower()
    found = [period for period, pat in _TEXT_PATTERNS if re.search(pat, t)]
    return found[0] if len(found) == 1 else None  # ambiguous mentions -> no decision


def infer_period_from_magnitude(value: float, currency: Optional[str]) -> str:
    hourly_max, daily_max, monthly_max = PERIOD_BOUNDS.get((currency or "").upper(), _DEFAULT_BOUNDS)
    if value <= hourly_max:
        return "hourly"
    if value <= daily_max:
        return "daily"
    if value <= monthly_max:
        return "monthly"
    return "annual"


def annualise(value: float, period: str, settings: Settings) -> float:
    factor = {
        "annual": 1,
        "monthly": settings.months_per_year,
        "weekly": settings.weeks_per_year,
        "daily": settings.days_per_year,
        "hourly": settings.hours_per_year,
    }[period]
    return value * factor


def convert_currency(value: float, src: str, dst: str, settings: Settings) -> Optional[float]:
    if src == dst:
        return value
    rate = settings.fx_rates.get(f"{src}->{dst}")
    if rate is None:
        inverse = settings.fx_rates.get(f"{dst}->{src}")
        rate = 1 / inverse if inverse else None
    return value * rate if rate else None


def normalise_posting_salary(
    posting: dict, target_currency: str, settings: Settings
) -> tuple[Optional[SalaryObservation], str]:
    """Returns (observation, status). status is "ok" or an exclusion reason:
    missing | predicted | inconsistent | currency_unconvertible | implausible."""
    lo, hi = posting.get("salary_min"), posting.get("salary_max")
    lo = lo if isinstance(lo, (int, float)) and lo > 0 else None
    hi = hi if isinstance(hi, (int, float)) and hi > 0 else None
    if lo is None and hi is None:
        return None, "missing"
    if posting.get("salary_is_predicted"):
        return None, "predicted"

    swapped = False
    if lo is not None and hi is not None and lo > hi:
        lo, hi, swapped = hi, lo, True
    lo = lo if lo is not None else hi
    hi = hi if hi is not None else lo
    if lo and hi / lo > 5:
        return None, "inconsistent"

    currency = (posting.get("currency") or target_currency or "").upper()
    text_period = detect_period_from_text(posting.get("description", "") + " " + posting.get("title", ""))
    if text_period:
        period, inferred = text_period, False
        # Guard: text says "hourly" but value is clearly annual -> trust magnitude.
        mag = infer_period_from_magnitude((lo + hi) / 2, currency)
        if {text_period, mag} == {"hourly", "annual"}:
            period, inferred = mag, True
    else:
        period, inferred = infer_period_from_magnitude((lo + hi) / 2, currency), True

    a_lo, a_hi = annualise(lo, period, settings), annualise(hi, period, settings)
    converted_from = None
    if currency != target_currency:
        c_lo = convert_currency(a_lo, currency, target_currency, settings)
        c_hi = convert_currency(a_hi, currency, target_currency, settings)
        if c_lo is None or c_hi is None:
            return None, "currency_unconvertible"
        a_lo, a_hi, converted_from = c_lo, c_hi, currency

    if a_hi <= 0:
        return None, "implausible"
    return (
        SalaryObservation(
            posting_id=str(posting.get("id")),
            company=posting.get("company"),
            annual_min=round(a_lo, 2),
            annual_max=round(a_hi, 2),
            annual_mid=round((a_lo + a_hi) / 2, 2),
            currency=target_currency,
            source_period=period,
            period_inferred=inferred,
            converted_from=converted_from,
            corrected_swap=swapped,
        ),
        "ok",
    )


def round_salary(value: Optional[float], currency: Optional[str]) -> Optional[float]:
    if value is None:
        return None
    step = 10_000 if (currency or "").upper() in {"INR", "ZAR", "MXN"} else 1_000
    return float(round(value / step) * step) if value >= step else round(value, 2)
