"""Small presentational helpers (HTML snippets rendered via st.markdown)."""
from __future__ import annotations

import html

import streamlit as st

STEPS = ["Request", "Clarify", "Plan approval", "Fetch & analyse", "Brief"]


def esc(x) -> str:
    return html.escape(str(x))


def brand():
    st.markdown(
        '<div class="ts-brand"><div class="ts-logo"></div>'
        '<span class="ts-brand-name">Joveo Talent Market Scout</span>'
        '<span class="ts-brand-tag">LangGraph agent</span></div>',
        unsafe_allow_html=True,
    )


def stepper(active: int, skipped: set[int] = frozenset()):
    parts = []
    for i, name in enumerate(STEPS):
        cls = "active" if i == active else ("done" if i < active else "")
        label = f"{name} (skipped)" if i in skipped else name
        parts.append(f'<span class="ts-step {cls}">{i + 1}. {esc(label)}</span>')
    st.markdown(f'<div class="ts-steps">{"".join(parts)}</div>', unsafe_allow_html=True)


def kpi(label: str, value: str, foot: str = "", chip: str | None = None):
    chip_html = f' <span class="ts-chip {esc(chip)}">{esc(chip)}</span>' if chip else ""
    st.markdown(
        f'<div class="ts-card"><div class="ts-kpi-label">{esc(label)}{chip_html}</div>'
        f'<div class="ts-kpi-value">{esc(value)}</div><div class="ts-kpi-foot">{esc(foot)}</div></div>',
        unsafe_allow_html=True,
    )


def chip(text: str, cls: str = "") -> str:
    return f'<span class="ts-chip {esc(cls)}">{esc(text)}</span>'


def section(title: str):
    st.markdown(f'<div class="ts-section">{esc(title)}</div>', unsafe_allow_html=True)


def agent_says(text: str, name: str = "Scout agent"):
    st.markdown(f'<div class="ts-agent"><div class="ts-agent-name">{esc(name)}</div>{esc(text)}</div>',
                unsafe_allow_html=True)


def outlook_badge(label: str, explanation: str, confidence: str):
    cls = "Hard" if label.startswith("Hard") else label
    st.markdown(
        f'<div class="ts-card"><div class="ts-kpi-label">Hiring outlook {chip(confidence, confidence)}</div>'
        f'<div class="ts-outlook" style="margin-top:.5rem"><span class="ts-outlook-badge {cls}">{esc(label)}</span>'
        f'<span style="color:#C4C4CC">{esc(explanation)}</span></div></div>',
        unsafe_allow_html=True,
    )


def banner(text: str):
    st.markdown(f'<div class="ts-banner">{esc(text)}</div>', unsafe_allow_html=True)


def mermaid(code: str, height: int = 760):
    # Trusted input only: the Mermaid source is generated from our own compiled graph.
    st.iframe(
        f"""<!doctype html><html><body style="margin:0;background:#0B0B0D">
        <div class="mermaid" style="background:#0B0B0D">{html.escape(code)}</div>
        <script type="module">
          import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs';
          mermaid.initialize({{startOnLoad:true, theme:'dark', themeVariables:{{fontFamily:'Inter'}}}});
        </script></body></html>""",
        height=height,
    )
