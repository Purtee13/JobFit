"""Requirement extraction with Claude structured outputs.

The model fills a strict `Requirements` schema and must copy the exact
sentence from the posting into every `*_quote` field. The rule engine,
not the model, makes the eligibility call.
"""

from __future__ import annotations

from . import budget
from .config import EXTRACTOR_MODEL
from .heuristic import heuristic_extract
from .llm import add_usage, check_stop, client
from .schemas import Requirements, RunStats
from .skills import canonical

SYSTEM_PROMPT = """You extract hiring requirements from a job posting into a fixed schema.
The candidate is an international student on F-1 / STEM OPT who will need H-1B sponsorship later.
Your output feeds a rule engine that decides eligibility, so accuracy on legal blockers matters most.

Rules:
- Only report what the posting says. Use "not_mentioned" when the posting is silent.
- For every field you set, copy the exact supporting sentence from the posting into its *_quote field. Never paraphrase a quote.
- Read the whole posting, including footers, EEO text and benefits sections: blockers are often hidden there.
- When the posting contradicts itself (e.g. "we sponsor visas" in the footer but "no sponsorship for this role" in the body), pick the reading that is specific to this role, and if still unclear pick the more restrictive one.

Field guide:
- sponsorship: "never" for "no sponsorship now or in the future", "must be authorized to work without sponsorship", "will not sponsor", "this role is not eligible for sponsorship", or "OPT/CPT not accepted". "not_now" only when the posting limits it to the present ("cannot sponsor at this time"). "available" when the posting says it sponsors for this role. "ambiguous" when it only asks for work authorization without saying anything about sponsorship.
- citizenship: "us_person" for U.S. Person, ITAR, EAR or export-control language. "us_citizen" when only citizens qualify. "citizen_or_green_card" for citizen or permanent resident. Ignore EEO boilerplate such as "without regard to citizenship status". If a sentence says such status is NOT required, do not set it.
- clearance: "required" for an active clearance; "obtain" when the candidate must be able or eligible to obtain one (including Public Trust); "preferred" when it is only a plus.
- degree_level: "BS_only" only when the role excludes candidates with graduate degrees. Otherwise the minimum degree required.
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
    resp = client().messages.parse(output_format=Requirements, **kwargs)
    add_usage(stats, kwargs["model"], resp.usage, "extract")
    check_stop(resp)
    req = resp.parsed_output
    if req is None:
        raise RuntimeError("Extractor returned no parsed output")
    return normalize(req)


def extract_offline(posting: str) -> Requirements:
    """Rule-based extraction, no API call."""
    return normalize(heuristic_extract(posting))
