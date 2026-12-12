# Run notes - thread scout-9cba193cbaa9

Data source: **adzuna_live**

## Questions asked
- none

## Assumptions
- none

## Execution log
1. intake: Data Analyst @ Bangalore, India
2. assess_clarity: clear (round 0)
3. plan: dropped unrelated title variants ['Data Analytics Specialist']
4. plan_search: 4 titles, country=in, where='Bangalore'
5. approve_plan: approved as proposed
6. fetch_jobs: 3 tool call(s), 100 postings (model-directed)
7. fetch_jobs: queries ['bi analyst|bangalore|in|30', 'business data analyst|bangalore|in|30', 'data analyst|bangalore|in|30']
8. dedupe_filter: 100 raw -> 77 unique (23 duplicates) -> 15 relevant (dropped {'title_mismatch': 56, 'seniority_mismatch': 6})
9. check_results: 15/50 relevant postings, retries=0 -> insufficient
10. broaden_search: retry 1: +titles ['Junior Data Analyst', 'MIS Analyst', 'Data Insight Analyst']; max_days_old -> 60
11. fetch_jobs: 3 tool call(s), 37 postings (model-directed)
12. fetch_jobs: queries ['junior data analyst|bangalore|in|60', 'mis analyst|bangalore|in|60', 'reporting analyst|bangalore|in|60']
13. dedupe_filter: 137 raw -> 106 unique (31 duplicates) -> 23 relevant (dropped {'title_mismatch': 73, 'seniority_mismatch': 10})
14. check_results: 23/50 relevant postings, retries=1 -> insufficient
15. broaden_search: retry 2: +titles ['Insight Analyst', 'Quantitative Analyst']; max_days_old -> 120; relaxed seniority filter 'junior'; location 'Bangalore' -> 'Karnataka'
16. fetch_jobs: 3 tool call(s), 150 postings (model-directed)
17. fetch_jobs: queries ['bi analyst|karnataka|in|120', 'business data analyst|karnataka|in|120', 'data analyst|karnataka|in|120']
18. dedupe_filter: 287 raw -> 142 unique (145 duplicates) -> 43 relevant (dropped {'title_mismatch': 99, 'seniority_mismatch': 0})
19. check_results: 43/50 relevant postings, retries=2 -> exhausted
20. prepare_analysis: 43 postings -> 1 batch(es) of <= 200
21. analyze_batch[0]: 43 postings, 2 salary observations
22. merge_analysis: merged 1 batch(es); outlook Competitive
23. generate_brief: validated MarketBrief (llm narrative)

## LLM fallbacks
- generate_brief: LLM summary cited numbers not in FACTS; used template summary

## HITL transcript

```
thread_id: scout-9cba193cbaa9
request: {"role": "Data Analyst", "location": "Bangalore, India", "seniority": "Entry-level / Junior", "currency": "INR"}
INTERRUPT plan_approval: {"primary_title": "Data Analyst", "alternative_titles": ["Business Data Analyst", "BI Analyst", "Reporting Analyst"], "location": "Bangalore", "country": "in", "geographic_scope": "city", "seniority_filter": "junior", "work_mode_filter": null, "employment_type_filter": null, "max_days_old": 30, "target_postings": 50, "keywords": ["SQL", "Excel", "Tableau", "Power BI", "Python", "Data Visualization"], "rationale": "This plan targets entry-level Data Analyst roles in Bangalore using closely related job titles and core analytics skills to capture a robust set of relevant junior listings."}
  -> approved as proposed
```
