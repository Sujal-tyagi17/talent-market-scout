"""Global CSS: a restrained, Linear/Vercel-like dark surface."""

ACCENT = "#7C6CF2"
MUTED = "#8A8A93"
BORDER = "#232328"
SURFACE = "#141417"
SERIES = "#7C6CF2"
SERIES_2 = "#3FB68B"

CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');
html, body, [class*="css"], .stMarkdown, .stTextInput, .stSelectbox, button {{
  font-family: 'Inter', system-ui, sans-serif !important; letter-spacing: -0.01em;
}}
.block-container {{ padding-top: 2.2rem; max-width: 1180px; }}
header[data-testid="stHeader"] {{ background: transparent; }}
#MainMenu, footer {{ visibility: hidden; }}
h1, h2, h3 {{ letter-spacing: -0.03em; font-weight: 600; }}

.ts-brand {{ display:flex; align-items:center; gap:.6rem; margin-bottom:.25rem; }}
.ts-logo {{ width:28px; height:28px; border-radius:8px;
  background: radial-gradient(circle at 30% 30%, #A99DFF, {ACCENT} 55%, #3B2FA8); box-shadow:0 0 24px #7C6CF255; }}
.ts-brand-name {{ font-weight:600; font-size:1.05rem; }}
.ts-brand-tag {{ color:{MUTED}; font-size:.78rem; border:1px solid {BORDER}; padding:2px 8px; border-radius:999px; }}
.ts-hero {{ font-size:2.3rem; font-weight:650; line-height:1.1; margin:.6rem 0 .4rem 0; letter-spacing:-0.04em;
  background: linear-gradient(180deg,#FFFFFF, #A1A1AA); -webkit-background-clip:text; -webkit-text-fill-color:transparent; }}
.ts-sub {{ color:{MUTED}; font-size:1rem; max-width:720px; margin-bottom:1.4rem; }}

.ts-card {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:12px; padding:1rem 1.1rem; min-height:118px; }}
.ts-kpi-label {{ color:{MUTED}; font-size:.78rem; text-transform:uppercase; letter-spacing:.06em; }}
.ts-kpi-value {{ font-size:1.75rem; font-weight:650; margin-top:.2rem; letter-spacing:-0.03em; }}
.ts-kpi-value.sm {{ font-size:1.2rem; line-height:1.35; margin-top:.45rem; }}
.ts-kpi-foot {{ color:{MUTED}; font-size:.78rem; margin-top:.15rem; }}

.ts-chip {{ display:inline-block; font-size:.72rem; padding:2px 8px; border-radius:999px; border:1px solid {BORDER};
  color:#D4D4D8; margin-right:4px; }}
.ts-chip.High {{ border-color:#2E7D5B; color:#5FD3A0; background:#0F2A20; }}
.ts-chip.Medium {{ border-color:#8A6D1F; color:#F2C94C; background:#2A2210; }}
.ts-chip.Low {{ border-color:#7A2E2E; color:#F28B82; background:#2A1212; }}
.ts-chip.mock {{ border-color:#7A2E2E; color:#F28B82; }}

.ts-outlook {{ display:flex; gap:1rem; align-items:center; }}
.ts-outlook-badge {{ font-weight:650; font-size:1.1rem; padding:.45rem .9rem; border-radius:10px; }}
.ts-outlook-badge.Favourable {{ background:#0F2A20; color:#5FD3A0; border:1px solid #2E7D5B; }}
.ts-outlook-badge.Competitive {{ background:#2A2210; color:#F2C94C; border:1px solid #8A6D1F; }}
.ts-outlook-badge.Hard {{ background:#2A1212; color:#F28B82; border:1px solid #7A2E2E; }}

.ts-steps {{ display:flex; gap:.4rem; margin: .2rem 0 1.4rem 0; flex-wrap:wrap; }}
.ts-step {{ font-size:.78rem; color:{MUTED}; padding:4px 10px; border-radius:999px; border:1px solid {BORDER}; }}
.ts-step.active {{ color:#fff; border-color:{ACCENT}; background:#7C6CF222; }}
.ts-step.done {{ color:#C4C4CC; }}

.ts-agent {{ border-left:2px solid {ACCENT}; padding:.2rem 0 .2rem .9rem; margin:.4rem 0 1rem 0; }}
.ts-agent-name {{ color:{ACCENT}; font-size:.75rem; font-weight:600; text-transform:uppercase; letter-spacing:.08em; }}
.ts-mono {{ font-family:'JetBrains Mono', monospace; font-size:.78rem; color:{MUTED}; }}
.ts-section {{ font-size:.78rem; color:{MUTED}; text-transform:uppercase; letter-spacing:.08em; margin:1.4rem 0 .5rem 0; }}
.ts-banner {{ border:1px solid #7A2E2E; background:#2A1212; color:#F8B4AE; padding:.7rem 1rem; border-radius:10px; margin-bottom:1rem; }}

.ts-warn {{ border:1px solid #8A6D1F; background:#221c0c; border-radius:10px; padding:.75rem 1rem .4rem; margin:.6rem 0 .4rem 0; }}
.ts-warn-title {{ color:#F2C94C; font-weight:600; font-size:.9rem; margin-bottom:.3rem; }}
.ts-warn ul {{ margin:0 0 .3rem 1.1rem; padding:0; color:#E8DDB5; font-size:.88rem; }}
.ts-result-title {{ font-size:1.7rem; font-weight:650; letter-spacing:-0.03em; }}
.ts-dim {{ color:{MUTED}; }}
.ts-outlook-badge.sm {{ font-size:.75rem; padding:3px 10px; border-radius:999px; margin-left:4px; }}
.ts-ex-title {{ font-weight:600; font-size:.95rem; }}
.ts-ex-hint {{ color:{MUTED}; font-size:.8rem; margin-bottom:.4rem; }}
.ts-howto {{ color:#C4C4CC; font-size:.84rem; line-height:1.6; }}
div[data-testid="stForm"] {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:14px; padding:1.2rem 1.2rem .6rem; }}
.stButton>button, .stDownloadButton>button, div[data-testid="stFormSubmitButton"]>button {{
  border-radius:8px; border:1px solid {BORDER}; font-weight:500; }}
div[data-testid="stFormSubmitButton"]>button[kind="primaryFormSubmit"], .stButton>button[kind="primary"] {{
  background:{ACCENT}; border-color:{ACCENT}; color:white; }}
div[data-testid="stTabs"] button {{ font-size:.9rem; }}
div[data-testid="stExpander"] {{ border:1px solid {BORDER}; border-radius:10px; background:{SURFACE}; }}
section[data-testid="stSidebar"] {{ background:#0E0E11; border-right:1px solid {BORDER}; }}
</style>
"""
