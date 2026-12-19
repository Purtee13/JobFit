"""Resume matcher: rank resumes for a posting with evidence lines.

Two stages:
1. Deterministic scoring over every current resume (skill coverage, overlap
   with the posting, recency). Free, fast and the offline default.
2. Optional Claude pass (Sonnet) that re-scores the top candidates and writes
   a rationale. Its evidence must cite real resume lines; the grounding check
   drops any claim whose quote is not on the cited line.
"""

from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel, Field

from . import budget
from .config import MATCHER_MODEL
from .llm import add_usage, check_stop, client
from .resumes import render_numbered
from .schemas import Evidence, MatchResult, Requirements, ResumeDoc, ResumeMatch, RunStats
from .skills import find_skills, mentions

# "Skills: a, b, c" / "ML: PyTorch, TensorFlow, ..." lines: weaker evidence than an experience bullet.
_SKILL_SECTION = re.compile(r"^(?:technical )?skills?\s*[:|]|^[\w /&+.-]{1,25}:\s*[^,]+(?:,[^,]+){2,}$", re.IGNORECASE)


def _evidence_for(skill: str, doc: ResumeDoc) -> Evidence | None:
    """Best line in `doc` supporting `skill`: prefer experience/project bullets over the skills list."""
    hits = [ln for ln in doc.lines if mentions(skill, ln.text)]
    if not hits:
        return None
    hits.sort(key=lambda ln: (bool(_SKILL_SECTION.search(ln.text)), -len(ln.text)))
    ln = hits[0]
    return Evidence(requirement=skill, resume=doc.name, line_id=ln.id, quote=ln.text)


def score_resume(req: Requirements, doc: ResumeDoc, posting: str | None = None, today: date | None = None) -> ResumeMatch:
    today = today or date.today()
    ev: list[Evidence] = []
    req_cov, pref_cov = [], []
    for s in req.required_skills:
        e = _evidence_for(s, doc)
        if e:
            ev.append(e)
            req_cov.append(s)
    for s in req.preferred_skills:
        e = _evidence_for(s, doc)
        if e:
            ev.append(e)
            pref_cov.append(s)
    r = len(req_cov) / len(req.required_skills) if req.required_skills else 1.0
    p = len(pref_cov) / len(req.preferred_skills) if req.preferred_skills else 1.0
    if posting:
        want = set(find_skills(posting))
        have = set(find_skills(doc.text))
        rel = len(want & have) / len(want) if want else 0.5
    else:
        rel = 0.5
    age_days = max((today - doc.modified).days, 0)
    recency = max(0.0, 1.0 - age_days / 365)
    # Depth: how many distinct lines back the required skills (projects + experience, not just the skills list).
    support = sum(1 for s in req_cov for ln in doc.lines if mentions(s, ln.text))
    depth = min(1.0, support / (2 * len(req.required_skills))) if req.required_skills else 0.5
    score = round(55 * r + 20 * p + 12 * rel + 8 * depth + 5 * recency)
    rationale = f"Covers {len(req_cov)}/{len(req.required_skills)} required and {len(pref_cov)}/{len(req.preferred_skills)} preferred skills."
    return ResumeMatch(resume=doc.name, score=min(score, 100), required_covered=req_cov, preferred_covered=pref_cov,
                       evidence=ev, rationale=rationale, warnings=doc.warnings)


def _gaps(req: Requirements, docs: list[ResumeDoc]) -> list[str]:
    return [s for s in req.required_skills if not any(mentions(s, d.text) for d in docs)]


def match_offline(req: Requirements, docs: list[ResumeDoc], posting: str | None = None) -> MatchResult:
    current = [d for d in docs if not d.outdated]
    skipped = [d.name for d in docs if d.outdated]
    pool = current or docs  # if everything is flagged, still rank, but the report says so
    ranked = sorted((score_resume(req, d, posting) for d in pool), key=lambda m: (-m.score, m.resume))
    return MatchResult(ranked=ranked, gaps=_gaps(req, pool), skipped_outdated=skipped)


# --------------------------------------------------------------------------
# Grounding
# --------------------------------------------------------------------------


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", " ", s.lower()).strip()


