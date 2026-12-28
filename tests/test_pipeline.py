import asyncio
import json

from jobfit.config import ROOT, load_profile
from jobfit.pipeline import screen_file
from jobfit.postings import html_to_text
from jobfit.report import to_markdown
from jobfit.resumes import load_library

POSTINGS = ROOT / "evals" / "postings"


def run(name):
    profile = load_profile(ROOT / "profile.example.yaml")
    docs = load_library(ROOT / "data" / "sample_resumes", profile)
    return screen_file(POSTINGS / f"{name}.txt", mode="offline", profile=profile, resumes=docs)


def test_blocked_posting_end_to_end():
    r = run("blocked-us-person-clearance")
    assert r.verdict == "SKIP" and set(r.eligibility.blocker_codes) == {"us_person", "clearance"}
    assert r.match is None
    md = to_markdown(r)
    assert "SKIP" in md and "U.S. Person" in md


def test_eligible_posting_end_to_end():
    r = run("eligible-ai-researcher")
    assert r.verdict == "APPLY" and r.match.best.resume == "Resume_ml_ai.md"
    assert r.salary_note and "165,000" in r.salary_note


def test_all_labeled_samples_offline():
    labels = [json.loads(x) for x in (ROOT / "evals" / "labels.jsonl").read_text().splitlines() if x.strip()]
    for lb in labels:
        assert run(lb["id"]).eligibility.status == lb["expected_status"], lb["id"]


def test_html_to_text():
    html = "<html><head><style>x{}</style></head><body><h1>Engineer</h1><ul><li>Python</li><li>Go</li></ul></body></html>"
    t = html_to_text(html)
    assert "Engineer" in t and "- Python" in t and "x{}" not in t


def test_mcp_server_lists_tools():
    from jobfit.mcp_server import server

    names = {t.name for t in asyncio.run(server.list_tools())}
    assert {"list_resumes", "read_resume", "get_profile", "check_eligibility", "log_application"} <= names


def test_silent_sponsorship_note(profile):
    from jobfit.pipeline import screen
    r = screen("Title: ML Engineer\nWe build ML systems with Python.", mode="offline", profile=profile, resumes=[])
    assert r.verdict == "APPLY" and any("does not say whether it sponsors" in n for n in r.notes)


def test_cad_pay_with_us_office_note(profile):
    from jobfit.pipeline import screen
    text = "Title: SWE\nLocation: New York\nSalary: CAD 70,000 - 90,000"
    r = screen(text, mode="offline", profile=profile, resumes=[])
    assert any("CAD" in n for n in r.notes)
