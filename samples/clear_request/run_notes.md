> **MOCK TEST RUN - synthetic fixture, not real market data.**

# Run notes - thread scout-adff858ecbe9

Data source: **mock_fixture**

## Questions asked
- none

## Assumptions
- none

## Execution log
1. intake: Data Analyst @ Bangalore, India
2. assess_clarity: clear (round 0)
3. plan_search: 6 titles, country=in, where='Bangalore'
4. approve_plan: approved as proposed
5. fetch_jobs: 6 tool call(s), 240 postings (plan-directed)
6. fetch_jobs: queries ['bi analyst|bangalore|in|30', 'business data analyst|bangalore|in|30', 'data analyst|bangalore|in|30', 'data analytics analyst|bangalore|in|30', 'junior data analyst|bangalore|in|30', 'reporting analyst|bangalore|in|30']
7. dedupe_filter: 240 raw -> 186 unique (54 duplicates) -> 186 relevant (dropped {'title_mismatch': 0, 'seniority_mismatch': 0})
8. check_results: 186/50 relevant postings, retries=0 -> sufficient
9. prepare_analysis: 186 postings -> 1 batch(es) of <= 200
10. analyze_batch[0]: 186 postings, 104 salary observations
11. merge_analysis: merged 1 batch(es); outlook Competitive
12. generate_brief: validated MarketBrief (template narrative)

## LLM fallbacks
- assess_clarity: no LLM configured; used rule-based check
- plan_search: no LLM configured; used rule-based plan
- fetch_jobs: no LLM configured; executed plan queries directly
- generate_brief: no LLM configured; used template narrative

## HITL transcript

```
thread_id: scout-adff858ecbe9
request: {"role": "Data Analyst", "location": "Bangalore, India", "seniority": "Entry-level / Junior", "currency": "INR"}
INTERRUPT plan_approval: {"primary_title": "Data Analyst", "alternative_titles": ["Junior Data Analyst", "Business Data Analyst", "BI Analyst", "Reporting Analyst", "Data Analytics Analyst"], "location": "Bangalore", "country": "in", "geographic_scope": "city", "seniority_filter": "Entry-level / Junior", "work_mode_filter": null, "employment_type_filter": null, "max_days_old": 30, "target_postings": 50, "keywords": [], "rationale": "Rule-based plan (LLM unavailable): role as stated plus known title variants."}
  -> approved as proposed
```