def ground(evidence: list[Evidence], docs: list[ResumeDoc]) -> tuple[list[Evidence], list[str]]:
    """Keep only evidence whose quote really is on the cited resume line."""
    by_name = {d.name: d for d in docs}
    kept, dropped = [], []
    for e in evidence:
        doc = by_name.get(e.resume)
        line = doc.line(e.line_id) if doc else None
        if line and _norm(e.quote) and _norm(e.quote) in _norm(line.text):
            kept.append(e)
        else:
            dropped.append(f"{e.resume}:{e.line_id} '{e.quote[:80]}' for {e.requirement}")
    return kept, dropped


# --------------------------------------------------------------------------
# Claude pass
# --------------------------------------------------------------------------

MATCHER_PROMPT = """You pick the best resume for a job posting from the candidate's resume library.
Each resume line is prefixed with an id like [L12].

Rules:
- Only claim the candidate has a skill when a resume line shows it. For every claim, add an evidence item with the resume file name, the line id and the exact text copied from that line.
- Never invent experience, numbers or skills. If a requirement has no supporting line, leave it out of evidence.
- Score 0-100: required skills covered matter most, then preferred skills, then how relevant the projects are to this role.
- Keep the rationale to two sentences."""


class _LLMRanked(BaseModel):
    resume: str
    score: int = Field(ge=0, le=100)
    rationale: str
    evidence: list[Evidence]


class _LLMMatch(BaseModel):
    ranked: list[_LLMRanked]


def _library_block(docs: list[ResumeDoc]) -> str:
    return "\n\n".join(f'<resume name="{d.name}">\n{render_numbered(d)}\n</resume>' for d in docs)


def match_llm(req: Requirements, docs: list[ResumeDoc], posting: str | None = None, stats: RunStats | None = None,
              top_k: int = 3, model: str | None = None) -> MatchResult:
    base = match_offline(req, docs, posting)
    pool = [d for d in docs if not d.outdated] or docs
    if not pool:
        return base
    model = model or MATCHER_MODEL
    shortlist = [m.resume for m in base.ranked[:top_k]]
    # The full library goes in the cached system prefix: it is identical for every posting.
    system = [
        {"type": "text", "text": MATCHER_PROMPT},
        {"type": "text", "text": _library_block(pool), "cache_control": {"type": "ephemeral"}},
    ]
    user = (
        "<requirements>\n" + req.model_dump_json(include={"title", "company", "required_skills", "preferred_skills",
                                                        "seniority", "degree_level"}) + "\n</requirements>\n"
        f"Rank these resumes, best first: {', '.join(shortlist)}"
    )
    budget.guard(budget.EST_MATCH, "resume matching")
    resp = client().messages.parse(
        model=model, max_tokens=8000, system=system, messages=[{"role": "user", "content": user}],
        output_config={"effort": "medium"}, output_format=_LLMMatch,
    )
    add_usage(stats, model, resp.usage, "match")
    check_stop(resp)
    parsed = resp.parsed_output
    if parsed is None:
        return base

    names = {d.name for d in pool}
    dropped: list[str] = []
    ranked: list[ResumeMatch] = []
    for item in parsed.ranked:
        if item.resume not in names:
            dropped.append(f"unknown resume {item.resume!r}")
            continue
        kept, bad = ground(item.evidence, pool)
        dropped.extend(bad)
        req_cov = [s for s in req.required_skills if any(e.requirement.lower() == s.lower() or mentions(s, e.quote) for e in kept)]
        pref_cov = [s for s in req.preferred_skills if any(e.requirement.lower() == s.lower() or mentions(s, e.quote) for e in kept)]
        doc = next(d for d in pool if d.name == item.resume)
        ranked.append(ResumeMatch(resume=item.resume, score=item.score, required_covered=req_cov,
                                  preferred_covered=pref_cov, evidence=kept, rationale=item.rationale,
                                  warnings=doc.warnings))
    ranked.sort(key=lambda m: -m.score)
    seen = {m.resume for m in ranked}
    ranked += [m for m in base.ranked if m.resume not in seen]
    return MatchResult(ranked=ranked, gaps=base.gaps, skipped_outdated=base.skipped_outdated, dropped_claims=dropped)
