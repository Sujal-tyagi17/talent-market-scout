"""Reproduce the two required sample runs.

Real run (needs ADZUNA_APP_ID/ADZUNA_APP_KEY, ideally GEMINI_API_KEY):
    python -m scripts.run_sample --scenario both

Offline mock run (synthetic fixture, clearly labelled MOCK in every output):
    python -m scripts.run_sample --scenario both --mock

Outputs: samples/<scenario>/brief.json, brief.md, run_notes.md
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent.graph import ScoutSession  # noqa: E402
from config.settings import get_settings  # noqa: E402
from services.report import run_notes_markdown, to_json, to_markdown  # noqa: E402

SCENARIOS = {
    "clear_request": {"role": "Data Analyst", "location": "Bangalore, India",
                      "seniority": "Entry-level / Junior", "currency": "INR"},
    "ambiguous_request": {"role": "Engineer", "location": "Texas, USA"},
}
# Scripted human answers for the ambiguous scenario, matched to whatever questions the agent asks.
ANSWERS = [
    # Most specific first: location questions often also contain words like "focus".
    (("city", "metro", "all of", "entire", "whole state", "statewide"), "Austin"),
    (("language", "stack for", "tech stack", "framework"), "Python"),
    (("specialization", "specialisation", "frontend", "backend", "full stack"), "Backend"),
    (("kind", "discipline", "type", "which engineer", "field"), "Software"),
    (("senior", "level", "experience"), "Mid-level"),
]


def answer_for(question: str) -> str:
    q = question.lower()
    for keys, ans in ANSWERS:
        if any(k in q for k in keys):
            return ans
    return ""


def run(name: str, session: ScoutSession, data_source: str) -> Path:
    out_dir = ROOT / "samples" / name
    out_dir.mkdir(parents=True, exist_ok=True)
    tid = session.new_thread_id()
    transcript: list[str] = [f"thread_id: {tid}", f"request: {json.dumps(SCENARIOS[name])}"]
    res = session.start(tid, SCENARIOS[name], data_source=data_source)
    while res["status"] == "interrupted":
        intr = res["interrupt"]
        if intr["type"] == "clarification":
            answers = {q: answer_for(q) for q in intr["questions"]}
            transcript.append(f"INTERRUPT clarification round {intr['round']}:")
            transcript += [f"  Q: {q}\n  A: {a or '(blank)'}" for q, a in answers.items()]
            res = session.resume(tid, answers)
        else:
            transcript.append(f"INTERRUPT plan_approval: {json.dumps(intr['plan'])}")
            transcript.append("  -> approved as proposed")
            res = session.resume(tid, {"action": "approve"})
    if res["status"] != "complete":
        print(f"[{name}] FAILED: {res.get('error')}")
        (out_dir / "run_notes.md").write_text(
            f"# {name}: run failed\n\nError: {res.get('error')}\n\n" + "\n".join(transcript) + "\n", encoding="utf-8")
        return out_dir
    brief = res["values"]["brief"]
    (out_dir / "brief.json").write_text(to_json(brief), encoding="utf-8")
    (out_dir / "brief.md").write_text(to_markdown(brief), encoding="utf-8")
    notes = run_notes_markdown(brief) + "\n## HITL transcript\n\n```\n" + "\n".join(transcript) + "\n```\n"
    if data_source == "mock_fixture":
        notes = "> **MOCK TEST RUN - synthetic fixture, not real market data.**\n\n" + notes
    (out_dir / "run_notes.md").write_text(notes, encoding="utf-8")
    print(f"[{name}] complete: {brief['demand']['relevant_postings']} postings, outlook "
          f"{brief['hiring_outlook']['label']} -> {out_dir.relative_to(ROOT)}")
    return out_dir


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", choices=[*SCENARIOS, "both"], default="both")
    ap.add_argument("--mock", action="store_true", help="use the synthetic fixture (labelled MOCK)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING)

    if args.mock:
        from tests.fixtures.mock_adzuna import MockAdzunaProvider
        from tools.jobs_tool import set_jobs_provider
        set_jobs_provider(MockAdzunaProvider(per_query=40))
        data_source = "mock_fixture"
    else:
        if not get_settings().has_adzuna:
            print("ADZUNA_APP_ID / ADZUNA_APP_KEY not set. Add them to .env, or pass --mock for a labelled mock run.")
            return 2
        data_source = "adzuna_live"

    session = ScoutSession()
    for name in (SCENARIOS if args.scenario == "both" else [args.scenario]):
        run(name, session, data_source)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
