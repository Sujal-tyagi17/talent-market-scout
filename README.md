# Joveo Talent Market Scout

An AI agent that turns a hiring request ("Data Analyst, Bangalore") into an evidence-backed talent market brief: how many relevant jobs are open, who is hiring, what they pay, which skills they ask for, how competitive the market is, and what title, salary band and skills to put in the advert. Every statistic comes from **real Adzuna job postings**, and every insight carries a High, Medium or Low confidence label.

It is built as an explicit **LangGraph** state machine with real human-in-the-loop pauses, model-driven tool calling and Pydantic-validated output.

## Features

- **Two genuine HITL pauses** using `interrupt()` and `Command(resume=...)` on a persistent `thread_id` (MemorySaver):
  1. clarification questions when a request is ambiguous ("Engineer, Texas")
  2. search-plan approval, with validated edits
- **Tool calling:** `search_jobs` is a LangChain `@tool` over the Adzuna API, bound to the LLM with `bind_tools`. It handles pagination, timeouts, 429/5xx backoff, and typed errors for missing credentials or invalid responses.
- **Deduplication and relevance:** by URL/id and normalised (title, employer, location); title-family and seniority filtering.
- **Adaptive broadening:** if fewer than the target number of postings are found, it widens titles, then the date range, then filters. At most 2 retries, after which it continues and states the low sample size.
- **Batch analysis with `Send`:** parallel workers of at most 200 postings; final stats are computed from pooled raw observations (no averaging of medians).
- **Compensation:** one currency and an annual period; hourly, daily, weekly and monthly pay handled; missing pay is never treated as zero; Adzuna-estimated salaries excluded.
- **Skills:** one normalisation dictionary (PowerBI → Power BI, Postgres → PostgreSQL), counted once per posting, raw variants kept.
- **Confidence labels and hiring outlook** (Favourable / Competitive / Hard to fill) from transparent rules.
- **Structured output:** the final `MarketBrief` is validated. The LLM writes the narrative only, and invented skills or unknown numbers are removed.
- **Streamlit dashboard:** request form, clarification, plan approval, KPI cards and charts, final brief, and JSON / Markdown / CSV / run-notes downloads.
- **Graceful degradation:** with no LLM key, every LLM step falls back to a logged rule-based path. Data never falls back: no API data means no report.

## Architecture

```
START → intake → assess_clarity ─clear→ plan_search → approve_plan⏸ → fetch_jobs → dedupe_filter → check_results
                       │  ▲                                                     ▲                        │
                 ambiguous│  └── clarify⏸ (interrupt / resume)                      └── broaden_search ←─ insufficient (≤2)
                                                                                                         │ sufficient / exhausted
                prepare_analysis ═Send═▶ analyze_batch ×N ─▶ merge_analysis ─▶ generate_brief ─▶ END
                (any fatal path → abort → END)
```

Full diagram, node table, state reducers, salary rules and confidence thresholds are in **[docs/architecture.md](docs/architecture.md)**. The app's *Architecture* tab renders the compiled graph live.

| Layer | Folder |
|---|---|
| Graph, state, nodes, routing, prompts, schemas | `agent/` |
| Adzuna client, `@tool`, dedup and relevance | `tools/` |
| LLM provider, salary, skills, analysis, reports | `services/` |
| Streamlit components and dashboard | `ui/`, `app.py` |
| Config from env | `config/settings.py` |

## Technology stack

Python 3.11+, LangGraph 1.x, LangChain Core, Gemini (`langchain-google-genai`) with Groq fallback (`langchain-groq`), Pydantic v2, Adzuna Jobs API, Pandas, NumPy, Streamlit, Plotly, Pytest.

## Human in the loop: how it works

1. `assess_clarity` decides the request is ambiguous and writes the questions to state.
2. The `clarify` node calls `interrupt({"type": "clarification", "questions": [...]})`. The graph checkpoint is saved under the run's `thread_id`, and `invoke` returns.
3. The UI reads the payload from `graph.get_state(config).interrupts` and shows the questions.
4. On submit, the UI calls `graph.invoke(Command(resume=answers), config)` with the **same** `thread_id`. LangGraph re-enters `clarify`, `interrupt()` returns the answers, and the run continues. Nothing restarts.
5. `approve_plan` works the same way with `{"action": "approve" | "edit" | "cancel"}`.

## Setup

### 1. API keys

| Variable | Where to get it | Required |
|---|---|---|
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | https://developer.adzuna.com/ → Register → Dashboard | **Yes** (no data without it) |
| `GEMINI_API_KEY` | https://aistudio.google.com/apikey | Recommended |
| `GROQ_API_KEY` | https://console.groq.com/keys | Optional fallback |

Model names are configurable (`GEMINI_MODEL`, default `gemini-3.5-flash`; `GROQ_MODEL`, default `llama-3.3-70b-versatile`). If a provider retires a model, change it in `.env`.

### 2. Install

```bash
git clone https://github.com/Sujal-tyagi17/talent-market-scout.git
cd talent-market-scout
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
# edit .env and add your keys
```

### 3. Run

```bash
streamlit run app.py
```

Open http://localhost:8501.

### 4. Tests

```bash
pytest -q                                              # 64 unit/graph tests, mocked APIs, no keys needed
RUN_LIVE_TESTS=1 pytest tests/test_integration_live.py -v   # real Adzuna (and LLM) integration
```

### 5. Sample runs

```bash
python -m scripts.run_sample --scenario both          # real Adzuna data -> samples/*/
python -m scripts.run_sample --scenario both --mock   # offline, outputs labelled MOCK
```

The committed samples in `samples/` are labelled **MOCK** until you regenerate them with real keys (see `samples/README.md`).

## Configuration

See `.env.example`. Key knobs: `TARGET_POSTINGS` (50), `MAX_BROADEN_RETRIES` (2), `BATCH_SIZE` (200), `HOURS_PER_YEAR` / `DAYS_PER_YEAR` / `WEEKS_PER_YEAR` / `MONTHS_PER_YEAR`, and `FX_RATES_JSON` (currency conversion is off unless you set explicit rates).

## Known limitations

- Results cover only the postings Adzuna returns for the executed queries, not the whole market. Coverage varies by country.
- Adzuna returns truncated description snippets, so skill frequencies are lower bounds and skill confidence is capped at Medium.
- Pay-period detection falls back to a magnitude heuristic when the text gives no period. Those observations are flagged.
- The hiring outlook is a directional, demand-side assessment. It does not measure candidate supply or applicant ratios.
- `MemorySaver` is in-memory: paused sessions survive Streamlit reruns but not a server restart. Swapping in `SqliteSaver` is a one-line change.
- Relevance filtering is title-based. Location filtering is delegated to Adzuna's `where` parameter.

## Docs

- [docs/architecture.md](docs/architecture.md): graph, state, rules
- [docs/writeup.md](docs/writeup.md): one-page assessment write-up
- [docs/demo_script.md](docs/demo_script.md): 2-3 minute demo walkthrough
