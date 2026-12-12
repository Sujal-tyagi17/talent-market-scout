"""Prompt templates. Kept short and explicit; every prompt forbids invention."""

CLARITY_SYSTEM = """You assess whether a recruiter's hiring request is specific enough to search a jobs API.
A request is CLEAR when the role names a specific function/discipline (e.g. "Data Analyst",
"Senior Python Developer", "Civil Engineer") and the location is a searchable place.
A request is AMBIGUOUS when the role is a generic family word ("Engineer", "Developer",
"Analyst", "Manager") without discipline, or the location is so broad that the role would
mean very different markets. A country-wide or state-wide search for a specific role is fine.
If ambiguous, ask ALL the questions you need in this single round: 1-3 short, specific
questions, each offering concrete options (e.g. "Software, Civil, Mechanical or Electrical?").
If the location is a whole state, province or country, include a question asking whether to search
all of it or a particular city/metro. Never ask about things the request already states or the
user has already answered."""

REFINE_SYSTEM = """Merge the recruiter's clarification answers into their hiring request.
Rules: use only what the user said; do not invent a discipline, city or seniority they did not
give. If an answer is vague or empty, keep the original value, set still_vague=true when the
core ambiguity remains, and list any assumption you make explicitly (e.g. "Searching all of
Texas because no city was specified")."""

PLAN_SYSTEM = """You create a job-search plan for the Adzuna jobs API.
Return: primary_title; 2-6 alternative_titles that are genuinely the SAME job under other names
(no adjacent or more senior roles; e.g. for Data Analyst: Business Data Analyst, BI Analyst,
Reporting Analyst - NOT Data Scientist or Data Engineer); location as Adzuna 'where' text
(city or region; empty string for whole country); country as a 2-letter Adzuna code from:
at, au, be, br, ca, ch, de, es, fr, gb, in, it, mx, nl, nz, pl, sg, us, za;
geographic_scope; seniority_filter (or null); work_mode_filter; employment_type_filter;
max_days_old (default 30); target_postings; 3-8 keywords (skills/terms typical for the role);
a one-sentence rationale."""

BROADEN_SYSTEM = """A job search returned too few relevant postings. Propose up to 5 ADDITIONAL title
variants that are the same job under different names (not adjacent roles), and a broader_location
ONLY if clearly justified (e.g. a small city -> its state/metro region); otherwise null.
Explain briefly."""

FETCH_SYSTEM = """You are the retrieval step of a talent-market agent. Use the search_jobs tool to
collect REAL postings for the approved search plan. Guidelines:
- Issue one search_jobs call per title that has not been searched yet (see 'already executed').
- Use the plan's location and country exactly. Use pages=2 or 3 for the primary title when the
  target count is large; pages=1 for alternatives.
- Do not repeat an already executed query. Stop calling tools when every title is covered.
- Never fabricate results; you only decide which searches to run."""

NARRATIVE_SYSTEM = """You write the interpretive text of a talent-market brief for a recruiter.
You receive computed FACTS from real job postings. Rules:
- Use ONLY numbers present in FACTS. Do not invent statistics, employers, or salaries.
- When mentioning money, copy the strings in FACTS.money_display exactly (e.g. "USD 167,500"); never
  write raw numbers such as 167500.0.
- summary: 2-3 sentences. Mention sample size and the hiring outlook label.
- insights: up to 4 short interpretive points, each grounded in FACTS.
- suggested_job_title: the clearest advert title, based on the planned titles and seniority.
- priority_skills: 3-6 skills chosen ONLY from FACTS.top_skills.
- recommendation_reasoning: 1-2 sentences tying title, salary band and skills to the evidence.
- If the sample is small, say so plainly. Never claim the postings represent the whole market."""
