# Talent Market Scout

An AI agent that turns a hiring request like *"Data Analyst, Bangalore"* into a talent market brief built from **real job postings**: how many jobs are open, who is hiring, what they pay, which skills they want, and how hard the role will be to fill.

Built with **LangGraph**, **Gemini**, the **Adzuna Jobs API** and **Streamlit**.

## How it works

```mermaid
graph LR
  A[Hiring request] --> B{Clear?}
  B -- no --> C[Ask questions ⏸]
  C --> B
  B -- yes --> D[Search plan]
  D --> E[Approve plan ⏸]
  E --> F[Fetch jobs from Adzuna]
  F --> G{Enough postings?}
  G -- no, max 2 retries --> H[Broaden search]
  H --> F
  G -- yes --> I[Analyse in batches]
  I --> J[Market brief]
```

- **⏸ Human in the loop:** the agent pauses with LangGraph `interrupt()` to ask clarifying questions and to get the search plan approved, then resumes on the same thread with `Command(resume=...)`.
- **Real data only:** the LLM calls a `search_jobs` tool backed by Adzuna. If the API fails, the agent stops with an error instead of inventing results.
- **Numbers are computed, not generated:** salary, skill and demand statistics are calculated in code. The LLM writes only the summary text, and any number it cites that isn't in the data is rejected.
- **Every insight has a confidence label** (High / Medium / Low), with the reason.

## Quick start

You need Python 3.11+ and a free [Adzuna API key](https://developer.adzuna.com/). A [Gemini API key](https://aistudio.google.com/apikey) is recommended.

```bash
git clone https://github.com/Sujal-tyagi17/talent-market-scout.git
cd talent-market-scout
python -m venv .venv
.venv\Scripts\activate             # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env             # macOS/Linux: cp .env.example .env
```

Add your keys to `.env`:

```
ADZUNA_APP_ID=...
ADZUNA_APP_KEY=...
GEMINI_API_KEY=...
```

Run the app:

```bash
streamlit run app.py
```

Then open http://localhost:8501 and click one of the example requests.

## Tests

```bash
pytest -q                     # 72 tests, mocked APIs, no keys needed
python -m scripts.check_llm   # checks your Gemini / Groq keys work
```

To run the live tests against the real APIs, set `RUN_LIVE_TESTS=1` first.

## Sample runs

Both samples are real runs against the live Adzuna API (`samples/`):

| Sample | What happened |
|---|---|
| `clear_request`: Data Analyst, Bangalore, junior | No questions needed. Found 43 relevant postings from 34 employers; below the target of 50 after 2 broadening retries, so the low sample size is flagged. Only 2 postings disclosed salary, so pay figures are marked Low confidence. |
| `ambiguous_request`: Engineer, Texas | The agent paused and asked for the engineering type and the city, resumed with *Software* and *Austin*, and found 41 postings from 28 employers. |

Regenerate them with `python -m scripts.run_sample --scenario clear_request` (or `ambiguous_request`).

## Project structure

```
agent/      LangGraph graph, state, nodes, routing, prompts, Pydantic schemas
tools/      Adzuna client, search_jobs tool, deduplication
services/   LLM provider, salary, skills, analysis, reports
ui/         Streamlit components and dashboard
config/     settings from .env
tests/      pytest suite with mocked APIs
scripts/    sample runner and LLM key check
docs/       architecture, write-up, demo script
```

## Limitations

- Results cover only the postings Adzuna returns, not the whole job market.
- Adzuna returns short description snippets, so skill counts are lower bounds.
- Many postings don't disclose salary; pay stats come only from those that do.
- The hiring outlook is based on job demand only, not on how many candidates are available.
- Paused sessions are kept in memory and are lost if the server restarts.

## Docs

- [Architecture](docs/architecture.md): graph, state and the rules behind each calculation
- [Write-up](docs/writeup.md): one-page assessment summary
- [Demo script](docs/demo_script.md): 2–3 minute walkthrough
