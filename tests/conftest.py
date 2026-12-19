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
