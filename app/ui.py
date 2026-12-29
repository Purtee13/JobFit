"""HTML/CSS building blocks for the Streamlit app.

Every string that comes from a posting, a resume or the model is passed
through `esc()` before it is placed inside HTML, so pasted text can never
inject markup into the page.
"""

from __future__ import annotations

import html

from jobfit.schemas import Finding, Report, ResumeMatch

PALETTE = {
    "plum": "#3A1C3F",     # text
    "grape": "#6B3A8E",    # purple
    "orchid": "#B0468F",   # pink-purple
    "rose": "#D2456F",     # primary pink
    "coral": "#F07E62",    # coral
    "red": "#C8323F",      # red
    "blush": "#FFF7F8",    # page
    "petal": "#FBEAF0",    # soft pink panel
    "lilac": "#F2E9F7",    # soft purple panel
    "peach": "#FFF0EA",    # soft coral panel
    "rosewash": "#FDECEE",  # soft red panel
}

VERDICT_STYLE = {
    "APPLY": {"label": "Apply", "icon": "✓", "fg": PALETTE["grape"], "bg": PALETTE["lilac"],
              "blurb": "No blockers found for your profile."},
    "APPLY_WITH_CAVEAT": {"label": "Apply with caution", "icon": "!", "fg": "#B5482E", "bg": PALETTE["peach"],
                          "blurb": "You can apply, but read the notes first."},
    "SKIP": {"label": "Skip", "icon": "✕", "fg": PALETTE["red"], "bg": PALETTE["rosewash"],
             "blurb": "This posting has a requirement you cannot meet."},
}


def esc(x: object) -> str:
    return html.escape("" if x is None else str(x), quote=True)


