"""Agent-driven orchestrator built on the Claude Agent SDK.

Same flow as `pipeline.py`, but Sonnet drives the loop through in-process
MCP tools and delegates resume reading to a `resume-matcher` subagent.
The rule engine stays authoritative: after the run, the verdict is
recomputed in code from the requirements the agent extracted, and any
"you have X" sentence without a resume:line citation is removed.

Needs the Claude Code CLI that ships with `claude-agent-sdk` and an
Anthropic API key in the environment.
"""

from __future__ import annotations

import asyncio
import json
import time

from claude_agent_sdk import (
    AgentDefinition,
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    TextBlock,
    create_sdk_mcp_server,
    query,
    tool,
)

from . import budget, eligibility, extractor, matcher
from .config import EXTRACTOR_MODEL, ORCHESTRATOR_MODEL, ROOT, load_profile, resume_dir
from .hooks import Tracer, agent_hooks, filter_ungrounded
from .report import info_notes, salary_note, verdict_for
from .resumes import load_library, render_numbered
from .schemas import Report, Requirements, RunStats
from .tracker import log_application

SYSTEM_PROMPT = """You are JobFit, an assistant that screens one job posting for an F-1 / STEM OPT candidate.

Workflow:
1. Call extract_requirements with the full posting text.
2. Call check_eligibility with the requirements JSON and the posting. Its status is final: never override a BLOCKED result, and never decide visa questions yourself. The visa-eligibility-screening skill explains the terms if you need them.
3. If the status is not BLOCKED, ask the resume-matcher subagent to pick the best resume and runner-up for these requirements.
4. Answer with the structured result.

Honesty rules:
- Only say the candidate has a skill when a resume line shows it, and cite it as file:L<n>.
- List required skills with no evidence as gaps. Never suggest adding them unless they are true.
- Phrase visa points as "this posting says ..." with the quote. This is not legal advice; for edge cases, point to the school's international student office."""

MATCHER_SUBAGENT_PROMPT = """You choose the best resume for a job from the candidate's library.
Call list_resumes, skip any resume marked outdated, call score_resumes for a first ranking, then read_resume for the top 2-3.
Return the best file and a runner-up, each with evidence as file:L<n> "exact line text". Never claim a skill without a line."""

OUTPUT_SCHEMA = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {
            "best_resume": {"type": ["string", "null"]},
            "runner_up": {"type": ["string", "null"]},
            "summary": {"type": "string", "description": "3-5 sentences: verdict, why, resume pick with citations"},
            "gaps": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["best_resume", "runner_up", "summary", "gaps"],
        "additionalProperties": False,
    },
}


def _text(obj) -> dict:
    return {"content": [{"type": "text", "text": obj if isinstance(obj, str) else json.dumps(obj, default=str)}]}


def build_server(state: dict):
    """In-process MCP tools. `state` collects what the tools saw so code can re-check the agent."""
    profile = load_profile()
    docs = load_library(resume_dir(), profile)

    @tool("extract_requirements", "Extract structured requirements with evidence quotes from the posting text",
          {"posting": str})
    async def extract_tool(args):
        req = await asyncio.to_thread(extractor.extract, args["posting"], state["stats"], EXTRACTOR_MODEL)
        state["requirements"] = req
        return _text(req.model_dump_json())

    @tool("check_eligibility", "Apply the deterministic eligibility rules; returns ELIGIBLE, CAVEAT or BLOCKED",
          {"requirements": dict, "posting": str})
    async def eligibility_tool(args):
        req = Requirements.model_validate(args["requirements"])
        state.setdefault("requirements", req)
        return _text(eligibility.check(req, profile, args.get("posting")).model_dump_json())

    @tool("list_resumes", "List resume files with a one-line profile and outdated flag", {})
    async def list_tool(args):
        return _text([{"name": d.name, "modified": d.modified.isoformat(), "profile": d.summary,
                       "outdated": d.outdated} for d in docs])

    @tool("read_resume", "Read one resume; each line has an id like [L12]", {"name": str})
    async def read_tool(args):
        for d in docs:
            if d.name == args["name"]:
                return _text(render_numbered(d))
        return {"content": [{"type": "text", "text": f"No resume named {args['name']!r}"}], "is_error": True}

    @tool("score_resumes", "Deterministic first-pass ranking of current resumes for the extracted requirements", {})
    async def score_tool(args):
        req = state.get("requirements")
        if req is None:
            return {"content": [{"type": "text", "text": "Call extract_requirements first"}], "is_error": True}
        m = matcher.match_offline(req, docs)
        state["match"] = m
        return _text([{"resume": r.resume, "score": r.score, "required_covered": r.required_covered}
                      for r in m.ranked] + [{"gaps": m.gaps}])

    tools = [extract_tool, eligibility_tool, list_tool, read_tool, score_tool]
    return create_sdk_mcp_server(name="jobfit", version="1.0.0", tools=tools), profile, docs


