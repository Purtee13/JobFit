"""Streamlit UI: paste a posting, see the verdict card, resume pick, gaps and evidence quotes.

    uv run streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st

from jobfit import budget
from jobfit.budget import BudgetExceeded
from jobfit.config import load_profile, resume_dir
from jobfit.hooks import Tracer
from jobfit.llm import has_credentials
from jobfit.pipeline import screen
from jobfit.postings import read_posting
from jobfit.resumes import load_library
from jobfit.tracker import log_application

st.set_page_config(page_title="JobFit", page_icon="🎯", layout="wide")
st.title("JobFit")
st.caption("Screen a job posting for visa blockers, pick the right resume, and see honest gaps.")

profile = load_profile()
docs = load_library(resume_dir(), profile)

with st.sidebar:
    st.subheader("Settings")
    creds = has_credentials()
    use_llm = st.toggle("Use Claude", value=creds, disabled=not creds,
                        help="Off = offline rules only. Needs ANTHROPIC_API_KEY.")
    llm_match = st.toggle("Claude resume matching", value=False, disabled=not use_llm)
    st.subheader("Resume library")
    for d in docs:
        st.markdown(f"{'~~' if d.outdated else ''}`{d.name}`{'~~ outdated' if d.outdated else ''}  \n{d.summary}")
    st.caption(budget.summary())
    st.caption(f"Profile: {profile.name} · {profile.work_authorization} · grad {profile.grad_date}")

src = st.text_input("Posting URL (optional)")
text = st.text_area("…or paste the posting text", height=260)

if st.button("Screen posting", type="primary", disabled=not (src or text)):
    try:
        posting = read_posting(src) if src else text
    except Exception as e:  # network errors, bad URLs
        st.error(f"Could not fetch the URL: {e}")
        st.stop()
    mode = "llm" if use_llm else "offline"
    with st.spinner("Screening…"):
        try:
            report = screen(posting, mode=mode, match_mode="llm" if llm_match else "offline",
                            profile=profile, resumes=docs, tracer=Tracer())
        except BudgetExceeded as e:
            st.error(str(e))
            st.stop()
    st.session_state["report"] = report
    st.session_state["url"] = src

report = st.session_state.get("report")
if report:
    color = {"APPLY": "green", "APPLY_WITH_CAVEAT": "orange", "SKIP": "red"}[report.verdict]
    st.markdown(f"## :{color}[{report.verdict.replace('_', ' ')}]")
    st.markdown(f"**{report.company or ''}** {report.title or ''}")
    c1, c2, c3 = st.columns(3)
    c1.metric("Eligibility", report.eligibility.status)
    c2.metric("Latency", f"{report.stats.latency_s:.1f}s")
    c3.metric("Cost", f"${report.stats.cost_usd:.4f}")

    for b in report.eligibility.blockers:
        st.error(f"**{b.reason}**\n\n> {b.quote or '(no quote)'}")
    for c in report.eligibility.caveats:
        st.warning(f"**{c.reason}**\n\n> {c.quote or '(no quote)'}")

    if report.match and report.match.best:
        best = report.match.best
        st.subheader(f"Resume pick: {best.resume} ({best.score}/100)")
        st.write(best.rationale)
        for w in best.warnings:
            st.warning(w)
        if len(report.match.ranked) > 1:
            st.caption("Ranking: " + ", ".join(f"{m.resume} ({m.score})" for m in report.match.ranked))
        with st.expander("Evidence (resume:line)", expanded=True):
            for e in best.evidence:
                st.markdown(f"- **{e.requirement}** · `{e.resume}:{e.line_id}` — {e.quote}")
        if report.match.gaps:
            st.subheader("Gaps")
            st.write(", ".join(report.match.gaps))
            st.caption("No resume shows these. Only add them if they are true.")
    if report.salary_note:
        st.info(report.salary_note)
    with st.expander("Extracted requirements"):
        st.json(report.requirements.model_dump())
    if st.button("Log to tracker"):
        m = report.match
        path = log_application(report.company, report.title, report.verdict, report.eligibility.status,
                               report.eligibility.blocker_codes, m.best.resume if m and m.best else None,
                               m.best.score if m and m.best else None, st.session_state.get("url") or None)
        st.success(f"Logged to {path}")
    st.caption("Visa notes describe what the posting says, not legal advice. Ask your international student office for edge cases.")
