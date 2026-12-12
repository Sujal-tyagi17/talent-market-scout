# Sample runs

| Folder | Scenario | Expected behaviour |
|---|---|---|
| `clear_request/` | Data Analyst, Bangalore, India, Entry-level / Junior, INR | No clarification interrupt, then plan approval, fetch, analysis and brief |
| `ambiguous_request/` | Engineer, Texas, USA | Clarification `interrupt()` (discipline, city, seniority), resume on the same thread, then plan approval and brief |

Each folder has `brief.json`, `brief.md` and `run_notes.md`. The run notes include the questions asked, the scripted answers and the full execution log.

## Status of the committed files

Both samples are **real runs** against the live Adzuna API, with Gemini (`gemini-2.5-flash`) as the LLM (`run_notes.data_source = "adzuna_live"`). Things worth noting:

- **Clear request:** no clarification interrupt. It found fewer relevant postings than the target of 50, so it broadened the search twice, then continued and flagged the low sample size. Its LLM summary cited a number not present in the computed facts, so the agent replaced it with a summary built only from the verified figures (recorded in `llm_fallbacks`).
- **Ambiguous request:** it paused with `interrupt()`, received the scripted answers (Software / Austin / Mid-level), resumed on the same thread and completed with no fallbacks.

Results reflect the postings Adzuna returned at run time. Re-running will give different numbers.

To regenerate:

```bash
python -m scripts.run_sample --scenario clear_request
python -m scripts.run_sample --scenario ambiguous_request
```

For an offline pipeline check with synthetic data, use `--mock`. Every mock output is labelled MOCK TEST RUN.
