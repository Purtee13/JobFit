"""Requirement extraction with Claude structured outputs.

The model fills a strict `Requirements` schema and must copy the exact
sentence from the posting into every `*_quote` field. The rule engine,
not the model, makes the eligibility call.
"""

from __future__ import annotations

from pydantic import ConfigDict, model_validator

from . import budget
from .config import EXTRACTOR_MODEL
from .heuristic import heuristic_extract
from .llm import add_usage, check_stop, client
from .schemas import GradWindow, Requirements, RunStats
from .skills import canonical

# --------------------------------------------------------------------------
# Schema sent to the API. Structured outputs allow at most 24 optional and
# 16 nullable fields per request, and `Requirements` has more of both. So every
# field is required here, and text the posting does not give comes back as "".
# --------------------------------------------------------------------------


def _strict_schema(schema: dict) -> None:
    for prop in schema["properties"].values():
        prop.pop("default", None)
        if prop.get("anyOf") == [{"type": "string"}, {"type": "null"}]:
            del prop["anyOf"]
            prop["type"] = "string"
    schema["required"] = list(schema["properties"])


def _blank_to_none(data):
    if isinstance(data, dict):
        return {k: None if isinstance(v, str) and not v.strip() else v for k, v in data.items()}
    return data


class ExtractedGradWindow(GradWindow):
    model_config = ConfigDict(json_schema_extra=_strict_schema)
    _blanks = model_validator(mode="before")(_blank_to_none)


class ExtractedRequirements(Requirements):
    model_config = ConfigDict(json_schema_extra=_strict_schema)
    _blanks = model_validator(mode="before")(_blank_to_none)

    grad_window: ExtractedGradWindow | None = None

    def to_requirements(self) -> Requirements:
        return Requirements.model_validate(self.model_dump())


SYSTEM_PROMPT = """You extract hiring requirements from a job posting into a fixed schema.
The candidate is an international student on F-1 / STEM OPT who will need H-1B sponsorship later.
Your output feeds a rule engine that decides eligibility, so accuracy on legal blockers matters most.

Rules:
- Only report what the posting says. Use "not_mentioned" when the posting is silent.
- For every field you set, copy the exact supporting sentence from the posting into its *_quote field. Never paraphrase a quote.
- Fill every field. Use "" for text the posting does not give and null for numbers or a graduation window it does not give.
- Items under a "nice to have", "preferred" or "bonus" heading are not requirements: never report them as a blocker value.
- A list of accepted work authorizations that includes F-1, OPT or STEM OPT is not a sponsorship statement: leave sponsorship "not_mentioned" unless the posting also talks about sponsorship or H-1B.
- Read the whole posting, including footers, EEO text and benefits sections: blockers are often hidden there.
- When the posting contradicts itself (e.g. "we sponsor visas" in the footer but "no sponsorship for this role" in the body), pick the reading that is specific to this role, and if still unclear pick the more restrictive one.

Field guide:
- sponsorship: "never" for "no sponsorship now or in the future", "must be authorized to work without sponsorship", "will not sponsor", "this role is not eligible for sponsorship", or "OPT/CPT not accepted". "not_now" only when the posting limits it to the present ("cannot sponsor at this time"). "available" when the posting says it sponsors for this role. "ambiguous" when it only asks for work authorization without saying anything about sponsorship.
- citizenship: "us_person" for U.S. Person, ITAR, EAR or export-control language. "us_citizen" when only citizens qualify. "citizen_or_green_card" for citizen or permanent resident. "preferred" when citizenship or permanent residency is only listed as a plus or under a nice-to-have / preferred heading. "none" when the posting says it is open regardless of status, or lists F-1, OPT or STEM OPT among accepted work authorizations (even if the same list also names green card holders or citizens). Ignore EEO boilerplate such as "without regard to citizenship status". If a sentence says such status is NOT required, do not set it.
- clearance: "required" for an active security clearance (Secret, Top Secret, TS/SCI, DoD clearance); "obtain" when the candidate must be able or eligible to obtain a security clearance; "public_trust" when the only check is a Public Trust (a suitability check, not a security clearance); "preferred" when it is only a plus.
- min_us_residency_years: for "must have lived in the US 3 of the past 5 years" style rules, the required number of years (3); null otherwise. Quote it in residency_quote.
- degree_level: "BS_enrolled" when the candidate must currently be enrolled in a Bachelor's / undergraduate program (typical of undergrad co-ops and internships). "BS_only" when the role excludes candidates with graduate degrees. Otherwise the minimum degree required.
- grad_window: graduation months as YYYY-MM. Seasons: spring=05, summer=08, fall/winter=12. "Class of 2026" means 2026-01 to 2026-12.
- onsite_days: days per week in office. Fully onsite means 5.
- non_us_only: true only when every listed location is outside the United States.
- required_skills / preferred_skills: short canonical names (e.g. "Python", "PyTorch", "Kubernetes"), at most 15 each.
"""


def build_request(posting: str, model: str | None = None) -> dict:
    """Request kwargs for messages.parse. Shared with the Batches API path in the evals."""
    return {
        "model": model or EXTRACTOR_MODEL,
        "max_tokens": 4000,
        "system": [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": f"<posting>\n{posting}\n</posting>"}],
        "output_config": {"effort": "low"},
    }


def normalize(req: Requirements) -> Requirements:
    """Map skills to canonical names and drop duplicates."""
    def canon_list(xs: list[str]) -> list[str]:
        out: list[str] = []
        for x in xs:
            c = canonical(x)
            if c not in out:
                out.append(c)
        return out

    req.required_skills = canon_list(req.required_skills)
    req.preferred_skills = [s for s in canon_list(req.preferred_skills) if s not in req.required_skills]
    if req.work_mode == "onsite" and req.onsite_days is None:
        req.onsite_days = 5
    return req


def extract(posting: str, stats: RunStats | None = None, model: str | None = None) -> Requirements:
    """Extract requirements with Claude (structured output)."""
    kwargs = build_request(posting, model)
    budget.guard(budget.EST_EXTRACT, "extraction")
    resp = client().messages.parse(output_format=ExtractedRequirements, **kwargs)
    add_usage(stats, kwargs["model"], resp.usage, "extract")
    check_stop(resp)
    req = resp.parsed_output
    if req is None:
        raise RuntimeError("Extractor returned no parsed output")
    return normalize(req.to_requirements())


def extract_offline(posting: str) -> Requirements:
    """Rule-based extraction, no API call."""
    return normalize(heuristic_extract(posting))
