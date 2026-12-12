"""Central configuration, read from environment variables (.env supported).

Nothing in here is a secret by itself; API keys are read from the environment
and never logged. Use `Settings.redacted()` when you need to print config.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field, fields

try:  # python-dotenv is optional at runtime
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

logger = logging.getLogger(__name__)

SECRET_FIELDS = {"adzuna_app_id", "adzuna_app_key", "gemini_api_key", "groq_api_key"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        logger.warning("Invalid integer for %s; using default %s", name, default)
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        logger.warning("Invalid float for %s; using default %s", name, default)
        return default


def _fx_rates() -> dict[str, float]:
    """FX_RATES_JSON maps "FROM->TO" to a rate, e.g. {"USD->INR": 83.0}.

    Empty by default: the agent will NOT convert currencies unless you supply
    rates explicitly, because a silently stale rate is a misleading statistic.
    """
    raw = os.getenv("FX_RATES_JSON", "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return {str(k).upper(): float(v) for k, v in data.items()}
    except (ValueError, TypeError, AttributeError):
        logger.warning("FX_RATES_JSON is not valid JSON; currency conversion disabled")
        return {}


@dataclass(frozen=True)
class Settings:
    # Credentials
    adzuna_app_id: str = field(default_factory=lambda: os.getenv("ADZUNA_APP_ID", ""))
    adzuna_app_key: str = field(default_factory=lambda: os.getenv("ADZUNA_APP_KEY", ""))
    gemini_api_key: str = field(
        default_factory=lambda: os.getenv("GEMINI_API_KEY", os.getenv("GOOGLE_API_KEY", ""))
    )
    groq_api_key: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))

    # Models
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.5-flash"))
    groq_model: str = field(default_factory=lambda: os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"))
    llm_temperature: float = field(default_factory=lambda: _float("LLM_TEMPERATURE", 0.1))
    llm_timeout_s: float = field(default_factory=lambda: _float("LLM_TIMEOUT_S", 45))
    llm_max_retries: int = field(default_factory=lambda: _int("LLM_MAX_RETRIES", 2))
    # Client-side pacing (requests per minute) so free-tier keys are not exhausted by bursts.
    # Set to 0 to disable. Check your own limits in AI Studio / the Groq console.
    gemini_rpm: float = field(default_factory=lambda: _float("GEMINI_RPM", 8))
    groq_rpm: float = field(default_factory=lambda: _float("GROQ_RPM", 25))

    # Jobs API
    adzuna_base_url: str = field(
        default_factory=lambda: os.getenv("ADZUNA_BASE_URL", "https://api.adzuna.com/v1/api/jobs")
    )
    http_timeout_s: float = field(default_factory=lambda: _float("HTTP_TIMEOUT_S", 15))
    http_max_retries: int = field(default_factory=lambda: _int("HTTP_MAX_RETRIES", 3))
    http_backoff_base_s: float = field(default_factory=lambda: _float("HTTP_BACKOFF_BASE_S", 1.5))
    results_per_page: int = field(default_factory=lambda: _int("RESULTS_PER_PAGE", 50))
    max_pages_per_query: int = field(default_factory=lambda: _int("MAX_PAGES_PER_QUERY", 3))
    max_tool_calls_per_fetch: int = field(default_factory=lambda: _int("MAX_TOOL_CALLS_PER_FETCH", 10))
    default_max_days_old: int = field(default_factory=lambda: _int("DEFAULT_MAX_DAYS_OLD", 30))

    # Agent behaviour
    target_postings: int = field(default_factory=lambda: _int("TARGET_POSTINGS", 50))
    max_broaden_retries: int = field(default_factory=lambda: _int("MAX_BROADEN_RETRIES", 2))
    max_clarification_rounds: int = field(default_factory=lambda: _int("MAX_CLARIFICATION_ROUNDS", 2))
    batch_size: int = field(default_factory=lambda: _int("BATCH_SIZE", 200))

    # Salary normalisation assumptions (documented in docs/architecture.md)
    hours_per_year: int = field(default_factory=lambda: _int("HOURS_PER_YEAR", 2080))
    days_per_year: int = field(default_factory=lambda: _int("DAYS_PER_YEAR", 260))
    weeks_per_year: int = field(default_factory=lambda: _int("WEEKS_PER_YEAR", 52))
    months_per_year: int = field(default_factory=lambda: _int("MONTHS_PER_YEAR", 12))
    fx_rates: dict[str, float] = field(default_factory=_fx_rates)

    # Confidence thresholds
    high_conf_min_n: int = field(default_factory=lambda: _int("HIGH_CONF_MIN_N", 50))
    medium_conf_min_n: int = field(default_factory=lambda: _int("MEDIUM_CONF_MIN_N", 20))

    @property
    def has_adzuna(self) -> bool:
        return bool(self.adzuna_app_id and self.adzuna_app_key)

    @property
    def has_llm(self) -> bool:
        return bool(self.gemini_api_key or self.groq_api_key)

    def redacted(self) -> dict:
        out = {}
        for f in fields(self):
            val = getattr(self, f.name)
            out[f.name] = ("***set***" if val else "") if f.name in SECRET_FIELDS else val
        return out


def get_settings() -> Settings:
    """Fresh settings each call so tests can monkeypatch the environment."""
    return Settings()
