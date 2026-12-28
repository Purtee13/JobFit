"""Deterministic eligibility engine.

Claude reads the posting; this code decides. Every rule is a few lines of
plain Python with its own unit tests, so a verdict can be explained and can
never be "talked out of" a blocker.
"""

from __future__ import annotations

import re

from .heuristic import scan_blocker_phrases
from .schemas import EligibilityResult, Finding, Profile, Requirements


def _verified(quote: str | None, posting: str | None) -> bool:
    """True when the quote really appears in the posting (whitespace/case-insensitive)."""
    if quote is None or posting is None:
        return True
    norm = lambda s: re.sub(r"[\W_]+", " ", s.lower()).strip()
    q = norm(quote.rstrip("…"))
    return bool(q) and q in norm(posting)


def check(req: Requirements, p: Profile, posting: str | None = None) -> EligibilityResult:
    """Apply the hard rules for this candidate to the extracted requirements.

    `posting` is optional. When given, quotes are verified against it and a
    keyword safety net adds a CAVEAT for blocker wording the extractor did not
    explain.
    """
    blockers: list[Finding] = []
    caveats: list[Finding] = []

    def block(code: str, reason: str, quote: str | None) -> None:
        blockers.append(Finding(code=code, reason=reason, quote=quote, quote_verified=_verified(quote, posting)))

    def caveat(code: str, reason: str, quote: str | None) -> None:
        caveats.append(Finding(code=code, reason=reason, quote=quote, quote_verified=_verified(quote, posting)))

    # --- Citizenship / export control -------------------------------------
    if req.citizenship == "us_person" and not p.us_person:
        block("us_person", "U.S. Person required (export control: ITAR/EAR)", req.citizenship_quote)
    elif req.citizenship == "us_citizen" and not p.us_citizen:
        block("us_person", "U.S. citizenship required", req.citizenship_quote)
    elif req.citizenship == "citizen_or_green_card" and not (p.us_citizen or p.us_person):
        block("us_person", "U.S. citizen or permanent resident required", req.citizenship_quote)
    elif req.citizenship == "preferred" and not (p.us_citizen or p.us_person):
        caveat("citizenship_preferred", "U.S. citizen or permanent resident listed as a plus, not a requirement",
               req.citizenship_quote)

    # --- Security clearance -----------------------------------------------
    if req.clearance in ("required", "obtain") and not p.clearance_eligible:
        reason = (
            "Security clearance required" if req.clearance == "required"
            else "Must be able to obtain a security clearance (requires U.S. citizenship)"
        )
        block("clearance", reason, req.clearance_quote)
    elif req.clearance == "preferred" and not p.clearance_eligible:
        caveat("clearance_preferred", "Clearance preferred (you cannot obtain one)", req.clearance_quote)
    elif req.clearance == "public_trust" and not p.us_citizen:
        caveat("public_trust", "Public Trust is a background/suitability check, not a security clearance; "
               "non-citizens can often get one, but some agencies limit it. Ask the recruiter", req.clearance_quote)

    # --- U.S. residency ("lived in the US 3 of the past 5 years") ----------
    if req.min_us_residency_years and not (p.us_citizen or p.us_person):
        years = p.us_years_by(p.grad_date)
        need = req.min_us_residency_years
        if years is None:
            caveat("residency_check", f"Requires {need}+ years living in the US; add us_since to your profile",
                   req.residency_quote)
        elif years < need:
            block("residency", f"Requires {need} years of US residency; you will have about {years:.1f} by {p.grad_date}",
                  req.residency_quote)

    # --- Sponsorship --------------------------------------------------------
    if req.sponsorship == "never" and p.needs_sponsorship_future:
        block("sponsorship", "No visa sponsorship now or in the future", req.sponsorship_quote)
    elif req.sponsorship == "not_now" and p.needs_sponsorship_future:
        caveat("sponsorship_not_now", "No sponsorship at this time; OPT covers the start, future H-1B unclear",
               req.sponsorship_quote)
    elif req.sponsorship == "ambiguous" and p.needs_sponsorship_future:
        caveat("sponsorship_unclear", "Work authorization wording is unclear about future sponsorship; ask the recruiter",
               req.sponsorship_quote)

    # --- Graduation window --------------------------------------------------
    if req.grad_window and (req.grad_window.start or req.grad_window.end):
        try:
            inside = req.grad_window.contains(p.grad_date)
        except (ValueError, IndexError):
            inside = True
            caveat("grad_window_unparsed", "Could not read the graduation window; check it by hand", req.grad_window_quote)
        if not inside:
            window = f"{req.grad_window.start or '…'} to {req.grad_window.end or '…'}"
            block("grad_window", f"Graduation date {p.grad_date} outside window {window}", req.grad_window_quote)

    # --- Degree -------------------------------------------------------------
    if req.degree_level == "BS_enrolled" and p.enrolled_in not in (None, "BS"):
        block("undergrad_only", f"Must be enrolled in a Bachelor's program; you are completing an {p.enrolled_in}",
              req.degree_quote)
    elif req.degree_level == "BS_enrolled" and p.enrolled_in is None:
        block("undergrad_only", "Must be a currently enrolled Bachelor's student", req.degree_quote)
    elif req.degree_level == "BS_only" and p.highest in ("MS", "PhD"):
        caveat("bs_only", "Bachelor's-only role; you hold or are completing an MS", req.degree_quote)
    elif req.degree_level == "PhD" and p.highest != "PhD":
        caveat("phd_required", "PhD asked for; you are completing an MS", req.degree_quote)

    # --- Onsite / location -------------------------------------------------
    if (req.onsite_days is not None and req.onsite_days >= 5) or req.work_mode == "onsite":
        caveat("onsite", "Fully onsite (5 days a week)", req.onsite_quote)
    if req.non_us_only:
        caveat("non_us_location", "Location is outside the U.S.; OPT covers U.S. employment only", req.location_quote)

    # --- Seniority ----------------------------------------------------------
    if req.seniority in ("senior", "staff_plus"):
        caveat("senior", f"Role is {req.seniority.replace('_', '+')} level", req.experience_quote)
    elif req.min_years_experience is not None and req.min_years_experience > p.max_years_experience:
        caveat("experience", f"Asks for {req.min_years_experience}+ years of experience", req.experience_quote)

    # --- Safety net ---------------------------------------------------------
    if posting:
        covered = {f.code for f in blockers}
        if req.citizenship != "not_mentioned":
            covered.add("us_person")
        if req.clearance != "not_mentioned":
            covered.add("clearance")
        if req.sponsorship in ("never", "not_now"):
            covered.add("sponsorship")
        if req.min_us_residency_years:
            covered.add("residency")
        seen: set[str] = set()
        for fam, sentence in scan_blocker_phrases(posting):
            if fam in covered or fam in seen:
                continue
            seen.add(fam)
            caveat(f"possible_{fam}", f"Possible {fam.replace('_', ' ')} blocker wording the extractor did not flag; verify",
                   sentence)

    status = "BLOCKED" if blockers else ("CAVEAT" if caveats else "ELIGIBLE")
    return EligibilityResult(status=status, blockers=blockers, caveats=caveats)
