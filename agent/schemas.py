"""Pydantic v2 models: inputs, LLM structured outputs and the final MarketBrief.

Two kinds of model live here and the distinction matters:

* LLM-facing models (ClarityAssessment, RequestRefinement, SearchPlan,
  BroadenProposal, BriefNarrative) are what the model is asked to produce via
  `with_structured_output`. They carry interpretation, never statistics.
* Report models (Demand, Compensation, Skill, ...) are filled ONLY from
  computed analysis of retrieved postings, so every number is traceable.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Confidence = Literal["High", "Medium", "Low"]
OutlookLabel = Literal["Favourable", "Competitive", "Hard to fill"]
SalaryPeriod = Literal["annual", "monthly", "weekly", "daily", "hourly"]
WorkMode = Literal["Remote", "Hybrid", "On-site"]

# One limit shared by planning, broadening and user edits (initial plan uses at most 6).
MAX_ALT_TITLES = 12


# --------------------------------------------------------------------------- inputs
class HiringRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    role: str = Field(min_length=2, max_length=120)
    location: str = Field(min_length=2, max_length=120)
    seniority: Optional[str] = Field(default=None, max_length=60)
    employment_type: Optional[str] = Field(default=None, max_length=60)
    work_mode: Optional[WorkMode] = None
    currency: Optional[str] = Field(default=None, max_length=3)
    additional_requirements: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        if not v.isalpha() or len(v) != 3:
            raise ValueError("currency must be a 3-letter ISO code, e.g. INR")
        return v.upper()

    @field_validator("seniority", "employment_type", "additional_requirements", mode="before")
    @classmethod
    def _blank_to_none(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("work_mode", mode="before")
    @classmethod
    def _work_mode(cls, v):
        if v is None or (isinstance(v, str) and not v.strip()) or v == "Any":
            return None
        return v


# --------------------------------------------------------------------------- LLM outputs
class ClarityAssessment(BaseModel):
    is_clear: bool = Field(description="True if role and location are specific enough to search")
    ambiguity_reasons: list[str] = Field(default_factory=list)
    questions: list[str] = Field(
        default_factory=list,
        description="1-3 specific clarification questions; empty when is_clear is true",
        max_length=3,
    )

    @model_validator(mode="after")
    def _questions_when_ambiguous(self):
        if not self.is_clear and not self.questions:
            raise ValueError("ambiguous request must include at least one question")
        if self.is_clear:
            self.questions = []
        return self


class RequestRefinement(BaseModel):
    """Merges the user's clarification answers into the request."""

    role: str = Field(description="Refined, specific job role")
    location: str = Field(description="Refined location (city/state/country)")
    seniority: Optional[str] = None
    still_vague: bool = Field(
        default=False, description="True if the answers did not resolve the ambiguity"
    )
    assumptions: list[str] = Field(
        default_factory=list, description="Explicit assumptions made; empty if none"
    )


class SearchPlan(BaseModel):
    primary_title: str = Field(min_length=2)
    alternative_titles: list[str] = Field(default_factory=list, max_length=MAX_ALT_TITLES)
    location: str = Field(min_length=2, description="Location string passed to the jobs API")
    country: str = Field(min_length=2, max_length=2, description="Adzuna 2-letter country code")
    geographic_scope: Literal["city", "region", "country"] = "city"
    seniority_filter: Optional[str] = None
    work_mode_filter: Optional[WorkMode] = None
    employment_type_filter: Optional[Literal["full_time", "part_time", "contract", "permanent"]] = None
    max_days_old: int = Field(default=30, ge=1, le=365)
    target_postings: int = Field(default=50, ge=5, le=1000)
    keywords: list[str] = Field(default_factory=list, max_length=10)
    rationale: str = ""

    @field_validator("country")
    @classmethod
    def _lower_country(cls, v: str) -> str:
        return v.lower()

    @field_validator("alternative_titles", "keywords")
    @classmethod
    def _dedupe(cls, v: list[str]) -> list[str]:
        seen, out = set(), []
        for item in v:
            key = item.strip().lower()
            if key and key not in seen:
                seen.add(key)
                out.append(item.strip())
        return out

    @property
    def all_titles(self) -> list[str]:
        titles = [self.primary_title] + [
            t for t in self.alternative_titles if t.lower() != self.primary_title.lower()
        ]
        return titles


class BroadenProposal(BaseModel):
    additional_titles: list[str] = Field(default_factory=list, max_length=5)
    broader_location: Optional[str] = Field(
        default=None, description="Only if justified, e.g. city -> state; else null"
    )
    reasoning: str = ""


class NarrativeInsight(BaseModel):
    title: str
    finding: str


class BriefNarrative(BaseModel):
    """The only free-form text the LLM contributes to the final brief."""

    summary: str = Field(description="2-3 sentence executive summary using ONLY the supplied facts")
    insights: list[NarrativeInsight] = Field(default_factory=list, max_length=6)
    suggested_job_title: str
    priority_skills: list[str] = Field(default_factory=list, max_length=8)
    recommendation_reasoning: str


