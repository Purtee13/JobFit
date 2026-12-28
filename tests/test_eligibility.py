"""Rule engine tests, including tricky real-world wording run through the offline extractor."""

import pytest

from jobfit.eligibility import check
from jobfit.heuristic import heuristic_extract
from jobfit.schemas import GradWindow, Requirements


def status_of(text, profile):
    req = heuristic_extract(text)
    return check(req, profile, text)


# ---------------------------------------------------------------- pure rules

def test_clean_requirements_are_eligible(profile):
    assert check(Requirements(), profile).status == "ELIGIBLE"


def test_us_person_blocks(profile):
    r = check(Requirements(citizenship="us_person", citizenship_quote="Must be a U.S. Person"), profile)
    assert r.status == "BLOCKED" and r.blocker_codes == ["us_person"]


@pytest.mark.parametrize("value", ["us_citizen", "citizen_or_green_card"])
def test_citizenship_variants_block(profile, value):
    assert check(Requirements(citizenship=value), profile).blocker_codes == ["us_person"]


def test_us_person_does_not_block_a_green_card_holder(profile):
    p = profile.model_copy(update={"us_person": True})
    assert check(Requirements(citizenship="us_person"), p).status == "ELIGIBLE"
    assert check(Requirements(citizenship="us_citizen"), p).status == "BLOCKED"


@pytest.mark.parametrize("value", ["required", "obtain"])
def test_clearance_blocks(profile, value):
    assert check(Requirements(clearance=value), profile).blocker_codes == ["clearance"]


def test_clearance_preferred_is_caveat(profile):
    assert check(Requirements(clearance="preferred"), profile).status == "CAVEAT"


def test_no_sponsorship_ever_blocks(profile):
    assert check(Requirements(sponsorship="never"), profile).blocker_codes == ["sponsorship"]


def test_no_sponsorship_ok_when_not_needed(profile):
    p = profile.model_copy(update={"needs_sponsorship_future": False})
    assert check(Requirements(sponsorship="never"), p).status == "ELIGIBLE"


@pytest.mark.parametrize("value", ["not_now", "ambiguous"])
def test_soft_sponsorship_is_caveat(profile, value):
    assert check(Requirements(sponsorship=value), profile).status == "CAVEAT"


def test_grad_window_outside_blocks(profile):
    r = check(Requirements(grad_window=GradWindow(start="2024-01", end="2025-12")), profile)
    assert r.blocker_codes == ["grad_window"]


def test_grad_window_inside_ok(profile):
    assert check(Requirements(grad_window=GradWindow(start="2026-12", end="2027-06")), profile).status == "ELIGIBLE"


def test_grad_window_open_ended(profile):
    assert GradWindow(start="2026-01").contains("2027-05")
    assert not GradWindow(end="2026-12").contains("2027-05")


def test_bs_only_is_caveat(profile):
    r = check(Requirements(degree_level="BS_only"), profile)
    assert r.status == "CAVEAT" and r.caveats[0].code == "bs_only"


def test_fully_onsite_is_caveat(profile):
    assert check(Requirements(onsite_days=5), profile).caveats[0].code == "onsite"
    assert check(Requirements(onsite_days=3), profile).status == "ELIGIBLE"


def test_blocker_beats_caveat(profile):
    r = check(Requirements(sponsorship="never", onsite_days=5), profile)
    assert r.status == "BLOCKED" and r.caveats


def test_quote_verification(profile):
    posting = "We cannot sponsor. Must be a U.S. Person."
    r = check(Requirements(citizenship="us_person", citizenship_quote="Must be a U.S.   person"), profile, posting)
    assert r.blockers[0].quote_verified
    r = check(Requirements(citizenship="us_person", citizenship_quote="Applicants must hold a green card"), profile, posting)
    assert not r.blockers[0].quote_verified


def test_safety_net_flags_missed_blocker(profile):
    posting = "Great role. Only U.S. persons will be considered due to ITAR."
    r = check(Requirements(), profile, posting)  # extractor "missed" it
    assert r.status == "CAVEAT" and r.caveats[0].code == "possible_us_person"


# ------------------------------------------------------- tricky wording

@pytest.mark.parametrize("text", [
    "Candidates must be authorized to work in the US without the need for current or future visa sponsorship.",
    "We will not sponsor visas now or in the future.",
    "Must be authorized to work without sponsorship.",
    "This position is not eligible for visa sponsorship.",
    "We sponsor visas for some roles, but this role does not offer sponsorship.",
    "Applicants requiring H-1B sponsorship will not be considered. OPT candidates are not eligible.",
    "Visa sponsorship: No",
])
def test_sponsorship_blockers(profile, text):
    assert status_of(text, profile).blocker_codes == ["sponsorship"], text


