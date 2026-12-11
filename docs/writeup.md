# Talent Market Scout: assessment write-up

## 1. Architecture

The agent is an explicit LangGraph `StateGraph` with 14 nodes over a typed `AgentState`. Two conditional edges carry the core decisions. `assess_clarity → {clarify | plan_search}` asks whether the request is specific enough. `check_results → {broaden_search | prepare_analysis | abort}` asks whether there are enough relevant postings. The second one bounds broadening to two retries through a counter in state. Retrieval is tool calling: `search_jobs` is a LangChain `@tool` wrapping the Adzuna API (pagination, timeouts, bounded backoff, typed errors). It is bound to the model with `bind_tools`, the model chooses the calls, and the results go back to it as `ToolMessage`s. After deduplication and relevance filtering, `prepare_analysis` fans out with `Send` to one `analyze_batch` worker per 200 postings. Each worker returns raw observations (salary midpoints, per-posting skill sets, employer keys) into an `operator.add` reducer, and `merge_analysis` computes every statistic once from the pooled data. That means medians are never averaged and skills are counted once per posting. The final `MarketBrief` is a Pydantic model. The LLM writes only `BriefNarrative` (summary, interpretive insights, advert title, chosen skills). Every number comes from computed analysis, and invented skills or unknown numbers are stripped.

## 2. Human in the loop

Both pauses are real `interrupt()` calls inside nodes, persisted by a `MemorySaver` checkpointer under a per-analysis `thread_id`. The Streamlit app caches the compiled graph with `st.cache_resource` and keeps the `thread_id` in `session_state`. It renders the interrupt payload (questions, or the plan) and resumes with `Command(resume=answers)` on the same thread, so execution continues inside the paused node instead of restarting. Because LangGraph re-runs the interrupted node on resume, the HITL nodes make no LLM calls before `interrupt()`. Plan edits are validated with Pydantic, and an invalid edit routes back to `approve_plan` with an error. Vague answers allow up to two clarification rounds. After that the agent proceeds with the request as stated and records the assumption rather than inventing a discipline.

## 3. Failure modes and handling

* **API failures:** timeouts, 429s and 5xx responses are retried with exponential backoff (honouring `Retry-After`). Auth and bad-request errors fail fast. Missing credentials or all-calls-failed route to `abort` with a clear message. No path substitutes invented postings.
* **Thin data:** fewer than 50 relevant postings triggers broadening (titles, then date range, then filters, then location only when justified). After two retries the agent continues with what it has, flags low sample size and lowers confidence. Zero postings stops the run.
* **Salary quality:** missing pay is not zero, Adzuna-estimated pay is excluded, periods are normalised to annual, and currencies are never mixed without an explicit rate.
* **LLM failures:** each structured call is validated, retried once with the validation error, then sent to the Groq fallback. Each node also has a rule-based fallback that is logged in the run notes, so the agent still works with only Adzuna keys.
* **Known limitations:** Adzuna descriptions are truncated snippets, so skill frequencies are lower bounds. Coverage varies by country. Job postings measure demand, not candidate supply. Period inference by magnitude is a heuristic. The MemorySaver is in-process, so paused sessions do not survive a server restart.

## 4. What's next

A persistent checkpointer (SQLite or Postgres) so sessions survive restarts. Fetching full job pages (where terms allow) for richer skill extraction, with an LLM pass mapped onto the canonical dictionary. A second jobs provider behind the existing `JobsProvider` protocol, for coverage and cross-validation. Live FX rates with timestamped provenance. Historical snapshots to show trend direction rather than a single point. Calibrating the outlook thresholds against real time-to-fill data, and an evaluation set of labelled requests for the clarity classifier.
