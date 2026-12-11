# Architecture

## Graph

Generated from the compiled graph (`docs/graph.mmd`, also rendered live in the app's **Architecture** tab). Dotted arrows are conditional edges.

```mermaid
graph TD;
  START([start]) --> intake
  intake -.->|valid| assess_clarity
  intake -.->|invalid| abort
  assess_clarity -.->|clear| plan_search
  assess_clarity -.->|ambiguous| clarify
  clarify -->|"interrupt() / Command(resume)"| assess_clarity
  plan_search --> approve_plan
  approve_plan -.->|"approved (interrupt)"| fetch_jobs
  approve_plan -.->|invalid edit| approve_plan
  approve_plan -.->|cancel| abort
  fetch_jobs --> dedupe_filter --> check_results
  check_results -.->|"insufficient, retries < 2"| broaden_search
  broaden_search --> fetch_jobs
  check_results -.->|"sufficient / exhausted"| prepare_analysis
  check_results -.->|"no data / API error"| abort
  prepare_analysis -.->|"Send() x ceil(n/200)"| analyze_batch
  analyze_batch --> merge_analysis --> generate_brief
  generate_brief -.->|valid| END([end])
  generate_brief -.->|validation failed| abort
  abort --> END
```

| Node | Responsibility | LLM? | Fallback when the LLM is unavailable |
|---|---|---|---|
| `intake` | Validate `HiringRequest` (Pydantic) and initialise state | no | n/a |
| `assess_clarity` | Decide clear or ambiguous; write 1-3 questions | `ClarityAssessment` | generic-role-word rule |
| `clarify` | **`interrupt()`**, then merge the answers into the request | `RequestRefinement` | rule-based merge |
| `plan_search` | Titles, location, country, filters, keywords | `SearchPlan` | role plus known variants |
| `approve_plan` | **`interrupt()`**; approve, edit (validated) or cancel | no | n/a |
| `fetch_jobs` | Model with `search_jobs` bound (`bind_tools`) issues the calls; tool results go back as `ToolMessage`s | tool calling | executes the approved plan's queries directly |
| `dedupe_filter` | URL/id and (title, company, location) dedup; title and seniority relevance | no | n/a |
| `check_results` | Compare relevant count to the target; count retries | no | n/a |
| `broaden_search` | Retry 1: more titles, wider date range. Retry 2: also relax seniority and employment filters, and widen location only if justified | `BroadenProposal` | strip seniority words, add known variants |
| `prepare_analysis` | Pick the report currency and size the batches | no | n/a |
| `analyze_batch` | One parallel worker per batch of <= 200 postings (via `Send`); returns raw observations | no | n/a |
| `merge_analysis` | Pool observations and compute every statistic once | no | n/a |
| `generate_brief` | LLM writes only the narrative; numbers come from the analysis; `MarketBrief` validated | `BriefNarrative` | template narrative |

Every fallback is recorded in `run_notes.llm_fallbacks`. No fallback ever creates market data.

## State (`agent/state.py`)

`AgentState` is a `TypedDict`. Values are JSON-friendly dicts so checkpoints are easy to inspect. Four keys use `operator.add` reducers: `batch_results` (parallel workers append), `run_log`, `llm_fallbacks` and `api_errors`. Everything else is last-write-wins.

## Human in the loop

* `clarify` and `approve_plan` call `langgraph.types.interrupt(payload)`. The graph is compiled with a `MemorySaver` checkpointer, so the pause is persisted under the run's `thread_id`.
* The UI reads the payload from `graph.get_state(config).interrupts` and resumes with `graph.invoke(Command(resume=value), config)` on the **same** `thread_id`.
* On resume LangGraph re-runs the interrupted node from its first line, with `interrupt()` now returning the resume value. Both HITL nodes therefore do no LLM calls or side effects before `interrupt()`: questions and plan are produced by the preceding node.
* `st.cache_resource` holds one compiled graph (and its MemorySaver) per Streamlit process, and `st.session_state.thread_id` survives reruns.

## Salary normalisation (`services/salary.py`)

* Report currency: the requested currency if the market's currency matches or an explicit FX rate is configured (`FX_RATES_JSON`). Otherwise the market's native currency, with a note.
* Period: explicit text wins ("per hour", "per month", "LPA", "p.a."). Otherwise magnitude bounds per currency (for example USD: <=250 hourly, <=1,500 daily, <=20,000 monthly, else annual; INR: <=2,000 / <=8,000 / <=150,000). Inferred periods are flagged.
* Annualisation: hours 2080, days 260, weeks 52, months 12 (all configurable).
* Excluded from statistics: missing (not zero), Adzuna-estimated (`salary_is_predicted`), max/min > 5 ("inconsistent"), and currencies with no configured rate. A min > max pair is swapped and flagged.
* Percentiles use pooled per-posting midpoints across all batches (`numpy.percentile`). Batch medians are never combined.

## Confidence (`services/analysis.py::confidence_label`)

| Label | Rule (initial heuristic, configurable) |
|---|---|
| High | n >= 50 and coverage >= 60% and consistent (IQR/median < 1) |
| Medium | n >= 20 and coverage >= 30% |
| Low | anything else |

Coverage means salary disclosure for compensation, and 100% for demand. Skill confidence is capped at Medium because Adzuna returns truncated description snippets. Outlook confidence is capped at Medium because postings measure demand, not candidate supply.

## Hiring outlook (rule-based, 0-6)

demand vs target (0-2) + employer breadth (>=10: 1, >=25: 2) + recency (>=50% posted in the last 14 days: 1) + skill-combination breadth (>=4 tracked skills per posting: 1). Scores <=2 are **Favourable**, 3-4 **Competitive** and >=5 **Hard to fill**. The rule is deterministic so it is explainable and testable, and the LLM cannot change it.
