"""JobFit web app: paste a posting, get the verdict, the resume to send, the proof and the gaps.

    uv run streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app"))

import streamlit as st
import ui

from jobfit import budget
from jobfit.budget import BudgetExceeded
from jobfit.config import load_profile, resume_dir, tracker_path
from jobfit.hooks import Tracer
from jobfit.llm import has_credentials
from jobfit.pipeline import screen
from jobfit.postings import read_posting
from jobfit.report import to_markdown
from jobfit.resumes import load_library
from jobfit.tracker import log_application

st.set_page_config(page_title="JobFit", page_icon="🌸", layout="wide")
st.markdown(ui.CSS, unsafe_allow_html=True)

EXAMPLES = {
    "Clean backend role": "eligible-backend",
    "Onsite 5 days": "caveat-onsite-5-days",
    "ITAR + clearance": "blocked-us-person-clearance",
    "Hidden footer blocker": "blocked-hidden-footer",
}


@st.cache_data(show_spinner=False)
def example_text(posting_id: str) -> str:
    return (ROOT / "evals" / "postings" / f"{posting_id}.txt").read_text(encoding="utf-8")


profile = load_profile()
docs = load_library(resume_dir(), profile)
creds = has_credentials()

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.markdown("### Settings")
    use_llm = st.toggle("Use Claude to read postings", value=creds, disabled=not creds,
                        help="Off = free offline rules. Needs ANTHROPIC_API_KEY in .env.")
    llm_match = st.toggle("Claude resume matching", value=False, disabled=not use_llm,
                          help="Better resume ranking and evidence. About $0.02 per posting.")
    if not creds:
        st.caption("No API key found, so JobFit runs the free offline rules.")
    st.markdown(ui.budget_meter(budget.spent(), budget.budget()), unsafe_allow_html=True)
    st.divider()
    st.markdown("### Your profile")
    st.caption(f"{profile.name}  \n{profile.work_authorization} · graduating {profile.grad_date}  \n"
               f"{'Needs sponsorship later' if profile.needs_sponsorship_future else 'No sponsorship needed'}"
               + (f"  \nIn the US since {profile.us_since}" if profile.us_since else ""))

mode_label = "Claude + rules" if use_llm else "Free offline rules"
st.markdown(ui.hero(profile.name, profile.work_authorization, profile.grad_date, len(docs), mode_label),
            unsafe_allow_html=True)

tab_screen, tab_tracker, tab_resumes, tab_about = st.tabs(["Screen a job", "My applications", "Resumes", "How it works"])

# ------------------------------------------------------------------ screen
with tab_screen:
    left, right = st.columns([5, 6], gap="large")
    with left:
        st.markdown("#### Job posting")
        st.caption("Try an example:")
        cols = st.columns(2)
        for i, (label, pid) in enumerate(EXAMPLES.items()):
            if cols[i % 2].button(label, key=f"ex-{pid}", use_container_width=True):
                st.session_state["posting_text"] = example_text(pid)
                st.session_state["posting_url"] = ""
        src = st.text_input("Posting URL", key="posting_url", placeholder="https://… (optional)")
        text = st.text_area("Or paste the full posting", key="posting_text", height=330,
                            placeholder="Paste everything, including the footer: visa lines often hide there.")
        go = st.button("Screen this job", type="primary", use_container_width=True, disabled=not (src or text))
        if go:
            try:
                posting = read_posting(src) if src else text
            except Exception as e:  # network errors, bad URLs
                st.error(f"Could not open that link: {e}. Paste the text instead.")
                st.stop()
            with st.spinner("Reading the posting…"):
                try:
                    report = screen(posting, mode="llm" if use_llm else "offline",
                                    match_mode="llm" if llm_match else "offline",
                                    profile=profile, resumes=docs, tracer=Tracer())
                except BudgetExceeded as e:
                    st.error(f"Spending cap reached: {e}")
                    st.stop()
                except Exception as e:  # API outage etc.: fall back to the free rules
                    st.warning(f"Claude call failed ({type(e).__name__}); showing the free offline result.")
                    report = screen(posting, mode="offline", profile=profile, resumes=docs, tracer=Tracer())
            st.session_state["report"] = report
            st.session_state["report_url"] = src
            st.session_state.pop("logged", None)

    with right:
        report = st.session_state.get("report")
        if not report:
            st.markdown(ui.empty_state(), unsafe_allow_html=True)
        else:
            st.markdown(ui.verdict_card(report) + ui.stats_row(report), unsafe_allow_html=True)
            parts = [ui.finding(b, "block") for b in report.eligibility.blockers]
            parts += [ui.finding(c, "caveat") for c in report.eligibility.caveats]
            parts += [ui.note(n) for n in report.notes]
            if parts:
                st.markdown('<div class="jf-card"><h4>Why</h4>' + "".join(parts) + "</div>", unsafe_allow_html=True)
            if report.match and report.match.best:
                st.markdown(ui.resume_card(report.match.best, report.match.ranked)
                            + ui.evidence_card(report.match.best) + ui.gaps_card(report.match.gaps),
                            unsafe_allow_html=True)
            st.markdown(ui.salary_card(report.salary_note), unsafe_allow_html=True)
            c1, c2 = st.columns(2)
            if c1.button("Save to my applications", use_container_width=True, disabled="logged" in st.session_state):
                m = report.match
                log_application(report.company, report.title, report.verdict, report.eligibility.status,
                                report.eligibility.blocker_codes, m.best.resume if m and m.best else None,
                                m.best.score if m and m.best else None, st.session_state.get("report_url") or None)
                st.session_state["logged"] = True
                st.rerun()
            if "logged" in st.session_state:
                c1.caption("Saved ✓")
            c2.download_button("Download report", to_markdown(report), file_name="jobfit-report.md",
                               use_container_width=True)
            with st.expander("What JobFit read from the posting"):
                st.json(report.requirements.model_dump(exclude_none=True))
            st.caption("JobFit describes what the posting says. It is not legal advice: "
                       "for edge cases, ask your international student office.")

# ------------------------------------------------------------------ tracker
with tab_tracker:
    path = tracker_path()
    if not path.exists():
        st.markdown(ui.empty_state().replace("Your result will appear here", "No saved applications yet")
                    .replace("Paste a posting on the left, or try one of the examples.",
                             "Screen a job and press “Save to my applications”."), unsafe_allow_html=True)
    else:
        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        counts = {v: sum(r["verdict"] == v for r in rows) for v in ("APPLY", "APPLY_WITH_CAVEAT", "SKIP")}
        a, b, c, d = st.columns(4)
        a.metric("Screened", len(rows))
        b.metric("Apply", counts["APPLY"])
        c.metric("With caution", counts["APPLY_WITH_CAVEAT"])
        d.metric("Skip", counts["SKIP"])
        nice = {"APPLY": "✓ Apply", "APPLY_WITH_CAVEAT": "! With caution", "SKIP": "✕ Skip"}
        st.dataframe([{"Date": r["date"], "Company": r["company"], "Role": r["title"],
                       "Verdict": nice.get(r["verdict"], r["verdict"]), "Resume": r["resume"], "Score": r["score"],
                       "Blockers": r["blockers"].replace(";", ", ")} for r in reversed(rows)],
                     use_container_width=True, hide_index=True)
        st.caption(f"Stored on this computer in {path.name}. Edit the resume column if you send a different one.")

# ------------------------------------------------------------------ resumes
with tab_resumes:
    if not docs:
        st.info("No resumes found. Put PDF, .txt or .md files in the resumes/ folder.")
    for doc in docs:
        flags = (["outdated"] if doc.outdated else []) + (["check GPA"] if doc.warnings else [])
        pills = "".join(f'<span class="jf-pill gap">{ui.esc(x)}</span>' for x in flags)
        warn = "".join(f'<div class="jf-finding caveat"><div class="why">{ui.esc(w)}</div></div>' for w in doc.warnings)
        st.markdown(f'<div class="jf-card"><h4>{ui.esc(doc.name)} {pills}</h4>'
                    f'<div class="jf-muted">{ui.esc(doc.summary)}</div>{warn}</div>', unsafe_allow_html=True)

# ------------------------------------------------------------------ about
with tab_about:
    st.markdown("""
#### How JobFit decides
1. **Read.** Claude (or the free offline rules) pulls the requirements out of the posting, with the exact sentence
   for each one.
2. **Decide.** Plain Python rules compare them with your profile: sponsorship, citizenship and export control,
   clearances, US residency, graduation window, degree, onsite days and experience.
3. **Match.** Your resumes are ranked against the skills, and every claim must point to a real resume line.

**Skip** means a hard blocker (for example "no sponsorship now or in the future" or "U.S. Person only").
**Apply with caution** means you can apply but should check something first (onsite, Public Trust, unclear wording).
**Apply** means no blocker was found. If the posting says nothing about sponsorship, ask before relying on H-1B later.
""")
    st.caption(budget.summary())
