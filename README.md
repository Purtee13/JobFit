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

### Web app

`uv run streamlit run app/streamlit_app.py` opens the app: paste a posting (or click an example), and it shows
the verdict, the reason with the exact sentence from the posting, the resume to send with proof lines, missing
skills and salary. Tabs for saved applications, the resume library (with outdated / wrong-GPA flags) and how it
works. Pasted text is HTML-escaped before display.

<img src="docs/screenshot-apply.png" alt="JobFit app showing an Apply verdict and the best resume" width="49%"> <img src="docs/screenshot-skip.png" alt="JobFit app showing a Skip verdict with the export-control quote" width="49%">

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

**Datasets.**

- `evals/postings/`: 50 **synthetic** postings with fictional companies (19 blocked, 15 caveat, 16 clean). They
  cover every rule, plus adversarial wording: footers, double negatives, "we sponsor some roles but not this
  one", EEO "immigration status" boilerplate, "no experience required" next to a TS/SCI line, "hybrid cloud",
  "opt out", "W2 only / no C2C", green card offered as a benefit, citizenship listed only as nice-to-have, and F-1 OPT accepted next to "Green Card" in the same list.
  They were written while building the rules, so scores on them are a regression check run in CI, not a result.
- **Real postings (private, not in this repo):** 28 real early-career SWE / ML postings from December 2026,
  hand-labeled by the candidate.
  - **Held-out set (18):** 9 eligible, 1 caveat, 8 blocked (2 clearance, 2 "no sponsorship now or in the
    future", 2 U.S.-citizen-plus-clearance, 1 ITAR U.S. Person, 1 residency rule). The labels were fixed
    before JobFit ran in any Claude mode, and no code was changed after seeing them.
  - **Dev set (10):** used to find and fix bugs (nice-to-have citizenship read as a requirement, "F-1 OPT
    accepted" lists, undergrad-only co-ops), so they are not counted as results.

### Results (held-out real postings, n = 18)

| Setup | Verdict acc. | Blocker recall (posting) | Cost / posting | Median latency |
|---|---|---|---|---|
| Offline rules only, no API | 94.4% | 100% | $0 | 0.16 s |
| **Haiku 5.5 extraction + rules (default)** | **100%** | **100%** | **$0.0004** | 2.2 s |
| Sonnet 5.5 extraction + rules | 100% | 100% | $0.0077 | 2.9 s |
| Sonnet 5.5 alone, no rules (LLM-only) | 88.9% | 100% | $0.0054 | 2.0 s |
| Haiku + rules via Message Batches API | 100% | 100% | $0.0002 | minutes (async) |
| Full run with Sonnet resume matching (10 non-blocked postings) | 100% | n/a | $0.020 (warm cache) | 11 s |

What the experiments show:

1. **Hybrid beats LLM-only.** Sonnet deciding alone was as good at catching blockers, but it made up
   blockers that were not in the text: it assumed "security clearance" means "U.S. citizen" (us_person
   precision 60%) and put two clean postings on CAVEAT. With the hybrid, the model only extracts, and code
   applies the rules, so its answers are reproducible and each one can be traced to a quoted sentence.
2. **Haiku is enough for extraction.** Haiku + rules matched Sonnet + rules on verdicts at about 1/19 of
   the cost. Its one difference was an extra "sponsorship" blocker on a posting that was already blocked
   for ITAR, and that extra blocker did not appear again in the batch run.
3. **Prompt caching and batching.** About 65% of extraction input tokens were cache hits (the system prompt is
   cached), and 97% for resume matching, where the whole resume library sits in the cached prefix. The first
   uncached matching call cost $0.137, and later ones cost about $0.02. The Batches API cut extraction cost by a further 44%.
4. **Rules alone are a strong free baseline.** The offline rules caught every blocked posting. They missed
   one onsite caveat ("Able to work onsite" wording) and one of two reasons on a citizen-plus-clearance
   posting.
5. **Grounding.** Across the matching runs, 0 fabricated resume claims reached a report; the grounding check
   dropped 1 claim it could not tie to a resume line.

Total API spend for all real-posting experiments: **$0.58**.

**Limits of these numbers.** 18 postings is a small sample, with only one CAVEAT case and no
graduation-window case in the held-out set. One posting was right for the wrong reason: at the time,
JobFit had no U.S.-residency rule, and it blocked the posting because it read "Public Trust" as a
security clearance (Public Trust is a suitability check). Resume ranking was not scored, because the
candidate reuses and renames resumes, so there is no reliable "correct resume" label.

**Fixes after the held-out run.** Public Trust is now a caveat, a "lived in the U.S. X of the past Y years"
rule compares against `us_since` in the profile, and the offline rules now catch "Able to work onsite" and
"Citizenship Requirement: Must be a U.S. Citizen" header lines. All four came from the held-out run, so those
postings now count as development data. The table above shows the numbers from before the fix. A second
held-out set is being collected.

On the 50 synthetic postings, offline rules alone score 100% verdict accuracy and 100% blocker recall.

### CI/CD

- **CI** (`ci.yml`), on every push and pull request: lint (ruff), 100+ unit tests (pytest), then the offline
  eval on the 50 synthetic postings. The build fails if blocker recall drops below 95%, so a change that makes
  screening worse cannot merge unnoticed. A nightly job runs a 10-posting Claude eval when an
  `ANTHROPIC_API_KEY` secret is set.
- **CD** (`release.yml`): when CI passes on `main`, GitHub Actions builds the Docker image, smoke-tests it (an
  offline screen of a sample posting must return SKIP), and publishes it to GitHub Container Registry as
  `ghcr.io/purtee13/jobfit:latest` and `:sha-…`. Version tags (`v0.2.0`) publish matching image tags.
  `docker run -p 8501:8501 ghcr.io/purtee13/jobfit` starts the UI.
- **Dependabot** opens weekly update PRs for Python dependencies and Actions, and CI checks each one.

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
.github/workflows/ci.yml       CI: ruff, pytest, offline eval gate on every push; nightly 10-posting LLM eval
.github/workflows/release.yml  CD: after CI passes on main, build the Docker image, smoke-test it, push to GHCR
.github/dependabot.yml         weekly dependency and Actions updates
Dockerfile, .dockerignore
```

## Privacy

Real resumes, `profile.yaml`, traces and the tracker CSV are gitignored. Only the text needed for a run is
sent to the API. Traces redact emails, phone numbers and ID-like numbers. The public repo uses fictional
sample data.

## Limits

Visa notes describe what a posting says. They are not legal advice; for edge cases ask your school's
international student office.
