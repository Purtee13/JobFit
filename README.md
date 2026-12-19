# JobFit Agent

Paste a job posting (text, URL or PDF). JobFit extracts the requirements with Claude, applies hard
eligibility rules for an F-1 / STEM OPT candidate in plain Python, picks the best resume from a local
library with line-cited evidence, lists honest gaps, and writes a short apply / skip report. An eval
harness measures how often it is right.

```
$ jobfit screen evals/postings/blocked-hidden-footer.txt
# Helix Aerospace Software · Junior Software Developer
**Verdict: ⛔ SKIP**  (eligibility: BLOCKED)
## Blockers
- **U.S. Person required (export control: ITAR/EAR)** — "Note: This specific position involves access to
  technology controlled under the Export Administration Regulations (EAR); only U.S. persons will be considered."
```

## Why

Every new-grad posting needs the same manual checks: blockers buried in the text ("must be a U.S. Person",
"no sponsorship now or in the future", "Top Secret clearance", graduation windows, Bachelor's-only), which of
20+ resume files to send, which gaps are real, and what salary to ask for. Mistakes are costly: applying to
roles with legal blockers, or sending a resume with outdated wording.

## Design: Claude reads, code decides

```
 posting (text / URL / PDF)
          │
          ▼
 ┌──────────────────────┐   strict JSON schema, every field with an exact quote
 │ Requirement extractor │── claude-haiku-5-5, structured outputs, cached system prompt
 └──────────┬───────────┘
            ▼
 ┌──────────────────────┐   deterministic Python, unit tested
 │  Eligibility engine   │── ELIGIBLE / CAVEAT / BLOCKED + reasons + verified quotes
 └──────────┬───────────┘   + keyword safety net: unexplained blocker wording → CAVEAT
            ▼ (not blocked)
 ┌──────────────────────┐   deterministic ranking, then optional claude-sonnet-5-5 pass
 │    Resume matcher     │── evidence must cite resume:line; grounding check drops the rest
 └──────────┬───────────┘
            ▼
     Report (Markdown + JSON) · JSONL trace · applications.csv
```

- **Hybrid rules + LLM.** The model is good at reading messy postings; code is better at legal eligibility.
  The verdict is explainable, testable, and never "talked out of" a blocker.
- **Tuned for recall.** Conflicts resolve to the more restrictive reading. A keyword scanner re-reads the
  posting; any blocker wording the extractor did not account for becomes a CAVEAT, so a miss is never silent.
- **Grounded claims.** Resume lines carry ids (`Resume_ml_ai.md:L12`). Evidence whose quote is not on the
  cited line is dropped and counted. "You have X" sentences without a citation are removed.
- **Two orchestrators.** `pipeline.py` (code-driven; default, cheap, predictable) and `agent.py`
  (Claude Agent SDK; Sonnet drives in-process MCP tools and a `resume-matcher` subagent; the rule engine
  still recomputes the verdict afterwards).

## Quick start

```bash
uv sync --all-extras
cp .env.example .env              # add ANTHROPIC_API_KEY (or run `ant auth login`)
cp profile.example.yaml profile.yaml   # your real profile (gitignored)
mkdir resumes && cp ~/path/to/*.pdf resumes/   # your real resumes (gitignored)

uv run jobfit resumes                                  # list the library, outdated files flagged
uv run jobfit screen posting.txt                       # Claude extraction + matching
uv run jobfit screen https://jobs.example.com/123 --fast-match --log
uv run jobfit screen posting.txt --offline             # rules only, no API key
uv run jobfit agent posting.txt                        # Agent SDK orchestrator
uv run streamlit run app/streamlit_app.py              # UI
```

**Spending cap.** Every paid API call is checked against a local ledger first. A call that could push total
spend past `JOBFIT_BUDGET_USD` (default $4.50) is refused before it is sent. `uv run jobfit spend` shows the total.

Without `profile.yaml` / `resumes/`, JobFit uses `profile.example.yaml` and the fictional resumes in
`data/sample_resumes/`.

### MCP server

The same tools are exposed as a standalone MCP server (official MCP Python SDK):
`list_resumes`, `read_resume`, `get_profile`, `extract_requirements`, `check_eligibility`,
`fetch_posting`, `log_application`.

```bash
claude mcp add jobfit -- uv --directory /path/to/JobFit run jobfit-mcp
```

For Claude Desktop, add to `claude_desktop_config.json`:

```json
{"mcpServers": {"jobfit": {"command": "uv", "args": ["--directory", "/path/to/JobFit", "run", "jobfit-mcp"]}}}
```

### Agent Skill

`.claude/skills/visa-eligibility-screening/SKILL.md` holds the glossary (U.S. Person, ITAR/EAR,
Public Trust, "no sponsorship now or in the future", footer traps). The Agent SDK orchestrator enables it;
Claude Code picks it up automatically in this repo.

## Evaluation

```bash
uv run python -m evals.run_evals --mode offline                  # rules only (CI gate)
uv run python -m evals.run_evals --mode llm                      # hybrid: Claude extraction + rules
uv run python -m evals.run_evals --mode llm-only                 # Experiment 1 baseline: model decides alone
uv run python -m evals.run_evals --mode llm --extractor-model claude-sonnet-5-5   # Experiment 2
uv run python -m evals.run_evals --mode llm --batch              # Message Batches API, half price
```

Metrics: blocker recall (posting level and per type) and precision, verdict accuracy, confusion matrix,
resume top-1 / top-2 agreement, fabricated claims, median latency, cost per posting, cache hit rate.
Results go to `evals/results/` (JSON + Markdown).

**Dataset.** `evals/postings/` currently holds 15 **synthetic** postings (5 blocked, 5 caveat, 5 clean,
including adversarial footers, double negatives and "we sponsor some roles but not this one"), labeled in
`evals/labels.jsonl`. They were written while building the rules, so scores on them are a smoke test, not a
result. Real numbers come from 30+ real, anonymized postings.

### Results

| Experiment | Postings | Blocker recall | Verdict acc. | Resume top-2 | Cost / posting | Median latency |
|---|---|---|---|---|---|---|
| Offline rules (synthetic samples, smoke test) | 15 | 100% | 100% | 100% | $0 | <0.1 s |
| 1. LLM-only vs hybrid | _todo_ | | | | | |
| 2. Haiku vs Sonnet extractor | _todo_ | | | | | |
| 3. With vs without prompt caching | _todo_ | | | | | |
| 4. Adversarial postings | _todo_ | | | | | |

### Targets

| Goal | Target |
|---|---|
| Blocker recall | ≥ 95% |
| Verdict accuracy | ≥ 90% |
| Resume in top 2 | ≥ 80% |
| Fabricated claims | 0 |
| Latency / cost | < 30 s, < $0.05 per posting |

## Repository layout

```
jobfit/
  schemas.py      Pydantic models: Requirements, Profile, EligibilityResult, ResumeMatch, Report
  extractor.py    Claude structured-output extraction (Haiku), Batches request builder
  heuristic.py    Offline extractor + blocker keyword safety net
  eligibility.py  Deterministic rule engine
  resumes.py      Resume library (PDF / txt / md) with line ids, outdated detection
  matcher.py      Deterministic ranking, Claude re-ranking, grounding check
  skills.py       Skill vocabulary and aliases
  pipeline.py     Code-driven orchestrator
  agent.py        Claude Agent SDK orchestrator (in-process MCP tools + subagent + hooks)
  mcp_server.py   Standalone MCP server
  hooks.py        Tracing (JSONL), PII redaction, uncited-claim filter, Agent SDK hooks
  report.py       Verdict + Markdown report
  postings.py     URL / HTML / PDF posting input
  tracker.py      applications.csv logger
  cli.py          `jobfit` command
.claude/skills/visa-eligibility-screening/SKILL.md
app/streamlit_app.py
evals/  postings/*.txt  labels.jsonl  run_evals.py
tests/  eligibility, matcher, pipeline tests
.github/workflows/ci.yml   tests + offline eval gate on push; nightly 10-posting LLM eval
Dockerfile
```

## Privacy

Real resumes, `profile.yaml`, traces and the tracker CSV are gitignored. Only the text needed for a run is
sent to the API. Traces redact emails, phone numbers and ID-like numbers. The public repo uses fictional
sample data.

## Limits

Visa notes describe what a posting says. They are not legal advice; for edge cases ask your school's
international student office.
