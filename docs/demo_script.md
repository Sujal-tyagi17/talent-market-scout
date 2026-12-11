# Demo script (about 2.5 minutes)

**Before you start:** `.env` has real Adzuna and Gemini keys, `streamlit run app.py` is open, and the README graph is in a second tab.

### 0:00 - Problem (15s)
"Recruiters at Joveo need to know, before writing an advert, how much demand there is, what employers pay, which skills to ask for and how hard the hire will be. Talent Market Scout is a LangGraph agent that answers that from real Adzuna postings, and it asks a human when it is unsure."

### 0:15 - Architecture (30s)
Open the **Architecture** tab.
"It's an explicit StateGraph with a typed state. There are two conditional decisions: is the request clear, and do we have enough postings? There are two real `interrupt()` pauses: clarification and plan approval. The checkpointer is MemorySaver, keyed by a thread ID. Retrieval is a LangChain `@tool` bound to the model. Analysis fans out with `Send` in batches of 200 and merges from raw observations."

### 0:45 - Ambiguous request, pause and resume (40s)
Click the **Engineer · Texas, USA** example, then **Analyze market**.
"The agent judged 'Engineer' ambiguous. The graph is now paused inside the `clarify` node. Note the thread ID in the sidebar."
Answer *Software* / *Austin* / *Mid-level* and submit.
"That resumed the same thread with `Command(resume=...)`. It didn't restart: the next screen is the second interrupt, plan approval."
Open **Edit plan**, show the title variants, then click **Approve and search**.

### 1:25 - Real tool calling (20s)
Point at the live progress panel.
"The model chose the `search_jobs` calls. Each one is a real paginated Adzuna request. After that come dedup, relevance filtering and the sufficiency check. Below target, it would broaden, at most twice."

### 1:45 - Market brief (35s)
**Dashboard:** KPI cards, hiring outlook, then the employer, salary, skills and recency charts.
"Every number comes from the retrieved postings. Salary uses only employer-disclosed pay, normalised to annual. Adzuna's estimated salaries are excluded. Each insight has a High, Medium or Low label with the reason."
**Market brief** tab: recommendation, then limitations, then run notes (the questions and answers are recorded). Download the JSON and CSV.

### 2:20 - Engineering decisions (15s)
"Three choices worth calling out. One: the LLM writes narrative only; statistics are computed and Pydantic-validated. Two: every LLM step has a logged rule-based fallback, but data never has a fallback. Three: 64 tests cover routing, interrupt and resume, batching, salary normalisation and API failures, all with mocked responses."