CSS = f"""
<style>
:root {{
  --plum: {PALETTE["plum"]}; --grape: {PALETTE["grape"]}; --orchid: {PALETTE["orchid"]};
  --rose: {PALETTE["rose"]}; --coral: {PALETTE["coral"]}; --red: {PALETTE["red"]};
  --petal: {PALETTE["petal"]}; --lilac: {PALETTE["lilac"]}; --peach: {PALETTE["peach"]};
}}
.block-container {{ padding-top: 1.6rem; max-width: 1180px; }}
h1, h2, h3, h4 {{ color: var(--plum); letter-spacing: -0.01em; }}
.jf-hero {{
  background: linear-gradient(120deg, var(--grape) 0%, var(--orchid) 45%, var(--rose) 70%, var(--coral) 100%);
  border-radius: 20px; padding: 26px 30px; color: #fff; margin-bottom: 18px;
  box-shadow: 0 10px 30px rgba(176, 70, 143, 0.22);
}}
.jf-hero h1 {{ color: #fff; font-size: 2.1rem; margin: 0 0 4px 0; font-weight: 800; }}
.jf-hero p {{ margin: 0; font-size: 1.02rem; opacity: 0.95; }}
.jf-chips {{ margin-top: 12px; display: flex; gap: 8px; flex-wrap: wrap; }}
.jf-chip {{ background: rgba(255,255,255,0.18); border: 1px solid rgba(255,255,255,0.35); color: #fff;
  padding: 3px 11px; border-radius: 999px; font-size: 0.82rem; }}
.jf-card {{ background: #fff; border: 1px solid #F1D9E2; border-radius: 16px; padding: 18px 20px;
  margin-bottom: 14px; box-shadow: 0 2px 10px rgba(58, 28, 63, 0.05); }}
.jf-card h4 {{ margin: 0 0 8px 0; font-size: 1.02rem; }}
.jf-verdict {{ border-radius: 18px; padding: 20px 22px; margin-bottom: 14px; display: flex; gap: 18px;
  align-items: center; border: 1px solid rgba(0,0,0,0.04); }}
.jf-verdict .icon {{ width: 56px; height: 56px; border-radius: 50%; display: flex; align-items: center;
  justify-content: center; font-size: 1.7rem; font-weight: 800; color: #fff; flex-shrink: 0; }}
.jf-verdict .label {{ font-size: 1.65rem; font-weight: 800; line-height: 1.1; }}
.jf-verdict .sub {{ color: var(--plum); opacity: 0.8; margin-top: 3px; }}
.jf-verdict .job {{ color: var(--plum); font-weight: 600; margin-top: 6px; }}
.jf-finding {{ border-left: 4px solid; border-radius: 10px; padding: 11px 14px; margin: 8px 0; background: #fff; }}
.jf-finding.block {{ border-color: var(--red); background: {PALETTE["rosewash"]}; }}
.jf-finding.caveat {{ border-color: var(--coral); background: var(--peach); }}
.jf-finding.note {{ border-color: var(--orchid); background: var(--lilac); }}
.jf-finding .why {{ font-weight: 650; color: var(--plum); }}
.jf-finding .quote {{ font-style: italic; color: #5d4561; margin-top: 4px; font-size: 0.92rem; }}
.jf-finding .flag {{ font-size: 0.78rem; color: var(--red); margin-top: 3px; }}
.jf-stats {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 14px; }}
.jf-stat {{ background: #fff; border: 1px solid #F1D9E2; border-radius: 14px; padding: 10px 14px; }}
.jf-stat .k {{ font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.06em; color: #8a6d8d; }}
.jf-stat .v {{ font-size: 1.2rem; font-weight: 700; color: var(--plum); }}
.jf-bar {{ height: 9px; background: var(--petal); border-radius: 999px; overflow: hidden; margin: 6px 0 2px 0; }}
.jf-bar > span {{ display: block; height: 100%; border-radius: 999px;
  background: linear-gradient(90deg, var(--rose), var(--coral)); }}
.jf-rank {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 7px 0;
  border-bottom: 1px dashed #F1D9E2; font-size: 0.93rem; }}
.jf-rank:last-child {{ border-bottom: none; }}
.jf-rank .name {{ font-family: ui-monospace, Menlo, monospace; font-size: 0.86rem; color: var(--plum); }}
.jf-rank .name {{ flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.jf-rank .mini {{ width: 150px; flex-shrink: 0; }}
.jf-rank b {{ width: 28px; text-align: right; }}
.jf-pill {{ display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 0.82rem; margin: 3px 4px 3px 0;
  background: var(--lilac); color: var(--grape); border: 1px solid #E3D2EE; }}
.jf-pill.gap {{ background: var(--peach); color: #A6452D; border-color: #F7D3C6; }}
.jf-pill.have {{ background: var(--petal); color: #9C2F55; border-color: #F3CBD8; }}
.jf-ev {{ padding: 6px 0; font-size: 0.92rem; border-bottom: 1px solid #F7E6EC; }}
.jf-ev:last-child {{ border-bottom: none; }}
.jf-ev code {{ background: var(--petal); color: #9C2F55; padding: 1px 6px; border-radius: 6px; font-size: 0.8rem; }}
.jf-empty {{ text-align: center; padding: 46px 20px; color: #7d6380; border: 2px dashed #F1D0DC;
  border-radius: 18px; background: #fff; }}
.jf-empty .big {{ font-size: 2.4rem; }}
.jf-muted {{ color: #7d6380; font-size: 0.85rem; }}
div.stButton > button[kind="primary"] {{ background: linear-gradient(90deg, var(--rose), var(--coral));
  border: none; font-weight: 700; color: #fff; }}
div.stButton > button[kind="primary"]:hover {{ filter: brightness(1.05); color: #fff; }}
section[data-testid="stSidebar"] {{ background: linear-gradient(180deg, #FBEAF0 0%, #F2E9F7 100%); }}
.stTabs [data-baseweb="tab-list"] {{ gap: 6px; }}
.stTabs [data-baseweb="tab"] {{ background: #fff; border-radius: 12px 12px 0 0; padding: 8px 16px;
  border: 1px solid #F1D9E2; border-bottom: none; }}
.stTabs [aria-selected="true"] {{ background: var(--petal); color: var(--rose); font-weight: 700; }}
</style>
"""


def hero(profile_name: str, auth: str, grad: str, n_resumes: int, mode: str) -> str:
    chips = [f"{esc(auth)} · grad {esc(grad)}", f"{n_resumes} resumes", esc(mode)]
    chip_html = "".join(f'<span class="jf-chip">{c}</span>' for c in chips)
    return (f'<div class="jf-hero"><h1>JobFit</h1>'
            f"<p>Paste a job posting and see in seconds whether you can apply, which resume to send and what's missing.</p>"
            f'<div class="jf-chips">{chip_html}</div></div>')


