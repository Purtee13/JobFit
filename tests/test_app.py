"""UI tests: the Streamlit app runs end to end offline, and pasted text cannot inject HTML."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

pytest.importorskip("streamlit")
import ui  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

from jobfit.pipeline import screen  # noqa: E402


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("JOBFIT_TRACKER", str(tmp_path / "apps.csv"))
    monkeypatch.setattr("jobfit.llm.has_credentials", lambda: False)
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30)
    at.run()
    assert not at.exception
    return at


def _html(at) -> str:
    return "\n".join(m.value for m in at.markdown)


@pytest.mark.parametrize("button,expected", [
    ("ex-blocked-us-person-clearance", "Skip"),
    ("ex-caveat-onsite-5-days", "Apply with caution"),
    ("ex-eligible-backend", "Apply"),
])
def test_examples_screen_offline(app, button, expected):
    app.button(key=button).click().run()
    app.button[[b.label for b in app.button].index("Screen this job")].click().run()
    assert not app.exception
    assert 'class="label" style="color:' in _html(app) and f">{expected}</div>" in _html(app)


def test_save_to_tracker(app, tmp_path):
    app.button(key="ex-eligible-backend").click().run()
    app.button[[b.label for b in app.button].index("Screen this job")].click().run()
    app.button[[b.label for b in app.button].index("Save to my applications")].click().run()
    assert not app.exception
    assert (tmp_path / "apps.csv").read_text().count("Cobalt Cloud") == 1


def test_pasted_html_is_escaped(profile):
    evil = ("Company: <script>alert(1)</script>\nTitle: <img src=x onerror=alert(2)>\n"
            "Applicants must be U.S. citizens <b>only</b>.")
    r = screen(evil, mode="offline", profile=profile, resumes=[])
    out = ui.verdict_card(r) + "".join(ui.finding(b, "block") for b in r.eligibility.blockers)
    assert "<script>" not in out and "<img" not in out and "<b>only" not in out
    assert "&lt;script&gt;" in out
