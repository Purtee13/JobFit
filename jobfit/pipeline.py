"""Code-orchestrated pipeline: extract -> rules -> match -> report.

This is the default path (CLI, UI, evals). It is cheaper and more predictable
than letting a model drive the loop; `agent.py` offers the agent-driven
version of the same flow for comparison.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Literal

from . import eligibility, extractor, matcher
from .config import load_profile, resume_dir
from .hooks import Tracer
from .report import info_notes, salary_note, verdict_for
from .resumes import load_library
from .schemas import Profile, Report, ResumeDoc, RunStats

Mode = Literal["offline", "llm"]


def screen(posting: str, *, mode: Mode = "llm", match_mode: Mode | None = None, profile: Profile | None = None,
           resumes: list[ResumeDoc] | None = None, posting_id: str | None = None, tracer: Tracer | None = None,
           extractor_model: str | None = None) -> Report:
    t0 = time.perf_counter()
    profile = profile or load_profile()
    resumes = resumes if resumes is not None else load_library(resume_dir(), profile)
    match_mode = match_mode or mode
    stats = RunStats()
    tracer = tracer or Tracer(enabled=False)
    tracer.log("start", posting_id=posting_id, mode=mode, chars=len(posting))

    req = extractor.extract(posting, stats, extractor_model) if mode == "llm" else extractor.extract_offline(posting)
    tracer.log("extracted", requirements=req.model_dump())

    elig = eligibility.check(req, profile, posting)
    tracer.log("eligibility", result=elig.model_dump())

    match = None
    if elig.status != "BLOCKED" and resumes:
        match = (matcher.match_llm(req, resumes, posting, stats) if match_mode == "llm"
                 else matcher.match_offline(req, resumes, posting))
        tracer.log("matched", best=match.best.resume if match.best else None,
                   dropped=match.dropped_claims, gaps=match.gaps)

    stats.latency_s = time.perf_counter() - t0
    report = Report(posting_id=posting_id, company=req.company, title=req.title, verdict=verdict_for(elig),
                    eligibility=elig, requirements=req, match=match, salary_note=salary_note(req),
                    notes=info_notes(req, elig, profile), stats=stats, mode=mode if mode == match_mode else f"{mode}+{match_mode}-match")
    tracer.log("done", verdict=report.verdict, stats=stats.model_dump())
    return report


def screen_file(path: str | Path, **kw) -> Report:
    return screen(Path(path).read_text(encoding="utf-8"), posting_id=Path(path).stem, **kw)