def test_sponsor_at_this_time_is_caveat(profile):
    r = status_of("We are unable to sponsor at this time.", profile)
    assert r.status == "CAVEAT" and r.caveats[0].code == "sponsorship_not_now"


@pytest.mark.parametrize("text", [
    "We sponsor visas.",
    "Visa sponsorship is available for this role.",
    "We welcome OPT and STEM OPT candidates and will sponsor H-1B.",
])
def test_sponsorship_available(profile, text):
    assert status_of(text, profile).status == "ELIGIBLE", text


def test_work_authorization_only_is_unclear(profile):
    r = status_of("Applicants must be legally authorized to work in the United States.", profile)
    assert r.caveats[0].code == "sponsorship_unclear"


@pytest.mark.parametrize("text", [
    "Applicants must be U.S. Persons as defined by ITAR.",
    "This role requires access to EAR-controlled technology; U.S. persons only.",
    "Must be a U.S. citizen.",
    "U.S. citizen or green card holder required.",
    "Must be a US citizen or lawful permanent resident.",
])
def test_citizenship_blockers(profile, text):
    assert "us_person" in status_of(text, profile).blocker_codes, text


@pytest.mark.parametrize("text", [
    "Active Top Secret clearance required.",
    "TS/SCI with polygraph.",
    "Candidates may be expected to obtain a security clearance.",
])
def test_clearance_blockers(profile, text):
    assert "clearance" in status_of(text, profile).blocker_codes, text


@pytest.mark.parametrize("text", [
    "U.S. citizenship is not required for this role.",
    "No security clearance is required.",
    "We consider all applicants without regard to race, religion, national origin or citizenship status.",
])
def test_negated_or_boilerplate_is_not_a_blocker(profile, text):
    assert status_of(text, profile).status == "ELIGIBLE", text


@pytest.mark.parametrize("text,expected", [
    ("Open to candidates graduating between December 2025 and August 2026.", ("2025-12", "2026-08")),
    ("Class of 2027.", ("2027-01", "2027-12")),
    ("Must graduate by June 2026.", (None, "2026-06")),
    ("For students graduating in Spring 2027.", ("2027-05", "2027-05")),
])
def test_grad_window_parsing(text, expected):
    w = heuristic_extract(text).grad_window
    assert (w.start, w.end) == expected


def test_grad_window_blocker_from_text(profile):
    r = status_of("This program is for candidates who graduated between January 2024 and December 2025.", profile)
    assert r.blocker_codes == ["grad_window"]


def test_bs_only_from_text(profile):
    r = status_of("Bachelor's candidates only; candidates pursuing advanced degrees will not be considered.", profile)
    assert r.caveats[0].code == "bs_only"


def test_bs_or_ms_is_not_bs_only():
    assert heuristic_extract("BS or MS in Computer Science.").degree_level == "BS"


def test_onsite_from_text(profile):
    assert status_of("This role is fully onsite, five days a week.", profile).caveats[0].code == "onsite"
    assert status_of("Hybrid, 3 days a week in office.", profile).status == "ELIGIBLE"


def test_canada_only_is_caveat(profile):
    assert status_of("Location: Toronto, ON, Canada", profile).caveats[0].code == "non_us_location"


def test_senior_title_is_caveat(profile):
    text = "Title: Senior Backend Engineer\nRequirements:\n- 5+ years of backend experience"
    assert status_of(text, profile).caveats[0].code == "senior"


def test_footer_blocker_wins_over_general_sponsorship(profile):
    text = ("We are proud to sponsor visas for many roles.\n\nBenefits: health, 401k.\n\n"
            "Note: this position involves EAR-controlled technology; only U.S. persons will be considered.")
    assert status_of(text, profile).blocker_codes == ["us_person"]


# ------------------------------------------- cases found in real postings

def test_nice_to_have_citizenship_is_not_a_blocker(profile):
    text = ("Must-Have Qualifications\n\nBS in Computer Science or a related field\n\n"
            "Nice-to-Have Qualifications\n\nStrong TypeScript proficiency\n\nUS citizen or permanent resident\n")
    r = status_of(text, profile)
    assert r.status == "CAVEAT" and [c.code for c in r.caveats] == ["citizenship_preferred"]


def test_inline_preferred_citizenship_is_caveat(profile):
    r = status_of("U.S. citizenship or permanent residency is a plus.", profile)
    assert r.blocker_codes == [] and r.caveats[0].code == "citizenship_preferred"


def test_required_citizenship_still_blocks_with_preferred_section_elsewhere(profile):
    text = "Requirements:\n- Must be a U.S. citizen.\nNice to have:\n- Green card holders welcome"
    assert status_of(text, profile).blocker_codes == ["us_person"]


