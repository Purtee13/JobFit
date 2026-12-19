"""Command line interface.

    jobfit screen posting.txt            # Claude extraction + matching
    jobfit screen https://... --offline  # rules only, no API key needed
    jobfit screen - < posting.txt --json
    jobfit agent posting.txt             # Agent SDK orchestrator
    jobfit resumes                       # list the resume library
"""

from __future__ import annotations

import argparse
import sys

from .config import load_profile, resume_dir
from .hooks import Tracer
from .llm import has_credentials
from .postings import read_posting
from .report import to_markdown
from .resumes import load_library
from .tracker import log_application


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv()


def _posting(src: str) -> str:
    return sys.stdin.read() if src == "-" else read_posting(src)


def cmd_screen(a: argparse.Namespace) -> int:
    from .pipeline import screen

    mode = "offline" if a.offline else "llm"
    if mode == "llm" and not has_credentials():
        print("No Anthropic credentials found (set ANTHROPIC_API_KEY or run `ant auth login`). "
              "Falling back to --offline.", file=sys.stderr)
        mode = "offline"
    match_mode = "offline" if a.fast_match else mode
    report = screen(_posting(a.posting), mode=mode, match_mode=match_mode, tracer=Tracer(enabled=not a.no_trace))
    _emit(report, a)
    return 0


def cmd_agent(a: argparse.Namespace) -> int:
    from .agent import run

    report = run(_posting(a.posting), verbose=a.verbose)
    _emit(report, a)
    return 0


def _emit(report, a) -> None:
    print(report.model_dump_json(indent=2) if a.json else to_markdown(report))
    if getattr(a, "log", False):
        m = report.match
        path = log_application(report.company, report.title, report.verdict, report.eligibility.status,
                               report.eligibility.blocker_codes, m.best.resume if m and m.best else None,
                               m.best.score if m and m.best else None,
                               a.posting if a.posting.startswith("http") else None)
        print(f"\nLogged to {path}", file=sys.stderr)


def cmd_spend(a: argparse.Namespace) -> int:
    from . import budget

    print(budget.summary())
    return 0


def cmd_resumes(a: argparse.Namespace) -> int:
    for d in load_library(resume_dir(), load_profile()):
        flag = "  [OUTDATED: " + "; ".join(d.outdated_reasons) + "]" if d.outdated else ""
        print(f"{d.name:40s} {d.modified}  {d.summary}{flag}")
    return 0


def main(argv: list[str] | None = None) -> int:
    _load_dotenv()
    ap = argparse.ArgumentParser(prog="jobfit", description="Screen job postings and pick the right resume.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("screen", help="Screen one posting (file path, URL, or - for stdin)")
    s.add_argument("posting")
    s.add_argument("--offline", action="store_true", help="Rules only; no API calls")
    s.add_argument("--fast-match", action="store_true", help="Use Claude for extraction but rank resumes offline")
    s.add_argument("--json", action="store_true", help="Print the full report as JSON")
    s.add_argument("--log", action="store_true", help="Append the result to the applications tracker")
    s.add_argument("--no-trace", action="store_true", help="Do not write a JSONL trace")
    s.set_defaults(func=cmd_screen)

    g = sub.add_parser("agent", help="Screen one posting with the Agent SDK orchestrator")
    g.add_argument("posting")
    g.add_argument("--json", action="store_true")
    g.add_argument("--log", action="store_true")
    g.add_argument("--verbose", action="store_true")
    g.set_defaults(func=cmd_agent)

    sp = sub.add_parser("spend", help="Show API spend against the budget")
    sp.set_defaults(func=cmd_spend)

    r = sub.add_parser("resumes", help="List the resume library")
    r.set_defaults(func=cmd_resumes)

    a = ap.parse_args(argv)
    from .budget import BudgetExceeded

    try:
        return a.func(a)
    except BudgetExceeded as e:
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