async def run_agent(posting: str, posting_id: str | None = None, log: bool = False, verbose: bool = False) -> Report:
    t0 = time.perf_counter()
    budget.guard(budget.EST_AGENT, "agent run")
    state: dict = {"stats": RunStats()}
    tracer = Tracer()
    server, profile, docs = build_server(state)
    tool_names = ["extract_requirements", "check_eligibility", "list_resumes", "read_resume", "score_resumes"]
    options = ClaudeAgentOptions(
        model=ORCHESTRATOR_MODEL,
        system_prompt=SYSTEM_PROMPT,
        mcp_servers={"jobfit": server},
        tools=["Agent"],  # no file or shell access; only the subagent tool plus our MCP tools
        allowed_tools=[f"mcp__jobfit__{n}" for n in tool_names] + ["Agent"],
        agents={
            "resume-matcher": AgentDefinition(
                description="Picks the best resume from the library with line-cited evidence",
                prompt=MATCHER_SUBAGENT_PROMPT,
                tools=[f"mcp__jobfit__{n}" for n in ("list_resumes", "read_resume", "score_resumes")],
                model="sonnet",
            )
        },
        skills=["visa-eligibility-screening"],
        cwd=str(ROOT),
        hooks=agent_hooks(tracer),
        output_format=OUTPUT_SCHEMA,
        max_turns=20,
        max_budget_usd=min(budget.EST_AGENT, budget.remaining()),
    )
    result: ResultMessage | None = None
    async for msg in query(prompt=f"Screen this posting:\n<posting>\n{posting}\n</posting>", options=options):
        if verbose and isinstance(msg, AssistantMessage):
            for block in msg.content:
                if isinstance(block, TextBlock):
                    print(block.text)
        if isinstance(msg, ResultMessage):
            result = msg

    stats: RunStats = state["stats"]
    if result is not None and result.total_cost_usd:
        stats.cost_usd += result.total_cost_usd
        budget.record(result.total_cost_usd, "agent orchestrator", ORCHESTRATOR_MODEL)
    req: Requirements = state.get("requirements") or await asyncio.to_thread(extractor.extract, posting, stats)

    # Code, not the agent, makes the final eligibility call.
    elig = eligibility.check(req, profile, posting)
    match = None
    notes: list[str] = info_notes(req, elig, profile)
    if elig.status != "BLOCKED":
        match = state.get("match") or matcher.match_offline(req, docs, posting)
        out = (result.structured_output if result else None) or {}
        best = out.get("best_resume")
        if best and best in {m.resume for m in match.ranked}:
            match.ranked.sort(key=lambda m: (m.resume != best, -m.score))
        summary, removed = filter_ungrounded(out.get("summary", ""))
        if summary:
            notes.append(summary)
        match.dropped_claims += removed
    stats.latency_s = time.perf_counter() - t0
    report = Report(posting_id=posting_id, company=req.company, title=req.title, verdict=verdict_for(elig),
                    eligibility=elig, requirements=req, match=match, salary_note=salary_note(req), notes=notes,
                    stats=stats, mode="agent")
    tracer.log("done", verdict=report.verdict, stats=stats.model_dump())
    if log:
        log_application(req.company, req.title, report.verdict, elig.status, elig.blocker_codes,
                        match.best.resume if match and match.best else None,
                        match.best.score if match and match.best else None)
    return report


def run(posting: str, **kw) -> Report:
    return asyncio.run(run_agent(posting, **kw))
