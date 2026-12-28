"""Turn eligibility + match into a verdict and a short Markdown report."""

from __future__ import annotations

from .schemas import EligibilityResult, Profile, Report, Requirements, Verdict


def verdict_for(elig: EligibilityResult) -> Verdict:
    return {"BLOCKED": "SKIP", "CAVEAT": "APPLY_WITH_CAVEAT", "ELIGIBLE": "APPLY"}[elig.status]  # type: ignore[return-value]


def salary_note(req: Requirements) -> str | None:
    if req.salary_min and req.salary_max:
        cur = req.salary_currency or "USD"
        mid = (req.salary_min + req.salary_max) // 2
        # For a new grad, asking around the midpoint of the posted band is a defensible default.
        return (f"Posted range {cur} {req.salary_min:,}–{req.salary_max:,}. "
                f"A reasonable ask is about {cur} {mid:,} (the midpoint), higher if you match most preferred skills.")
    return None


def info_notes(req: Requirements, elig: EligibilityResult, profile: Profile) -> list[str]:
    """Plain-language notes that are not caveats but change how to read the verdict."""
    notes: list[str] = []
    if elig.status != "BLOCKED" and profile.needs_sponsorship_future and req.sponsorship == "not_mentioned":
        notes.append("ℹ️ The posting does not say whether it sponsors visas. No blocker is stated, but that is not a "
                     "promise of H-1B sponsorship later; ask the recruiter before you rely on it.")
    if req.salary_currency and req.salary_currency != "USD" and not req.non_us_only:
        notes.append(f"ℹ️ Pay is listed in {req.salary_currency} but a U.S. location is mentioned; "
                     "check which country the role is in (OPT covers U.S. jobs only).")
    return notes


_ICON = {"APPLY": "✅ APPLY", "APPLY_WITH_CAVEAT": "⚠️ APPLY WITH CAVEAT", "SKIP": "⛔ SKIP"}


def to_markdown(r: Report) -> str:
    title = " · ".join(x for x in (r.company, r.title) if x) or "Job posting"
    out = [f"# {title}", "", f"**Verdict: {_ICON[r.verdict]}**  (eligibility: {r.eligibility.status})", ""]
    if r.notes:
        out += [*r.notes, ""]
    if r.eligibility.blockers:
        out.append("## Blockers")
        for b in r.eligibility.blockers:
            q = f' — "{b.quote}"' if b.quote else ""
            flag = "" if b.quote_verified else " _(quote not found verbatim in posting)_"
            out.append(f"- **{b.reason}**{q}{flag}")
        out.append("")
    if r.eligibility.caveats:
        out.append("## Caveats")
        for c in r.eligibility.caveats:
            q = f' — "{c.quote}"' if c.quote else ""
            out.append(f"- {c.reason}{q}")
        out.append("")
    if r.match and r.match.best:
        best = r.match.best
        out += ["## Resume pick", f"**{best.resume}** (score {best.score}/100). {best.rationale}", ""]
        for w in best.warnings:
            out.append(f"- ⚠️ {w}")
        if best.warnings:
            out.append("")
        if len(r.match.ranked) > 1:
            runner = r.match.ranked[1]
            out.append(f"Runner-up: {runner.resume} ({runner.score}/100)")
            out.append("")
        if best.evidence:
            out.append("Evidence:")
            for e in best.evidence[:12]:
                out.append(f"- {e.requirement}: `{e.resume}:{e.line_id}` \"{e.quote}\"")
            out.append("")
        if r.match.gaps:
            out.append("## Gaps (no evidence in any resume)")
            out += [f"- {g}" for g in r.match.gaps]
            out.append("_Do not add these to a resume unless they are true._")
            out.append("")
        if r.match.skipped_outdated:
            out.append(f"Skipped outdated resumes: {', '.join(r.match.skipped_outdated)}")
            out.append("")
        if r.match.dropped_claims:
            out.append(f"Grounding check removed {len(r.match.dropped_claims)} uncited claim(s).")
            out.append("")
    if r.salary_note:
        out += ["## Salary", r.salary_note, ""]
    out += ["---",
            "_Visa notes describe what this posting says, not legal advice. "
            "For edge cases, ask your school's international student office._",
            f"_Mode: {r.mode} · {r.stats.latency_s:.1f}s · ${r.stats.cost_usd:.4f}_"]
    return "\n".join(out)