def test_open_work_authorization_list_accepting_opt(profile):
    text = ("Eligible Work Authorization\n\n* F-1 OPT\n* F-1 STEM OPT\n* H-4 EAD\n* Green Card (GC)\n* U.S. Citizens\n")
    req = heuristic_extract(text)
    assert req.citizenship == "none" and req.sponsorship == "not_mentioned"
    assert check(req, profile, text).status == "ELIGIBLE"


def test_opt_not_accepted_still_blocks(profile):
    text = "OPT candidates are not eligible. Must be a U.S. citizen or green card holder."
    r = status_of(text, profile)
    assert "us_person" in r.blocker_codes and "sponsorship" in r.blocker_codes


def test_opt_out_is_not_opt(profile):
    text = "You may opt out of marketing emails. Must be a US citizen or lawful permanent resident."
    assert status_of(text, profile).blocker_codes == ["us_person"]


def test_coop_conversion_window_and_undergrad_enrollment(profile):
    text = ("This 16\u2011week Co\u2011Op is designed for actively enrolled undergraduate students.\n"
            "Eligible candidates should also be available to join in a full\u2011time role between December 2027 "
            "and August 2028 upon successful completion of their degree.\n"
            "Required technical and professional expertise\n"
            "Must be actively enrolled in a Bachelor's degree program at the time of application.\n"
            "Our hybrid cloud platform powers global commerce.")
    req = heuristic_extract(text)
    assert (req.grad_window.start, req.grad_window.end) == ("2027-12", "2028-08")
    assert req.degree_level == "BS_enrolled"
    assert req.work_mode != "hybrid"
    assert set(check(req, profile, text).blocker_codes) == {"grad_window", "undergrad_only"}


def test_undergrad_enrollment_ok_for_bachelor_student():
    from jobfit.schemas import Degree, Profile
    p = Profile(name="Undergrad", degrees=[Degree(level="BS", field="CS", grad="2099-05")])
    r = check(Requirements(degree_level="BS_enrolled"), p)
    assert "undergrad_only" not in r.blocker_codes


# ------------------------------- Public Trust, residency, onsite, header citizenship

def test_public_trust_is_caveat_not_blocker(profile):
    r = status_of("Candidates must be able to obtain and maintain a Public Trust clearance.", profile)
    assert r.blocker_codes == [] and [c.code for c in r.caveats] == ["public_trust"]


def test_public_trust_with_secret_still_blocks(profile):
    assert "clearance" in status_of("Must hold an active Secret clearance or Public Trust.", profile).blocker_codes


@pytest.mark.parametrize("text,years", [
    ("Candidates must have lived in the United States 3 out of the past 5 years.", 3),
    ("Applicants must have resided in the U.S. for at least three (3) of the last five (5) years.", 3),
    ("Requires 5 years of continuous US residency.", 5),
])
def test_residency_parsing(text, years):
    assert heuristic_extract(text).min_us_residency_years == years


def test_residency_blocks_recent_arrival(profile):
    p = profile.model_copy(update={"us_since": "2025-08"})
    text = "Candidates must have lived in the United States 3 out of the past 5 years."
    r = check(heuristic_extract(text), p, text)
    assert r.blocker_codes == ["residency"]


def test_residency_ok_for_long_resident(profile):
    p = profile.model_copy(update={"us_since": "2019-08"})
    text = "Candidates must have lived in the United States 3 out of the past 5 years."
    assert check(heuristic_extract(text), p, text).status == "ELIGIBLE"


def test_residency_unknown_arrival_is_caveat(profile):
    text = "Candidates must have lived in the United States 3 out of the past 5 years."
    r = status_of(text, profile)
    assert [c.code for c in r.caveats] == ["residency_check"]


def test_permanent_resident_is_not_residency_rule():
    assert heuristic_extract("US citizen or permanent resident with 3 years of US experience.").min_us_residency_years is None


def test_able_to_work_onsite_is_onsite(profile):
    text = "About You\n* Fluent in Python\n* Able to work onsite in Tucson, AZ"
    assert status_of(text, profile).caveats[0].code == "onsite"


def test_header_line_citizenship(profile):
    text = "Citizenship Requirement: Must be a U.S. Citizen\nClearance Requirement: TS/SCI clearance with polygraph"
    assert set(status_of(text, profile).blocker_codes) == {"us_person", "clearance"}


def test_sentence_split_keeps_us_abbreviation():
    from jobfit.heuristic import sentences
    assert sentences("Must be a U.S. Citizen. Next one.") == ["Must be a U.S. Citizen.", "Next one."]


def test_indianapolis_is_not_india(profile):
    assert status_of("Location: Indianapolis, IN\nWe sponsor visas.", profile).status == "ELIGIBLE"
