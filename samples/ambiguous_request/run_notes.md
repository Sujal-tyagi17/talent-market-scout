> **MOCK TEST RUN - synthetic fixture, not real market data.**

# Run notes - thread scout-616b426cfd3c

Data source: **mock_fixture**

## Questions asked
- Which kind of engineer do you mean? For example: Software, Civil, Mechanical, Electrical, Data or another discipline.
  - Answer: Software
- Should I search all of Texas, USA, or focus on a particular city or metro area?
  - Answer: Austin
- What seniority level are you hiring for (e.g. junior, mid, senior)? Leave blank if any.
  - Answer: Mid-level

## Assumptions
- none

## Execution log
1. intake: Engineer @ Texas, USA
2. assess_clarity: ambiguous (round 0)
3. clarify: resumed with 3 answer(s) -> Software Engineer @ Austin, Texas, USA
4. assess_clarity: clear (round 1)
5. plan_search: 4 titles, country=us, where='Austin'
6. approve_plan: approved as proposed
7. fetch_jobs: 4 tool call(s), 160 postings (plan-directed)
8. fetch_jobs: queries ['application developer|austin|us|30', 'software developer|austin|us|30', 'software development engineer|austin|us|30', 'software engineer|austin|us|30']
9. dedupe_filter: 160 raw -> 121 unique (39 duplicates) -> 121 relevant (dropped {'title_mismatch': 0, 'seniority_mismatch': 0})
10. check_results: 121/50 relevant postings, retries=0 -> sufficient
11. prepare_analysis: 121 postings -> 1 batch(es) of <= 200
12. analyze_batch[0]: 121 postings, 62 salary observations
13. merge_analysis: merged 1 batch(es); outlook Hard to fill
14. generate_brief: validated MarketBrief (template narrative)

## LLM fallbacks
- assess_clarity: no LLM configured; used rule-based check
- clarify: no LLM configured; used rule-based merge
- assess_clarity: no LLM configured; used rule-based check
- plan_search: no LLM configured; used rule-based plan
- fetch_jobs: no LLM configured; executed plan queries directly
- generate_brief: no LLM configured; used template narrative

## HITL transcript

```
thread_id: scout-616b426cfd3c
request: {"role": "Engineer", "location": "Texas, USA"}
INTERRUPT clarification round 1:
  Q: Which kind of engineer do you mean? For example: Software, Civil, Mechanical, Electrical, Data or another discipline.
  A: Software
  Q: Should I search all of Texas, USA, or focus on a particular city or metro area?
  A: Austin
  Q: What seniority level are you hiring for (e.g. junior, mid, senior)? Leave blank if any.
  A: Mid-level
INTERRUPT plan_approval: {"primary_title": "Software Engineer", "alternative_titles": ["Software Developer", "Software Development Engineer", "Application Developer"], "location": "Austin", "country": "us", "geographic_scope": "city", "seniority_filter": "Mid-level", "work_mode_filter": null, "employment_type_filter": null, "max_days_old": 30, "target_postings": 50, "keywords": [], "rationale": "Rule-based plan (LLM unavailable): role as stated plus known title variants."}
  -> approved as proposed
```
