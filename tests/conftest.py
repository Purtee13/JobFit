import pytest

from jobfit.schemas import Degree, Profile


@pytest.fixture
def profile() -> Profile:
    return Profile(
        name="Test Candidate",
        needs_sponsorship_future=True,
        us_person=False,
        clearance_eligible=False,
        degrees=[Degree(level="MS", field="CS", grad="2027-05"), Degree(level="BE", field="CompE", grad="2025-05")],
        max_years_experience=2,
    )


@pytest.fixture(autouse=True)
def isolated_ledger(tmp_path, monkeypatch):
    """Never touch the real spend ledger from tests."""
    monkeypatch.setenv("JOBFIT_SPEND_LEDGER", str(tmp_path / "spend.json"))
    monkeypatch.setenv("JOBFIT_TRACE_DIR", str(tmp_path / "traces"))
