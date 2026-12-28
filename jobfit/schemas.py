"""Pydantic models shared by every part of JobFit.

The extractor fills `Requirements`; the rule engine turns it into an
`EligibilityResult`; the matcher produces `ResumeMatch` objects; everything
ends up in a `Report`.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

# --------------------------------------------------------------------------
# Requirements (what the posting asks for). Every field has a `*_quote`
# holding the exact sentence from the posting that supports it.
# --------------------------------------------------------------------------

Sponsorship = Literal[
    "available",      # "we sponsor visas", "H-1B sponsorship available"
    "never",          # "no sponsorship now or in the future", "must not require sponsorship"
    "not_now",        # "cannot sponsor at this time" (future left open)
    "ambiguous",      # "must be authorized to work in the US" with nothing else
    "not_mentioned",
]
Citizenship = Literal[
    "us_citizen",          # citizens only
    "us_person",           # U.S. Person / ITAR / EAR (citizen, green card, refugee, asylee)
    "citizen_or_green_card",
    "preferred",           # citizen / permanent resident only listed as a plus
    "none",                # explicitly open to everyone, or lists F-1 / OPT as accepted
    "not_mentioned",
]
Clearance = Literal[
    "required",       # active clearance required
    "obtain",         # must be able to obtain / will be expected to obtain
    "preferred",      # nice to have
    "public_trust",   # Public Trust suitability check only (not a security clearance)
    "not_mentioned",
]
DegreeLevel = Literal[
    "BS_enrolled",    # must be currently enrolled in a Bachelor's program (undergrad co-ops, internships)
    "BS_only",        # excludes candidates with graduate degrees
    "BS", "MS", "PhD", "not_mentioned",
]
Seniority = Literal["intern", "new_grad", "junior", "mid", "senior", "staff_plus", "not_mentioned"]
WorkMode = Literal["onsite", "hybrid", "remote", "not_mentioned"]


class GradWindow(BaseModel):
    """Inclusive graduation window, months as YYYY-MM. Either end may be open."""

    start: str | None = Field(default=None, description="Earliest allowed graduation month, YYYY-MM")
    end: str | None = Field(default=None, description="Latest allowed graduation month, YYYY-MM")

    def contains(self, grad: str) -> bool:
        g = _month(grad)
        if self.start and g < _month(self.start):
            return False
        return not (self.end and g > _month(self.end))


def _month(s: str) -> tuple[int, int]:
    parts = s.strip().split("-")
    return int(parts[0]), int(parts[1]) if len(parts) > 1 else 1


class Requirements(BaseModel):
    """Structured requirements extracted from one posting."""

    company: str | None = None
    title: str | None = None

    sponsorship: Sponsorship = "not_mentioned"
    sponsorship_quote: str | None = None

    citizenship: Citizenship = "not_mentioned"
    citizenship_quote: str | None = None

    clearance: Clearance = "not_mentioned"
    clearance_quote: str | None = None

    min_us_residency_years: int | None = Field(
        default=None, description="Years the candidate must have lived in the US, e.g. 3 for '3 of the past 5 years'")
    residency_quote: str | None = None

    degree_level: DegreeLevel = "not_mentioned"
    degree_quote: str | None = None

    grad_window: GradWindow | None = None
    grad_window_quote: str | None = None

    seniority: Seniority = "not_mentioned"
    min_years_experience: int | None = None
    experience_quote: str | None = None

    locations: list[str] = Field(default_factory=list)
    non_us_only: bool = Field(default=False, description="True when every listed location is outside the US")
    location_quote: str | None = None

    work_mode: WorkMode = "not_mentioned"
    onsite_days: int | None = Field(default=None, description="Days per week in office; 5 for fully onsite")
    onsite_quote: str | None = None

    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str | None = None
    salary_quote: str | None = None

    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Candidate profile
# --------------------------------------------------------------------------


class Degree(BaseModel):
    level: Literal["BS", "BE", "MS", "PhD"]
    field: str
    grad: str  # YYYY-MM


class ResumePolicy(BaseModel):
    """Which resume files are current. Outdated ones are skipped by the matcher."""

    outdated_files: list[str] = Field(default_factory=list)
    outdated_markers: list[str] = Field(
        default_factory=list,
        description="Text that marks a resume as outdated, e.g. an old GPA or old project wording",
    )


class Profile(BaseModel):
    name: str
    work_authorization: str = "F-1"
    needs_sponsorship_future: bool = True
    us_person: bool = False
    us_citizen: bool = False
    clearance_eligible: bool = False
    us_since: str | None = Field(default=None, description="Month you started living in the US, YYYY-MM")
    degrees: list[Degree]
    gpa: dict[str, float] = Field(default_factory=dict)
    locations_ok: list[str] = Field(default_factory=lambda: ["any US"])
    max_years_experience: int = 2
    honesty_rules: list[str] = Field(default_factory=list)
    resumes: ResumePolicy = Field(default_factory=ResumePolicy)

    @property
    def grad_date(self) -> str:
        """Graduation month of the most recent degree."""
        return max(self.degrees, key=lambda d: _month(d.grad)).grad

    def us_years_by(self, month: str) -> float | None:
        """Years lived in the US by the given month (YYYY-MM), if us_since is known."""
        if not self.us_since:
            return None
        (y0, m0), (y1, m1) = _month(self.us_since), _month(month)
        return ((y1 - y0) * 12 + (m1 - m0)) / 12

    @property
    def enrolled_in(self) -> str | None:
        """Level of the degree still in progress (graduation after today), if any."""
        today = date.today()
        now = (today.year, today.month)
        current = [d for d in self.degrees if _month(d.grad) >= now]
        if not current:
            return None
        lvl = max(current, key=lambda d: _month(d.grad)).level
        return "BS" if lvl == "BE" else lvl

    @property
    def highest(self) -> str:
        order = {"BS": 1, "BE": 1, "MS": 2, "PhD": 3}
        top = max(self.degrees, key=lambda d: order[d.level]).level
        return "BS" if top == "BE" else top


# --------------------------------------------------------------------------
# Eligibility
# --------------------------------------------------------------------------

Status = Literal["ELIGIBLE", "CAVEAT", "BLOCKED"]
BlockerType = Literal["us_person", "citizenship", "clearance", "sponsorship", "grad_window", "undergrad_only", "residency"]


class Finding(BaseModel):
    code: str = Field(description="Stable machine id, e.g. 'us_person' or 'onsite'")
    reason: str
    quote: str | None = None
    quote_verified: bool = True


class EligibilityResult(BaseModel):
    status: Status
    blockers: list[Finding] = Field(default_factory=list)
    caveats: list[Finding] = Field(default_factory=list)

    @property
    def blocker_codes(self) -> list[str]:
        return [b.code for b in self.blockers]


# --------------------------------------------------------------------------
# Resume library and matching
# --------------------------------------------------------------------------


class ResumeLine(BaseModel):
    id: str  # "L12"
    text: str


class ResumeDoc(BaseModel):
    name: str
    size: int
    modified: date
    lines: list[ResumeLine]
    outdated: bool = False
    outdated_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list, description="Problems to fix before sending, e.g. an old GPA")
    summary: str = ""

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)

    def line(self, line_id: str) -> ResumeLine | None:
        for ln in self.lines:
            if ln.id == line_id:
                return ln
        return None


class Evidence(BaseModel):
    requirement: str = Field(description="The skill or requirement this line supports")
    resume: str = Field(description="Resume file name")
    line_id: str = Field(description="Line id such as L12")
    quote: str = Field(description="Exact text copied from that resume line")


class ResumeMatch(BaseModel):
    resume: str
    score: int = Field(ge=0, le=100)
    required_covered: list[str] = Field(default_factory=list)
    preferred_covered: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    rationale: str = ""
    warnings: list[str] = Field(default_factory=list)


class MatchResult(BaseModel):
    ranked: list[ResumeMatch]
    gaps: list[str] = Field(default_factory=list, description="Required skills with no evidence in any resume")
    skipped_outdated: list[str] = Field(default_factory=list)
    dropped_claims: list[str] = Field(default_factory=list, description="Claims removed by the grounding check")

    @property
    def best(self) -> ResumeMatch | None:
        return self.ranked[0] if self.ranked else None


# --------------------------------------------------------------------------
# Final report
# --------------------------------------------------------------------------

Verdict = Literal["APPLY", "APPLY_WITH_CAVEAT", "SKIP"]


class RunStats(BaseModel):
    latency_s: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0


class Report(BaseModel):
    posting_id: str | None = None
    company: str | None = None
    title: str | None = None
    verdict: Verdict
    eligibility: EligibilityResult
    requirements: Requirements
    match: MatchResult | None = None
    salary_note: str | None = None
    notes: list[str] = Field(default_factory=list)
    stats: RunStats = Field(default_factory=RunStats)
    mode: str = "offline"
