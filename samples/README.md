# Sample runs

| Folder | Scenario | Expected behaviour |
|---|---|---|
| `clear_request/` | Data Analyst, Bangalore, India, Entry-level / Junior, INR | No clarification interrupt, then plan approval, fetch, analysis and brief |
| `ambiguous_request/` | Engineer, Texas, USA | Clarification `interrupt()` (discipline, city, seniority), resume on the same thread, then plan approval and brief |

Each folder has `brief.json`, `brief.md` and `run_notes.md`. The run notes include the questions asked, the scripted answers and the full execution log.

## Status of the committed files

The files currently committed were generated with `--mock`, because no Adzuna credentials were available in the build environment. They are labelled **MOCK TEST RUN** at the top of every file and in `run_notes.data_source = "mock_fixture"`. Their employers are "Mock Employer NN" and their URLs point to `example.invalid`. They show the pipeline and output format only, **not real market findings**.

To replace them with real results:

```bash
# with ADZUNA_APP_ID / ADZUNA_APP_KEY (and GEMINI_API_KEY) in .env
python -m scripts.run_sample --scenario both
```

Real runs are marked `data_source: adzuna_live`.
