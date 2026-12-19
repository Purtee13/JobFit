"""Standalone MCP server exposing the JobFit tools.

Run it with `jobfit-mcp` (stdio). Add it to Claude Code with
    claude mcp add jobfit -- uv run jobfit-mcp
or to Claude Desktop's config, and ask "screen this posting for me".
"""

from __future__ import annotations

import json

from mcp.server.mcpserver import MCPServer

from . import eligibility, extractor
from .config import load_profile, resume_dir
from .postings import fetch_posting as _fetch
from .resumes import load_library, render_numbered
from .schemas import Requirements
from .tracker import log_application as _log

server = MCPServer(
    name="jobfit",
    instructions=(
        "Tools for screening job postings for an F-1 / STEM OPT candidate. "
        "Use check_eligibility for any visa, citizenship or clearance decision instead of judging it yourself. "
        "Only claim the candidate has a skill when read_resume shows a line for it, and cite it as file:line."
    ),
)


@server.tool()
def list_resumes() -> str:
    """List resume files with size, modified date, a one-line profile and whether each is outdated."""
    docs = load_library(resume_dir(), load_profile())
    return json.dumps([
        {"name": d.name, "size": d.size, "modified": d.modified.isoformat(), "profile": d.summary,
         "outdated": d.outdated, "outdated_reasons": d.outdated_reasons}
        for d in docs
    ], indent=2)


@server.tool()
def read_resume(name: str) -> str:
    """Full text of one resume, every line prefixed with an id like [L12] so claims can cite name:L12."""
    for d in load_library(resume_dir(), load_profile()):
        if d.name == name:
            return render_numbered(d)
    raise ValueError(f"No resume named {name!r}. Call list_resumes first.")


@server.tool()
def get_profile() -> str:
    """The candidate profile: work authorization, degrees, graduation date and honesty rules."""
    return load_profile().model_dump_json(indent=2)


@server.tool()
def extract_requirements(posting: str, offline: bool = False) -> str:
    """Extract structured requirements (sponsorship, citizenship, clearance, grad window, skills...) from posting text."""
    req = extractor.extract_offline(posting) if offline else extractor.extract(posting)
    return req.model_dump_json(indent=2)


@server.tool()
def check_eligibility(requirements: dict, posting: str | None = None) -> str:
    """Apply the deterministic eligibility rules to extracted requirements. Returns ELIGIBLE, CAVEAT or BLOCKED with reasons."""
    result = eligibility.check(Requirements.model_validate(requirements), load_profile(), posting)
    return result.model_dump_json(indent=2)


@server.tool()
def fetch_posting(url: str) -> str:
    """Fetch a job posting URL and return its readable text."""
    return _fetch(url)


@server.tool()
def log_application(company: str, title: str, verdict: str, status: str, resume: str = "",
                    blockers: list[str] | None = None, url: str = "", notes: str = "") -> str:
    """Append one screened posting to the applications tracker CSV."""
    path = _log(company, title, verdict, status, blockers or [], resume or None, None, url or None, notes)
    return f"Logged to {path}"


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