# --------------------------------------------------------------------------- data
class JobPosting(BaseModel):
    id: str
    title: str
    company: Optional[str] = None
    location: Optional[str] = None
    location_area: list[str] = Field(default_factory=list)
    description: str = ""
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_is_predicted: bool = False
    currency: Optional[str] = None
    created: Optional[str] = None
    url: Optional[str] = None
    contract_time: Optional[str] = None
    contract_type: Optional[str] = None
    category: Optional[str] = None
    source: str = "adzuna"
    query: Optional[str] = None


# --------------------------------------------------------------------------- report
class Insight(BaseModel):
    title: str
    finding: str
    confidence: Confidence
    postings_count: int = Field(ge=0)
    reasoning: str
    source: Literal["observed", "llm_interpretation"] = "observed"


class EmployerCount(BaseModel):
    employer: str
    postings: int = Field(ge=1)


class Demand(BaseModel):
    relevant_postings: int = Field(ge=0)
    raw_postings_retrieved: int = Field(ge=0)
    unique_employers: int = Field(ge=0)
    top_employers: list[EmployerCount] = Field(default_factory=list)
    recency: dict[str, int] = Field(default_factory=dict)
    seniority_distribution: dict[str, int] = Field(default_factory=dict)
    employer_concentration_top5_pct: Optional[float] = None
    confidence: Confidence


class Compensation(BaseModel):
    currency: Optional[str]
    salary_period: SalaryPeriod = "annual"
    minimum_salary: Optional[float] = None
    maximum_salary: Optional[float] = None
    median_salary: Optional[float] = None
    percentile_25: Optional[float] = None
    percentile_75: Optional[float] = None
    salary_disclosure_percentage: float = Field(ge=0, le=100)
    sample_size: int = Field(ge=0, description="Postings with usable, normalised salary")
    excluded_salary_count: int = Field(default=0, ge=0)
    predicted_salary_count: int = Field(default=0, ge=0)
    by_employer: list[dict] = Field(default_factory=list)
    observations: list[float] = Field(default_factory=list, description="Normalised midpoints")
    notes: list[str] = Field(default_factory=list)
    confidence: Confidence

    @model_validator(mode="after")
    def _ordering(self):
        vals = [self.minimum_salary, self.percentile_25, self.median_salary, self.percentile_75, self.maximum_salary]
        present = [v for v in vals if v is not None]
        if present != sorted(present):
            raise ValueError("salary statistics must be ordered min<=p25<=median<=p75<=max")
        if self.sample_size == 0 and self.median_salary is not None:
            raise ValueError("median cannot be reported without salary observations")
        return self


class Skill(BaseModel):
    name: str
    posting_count: int = Field(ge=1)
    percentage: float = Field(ge=0, le=100)
    confidence: Confidence
    variants_seen: list[str] = Field(default_factory=list)


class Recommendation(BaseModel):
    suggested_job_title: str
    recommended_salary_min: Optional[float] = None
    recommended_salary_max: Optional[float] = None
    currency: Optional[str] = None
    salary_period: SalaryPeriod = "annual"
    priority_skills: list[str] = Field(default_factory=list)
    reasoning: str

    @model_validator(mode="after")
    def _band(self):
        lo, hi = self.recommended_salary_min, self.recommended_salary_max
        if lo is not None and hi is not None and lo > hi:
            raise ValueError("recommended_salary_min must be <= recommended_salary_max")
        return self


class HiringOutlook(BaseModel):
    label: OutlookLabel
    explanation: str
    confidence: Confidence
    signals: dict[str, float | int | str | None] = Field(default_factory=dict)
    caveat: str = (
        "Directional assessment from demand-side job-posting evidence only; it does not "
        "measure candidate supply or applicant-to-job ratios."
    )


class Source(BaseModel):
    title: str
    company: Optional[str] = None
    url: Optional[str] = None
    provider: str = "adzuna"


class RunNotes(BaseModel):
    thread_id: str
    original_request: dict
    final_request: dict
    clarification_questions: list[str] = Field(default_factory=list)
    clarification_answers: dict[str, str] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)
    search_plan: dict = Field(default_factory=dict)
    plan_edited_by_user: bool = False
    broaden_retries: int = 0
    queries_executed: list[str] = Field(default_factory=list)
    postings_retrieved: int = 0
    postings_analysed: int = 0
    batches: int = 0
    api_errors: list[str] = Field(default_factory=list)
    llm_fallbacks: list[str] = Field(default_factory=list)
    narrative_source: Literal["llm", "template"] = "llm"
    data_source: Literal["adzuna_live", "mock_fixture"] = "adzuna_live"
    limitations: list[str] = Field(default_factory=list)
    log: list[str] = Field(default_factory=list)


class MarketBrief(BaseModel):
    role: str
    location: str
    summary: str
    demand: Demand
    compensation: Compensation
    skills: list[Skill]
    insights: list[Insight]
    recommendations: Recommendation
    hiring_outlook: HiringOutlook
    run_notes: RunNotes
    sources: list[Source]
    generated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @model_validator(mode="after")
    def _consistency(self):
        if self.compensation.sample_size > self.demand.relevant_postings:
            raise ValueError("salary sample cannot exceed relevant postings")
        for s in self.skills:
            if s.posting_count > self.demand.relevant_postings:
                raise ValueError(f"skill {s.name} count exceeds relevant postings")
        return self