def verdict_card(r: Report) -> str:
    s = VERDICT_STYLE[r.verdict]
    job = " · ".join(esc(x) for x in (r.company, r.title) if x) or "Job posting"
    return (f'<div class="jf-verdict" style="background:{s["bg"]}">'
            f'<div class="icon" style="background:{s["fg"]}">{s["icon"]}</div>'
            f'<div><div class="label" style="color:{s["fg"]}">{s["label"]}</div>'
            f'<div class="sub">{s["blurb"]}</div><div class="job">{job}</div></div></div>')


def stats_row(r: Report) -> str:
    cost = "free" if r.stats.cost_usd == 0 else f"${r.stats.cost_usd:.4f}"
    items = [("Eligibility", r.eligibility.status.title()), ("Time", f"{r.stats.latency_s:.1f}s"), ("Cost", cost)]
    return '<div class="jf-stats">' + "".join(
        f'<div class="jf-stat"><div class="k">{k}</div><div class="v">{esc(v)}</div></div>' for k, v in items) + "</div>"


def finding(f: Finding, kind: str) -> str:
    quote = f'<div class="quote">“{esc(f.quote)}”</div>' if f.quote else ""
    flag = "" if f.quote_verified else '<div class="flag">Quote not found word for word in the posting; check it.</div>'
    return f'<div class="jf-finding {kind}"><div class="why">{esc(f.reason)}</div>{quote}{flag}</div>'


def note(text: str) -> str:
    return f'<div class="jf-finding note"><div class="why">{esc(text.replace("ℹ️", "").strip())}</div></div>'


def bar(score: int) -> str:
    pct = max(0, min(100, int(score)))
    return f'<div class="jf-bar"><span style="width:{pct}%"></span></div>'


def resume_card(best: ResumeMatch, ranked: list[ResumeMatch]) -> str:
    rows = "".join(
        f'<div class="jf-rank"><span class="name">{esc(m.resume)}</span>'
        f'<span class="mini">{bar(m.score)}</span><b>{m.score}</b></div>' for m in ranked[:5])
    have = "".join(f'<span class="jf-pill have">{esc(s)}</span>' for s in best.required_covered + best.preferred_covered)
    warn = "".join(f'<div class="jf-finding caveat"><div class="why">{esc(w)}</div></div>' for w in best.warnings)
    return (f'<div class="jf-card"><h4>Best resume to send</h4>'
            f'<div style="font-size:1.15rem;font-weight:700;color:var(--rose)">{esc(best.resume)}</div>'
            f'{bar(best.score)}<div class="jf-muted">Match score {best.score}/100</div>'
            f'<p style="margin:10px 0 6px 0">{esc(best.rationale)}</p>'
            f'{"<div>" + have + "</div>" if have else ""}{warn}'
            f'<h4 style="margin-top:14px">All resumes</h4>{rows}</div>')


def evidence_card(best: ResumeMatch) -> str:
    if not best.evidence:
        return ""
    items = "".join(
        f'<div class="jf-ev"><b>{esc(e.requirement)}</b> <code>{esc(e.resume)}:{esc(e.line_id)}</code><br>'
        f'<span class="jf-muted">{esc(e.quote)}</span></div>' for e in best.evidence)
    return f'<div class="jf-card"><h4>Proof from your resume</h4>{items}</div>'


def gaps_card(gaps: list[str]) -> str:
    if not gaps:
        return ""
    pills = "".join(f'<span class="jf-pill gap">{esc(g)}</span>' for g in gaps)
    return (f'<div class="jf-card"><h4>Skills no resume shows</h4>{pills}'
            f'<div class="jf-muted" style="margin-top:8px">Add these only if they are true.</div></div>')


def salary_card(text: str | None) -> str:
    return f'<div class="jf-card"><h4>Salary</h4>{esc(text)}</div>' if text else ""


def empty_state() -> str:
    return ('<div class="jf-empty"><div class="big">🌸</div>'
            '<div style="font-weight:700;color:#3A1C3F;margin:6px 0">Your result will appear here</div>'
            "Paste a posting on the left, or try one of the examples.</div>")


def budget_meter(spent: float, cap: float) -> str:
    pct = 0 if cap <= 0 else min(100, spent / cap * 100)
    return (f'<div class="jf-muted"><b>API spend</b> ${spent:.2f} of ${cap:.2f}</div>'
            f'<div class="jf-bar"><span style="width:{pct:.1f}%"></span></div>')
