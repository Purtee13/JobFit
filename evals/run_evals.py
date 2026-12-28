"""Evaluation harness.

    python -m evals.run_evals --mode offline                 # rules only, free (CI)
    python -m evals.run_evals --mode llm                     # Claude extraction + matching
    python -m evals.run_evals --mode llm --match offline     # Claude extraction, offline matching
    python -m evals.run_evals --mode llm-only                # Experiment 1 baseline: model decides alone
    python -m evals.run_evals --mode llm --extractor-model claude-sonnet-5-5   # Experiment 2
    python -m evals.run_evals --mode llm --batch             # extraction through the Message Batches API (50% cost)
    python -m evals.run_evals --mode offline --min-recall 0.95   # CI gate: exit 1 below target

Writes evals/results/<stamp>-<mode>.json and .md.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from jobfit import budget, eligibility, extractor, matcher
from jobfit.config import load_profile, resume_dir
from jobfit.llm import add_usage, check_stop, client
from jobfit.report import salary_note, verdict_for
from jobfit.resumes import load_library
from jobfit.schemas import Report, Requirements, RunStats

HERE = Path(__file__).resolve().parent
STATUSES = ["BLOCKED", "CAVEAT", "ELIGIBLE"]
BLOCKER_TYPES = ["us_person", "clearance", "sponsorship", "grad_window", "undergrad_only", "residency"]


def load_labels(path: Path, limit: int | None = None, ids: list[str] | None = None) -> list[dict]:
    rows = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if ids:
        rows = [r for r in rows if r["id"] in ids]
    return rows[:limit] if limit else rows


# --------------------------------------------------------------------------
# Experiment 1 baseline: the model makes the eligibility call by itself.
# --------------------------------------------------------------------------


class _LLMVerdict(BaseModel):
    status: str  # BLOCKED | CAVEAT | ELIGIBLE
    blockers: list[str]  # subset of BLOCKER_TYPES
    reason: str


LLM_ONLY_PROMPT = """You screen job postings for a candidate on F-1 / STEM OPT who will need H-1B sponsorship later,
is not a U.S. Person, cannot get a security clearance, and graduates with an MS in {grad}.
Decide: BLOCKED (cannot apply), CAVEAT (can apply with a concern), or ELIGIBLE.
Blocker types: us_person (citizenship, green card, ITAR/EAR), clearance, sponsorship (no sponsorship now or later), grad_window,
undergrad_only (must be enrolled in a Bachelor's program), residency (minimum years living in the U.S.; the candidate
has lived in the U.S. since {us_since})."""


def llm_only(posting: str, profile, stats: RunStats, model: str) -> tuple[str, list[str]]:
    budget.guard(budget.EST_LLM_ONLY, "llm-only verdict")
    resp = client().messages.parse(
        model=model, max_tokens=2000, output_config={"effort": "low"}, output_format=_LLMVerdict,
        system=LLM_ONLY_PROMPT.format(grad=profile.grad_date, us_since=profile.us_since or "an unknown date"),
        messages=[{"role": "user", "content": f"<posting>\n{posting}\n</posting>"}],
    )
    add_usage(stats, model, resp.usage, "llm-only")
    check_stop(resp)
    v = resp.parsed_output
    status = v.status.upper() if v and v.status.upper() in STATUSES else "CAVEAT"
    return status, [b for b in (v.blockers if v else []) if b in BLOCKER_TYPES]


# --------------------------------------------------------------------------
# Batch extraction (Message Batches API)
# --------------------------------------------------------------------------


def batch_extract(postings: dict[str, str], model: str | None, stats_by_id: dict[str, RunStats]) -> dict[str, Requirements]:
    from anthropic.lib._parse._transform import to_json_output_format

    fmt = to_json_output_format(extractor.ExtractedRequirements)
    requests = []
    for pid, text in postings.items():
        params = extractor.build_request(text, model)
        params["output_config"] = {**params["output_config"], "format": fmt}
        requests.append({"custom_id": pid, "params": params})
    budget.guard(budget.EST_EXTRACT * len(requests) / 2, f"batch extraction of {len(requests)} postings")
    batch = client().messages.batches.create(requests=requests)
    print(f"Batch {batch.id} submitted with {len(requests)} postings; polling...", file=sys.stderr)
    while client().messages.batches.retrieve(batch.id).processing_status != "ended":
        time.sleep(20)
    out: dict[str, Requirements] = {}
    used_model = model or extractor.EXTRACTOR_MODEL
    for res in client().messages.batches.results(batch.id):
        if res.result.type != "succeeded":
            print(f"  {res.custom_id}: {res.result.type}", file=sys.stderr)
            continue
        msg = res.result.message
        add_usage(stats_by_id[res.custom_id], used_model, msg.usage, "batch extract", discount=0.5)
        text = "".join(b.text for b in msg.content if b.type == "text")
        out[res.custom_id] = extractor.normalize(extractor.ExtractedRequirements.model_validate_json(text).to_requirements())
    return out


# --------------------------------------------------------------------------
# Run
# --------------------------------------------------------------------------


def run_one(label: dict, posting: str, args, profile, docs, pre: Requirements | None, stats: RunStats) -> dict:
    t0 = time.perf_counter()
    pred_resumes: list[str] = []
    fabricated = 0
    dropped = 0
    if args.mode == "llm-only":
        status, blockers = llm_only(posting, profile, stats, args.extractor_model or "claude-sonnet-5-5")
        caveats: list[str] = []
    else:
        if args.mode == "agent":
            from jobfit.agent import run as run_agent

            report: Report = run_agent(posting, posting_id=label["id"])
            stats = report.stats
        else:
            if pre is not None:
                req = pre
            elif args.mode == "llm":
                req = extractor.extract(posting, stats, args.extractor_model)
            else:
                req = extractor.extract_offline(posting)
            elig = eligibility.check(req, profile, posting)
            match = None
            if elig.status != "BLOCKED" and docs:
                match = (matcher.match_llm(req, docs, posting, stats) if args.match == "llm"
                         else matcher.match_offline(req, docs, posting))
            report = Report(posting_id=label["id"], company=req.company, title=req.title, verdict=verdict_for(elig),
                            eligibility=elig, requirements=req, match=match, salary_note=salary_note(req), stats=stats)
        status = report.eligibility.status
        blockers = report.eligibility.blocker_codes
        caveats = [c.code for c in report.eligibility.caveats]
        if report.match:
            pred_resumes = [m.resume for m in report.match.ranked]
            for m in report.match.ranked[:2]:
                _, bad = matcher.ground(m.evidence, docs)
                fabricated += len(bad)
            dropped = len(report.match.dropped_claims)
    if not stats.latency_s:
        stats.latency_s = time.perf_counter() - t0
    return {"id": label["id"], "expected_status": label["expected_status"], "status": status,
            "expected_blockers": label.get("expected_blockers", []), "blockers": sorted(set(blockers)),
            "expected_caveats": label.get("expected_caveats", []), "caveats": caveats,
            "expected_resume": label.get("expected_resume"), "acceptable": label.get("acceptable", []),
            "resumes": pred_resumes[:3], "fabricated": fabricated, "dropped": dropped, "stats": stats.model_dump()}


def metrics(rows: list[dict]) -> dict:
    n = len(rows)
    correct = sum(r["status"] == r["expected_status"] for r in rows)
    confusion = {e: dict.fromkeys(STATUSES, 0) for e in STATUSES}
    for r in rows:
        confusion[r["expected_status"]][r["status"]] += 1

    should_block = [r for r in rows if r["expected_status"] == "BLOCKED"]
    posting_recall = (sum(r["status"] == "BLOCKED" for r in should_block) / len(should_block)) if should_block else None

    per_type = {}
    for t in BLOCKER_TYPES:
        tp = sum(t in r["blockers"] and t in r["expected_blockers"] for r in rows)
        fn = sum(t not in r["blockers"] and t in r["expected_blockers"] for r in rows)
        fp = sum(t in r["blockers"] and t not in r["expected_blockers"] for r in rows)
        per_type[t] = {"support": tp + fn, "recall": tp / (tp + fn) if tp + fn else None,
                       "precision": tp / (tp + fp) if tp + fp else None}

    with_resume = [r for r in rows if r["expected_resume"] and r["resumes"]]
    ok = lambda r, k: any(x == r["expected_resume"] or x in r["acceptable"] for x in r["resumes"][:k])
    top1 = sum(ok(r, 1) for r in with_resume) / len(with_resume) if with_resume else None
    top2 = sum(ok(r, 2) for r in with_resume) / len(with_resume) if with_resume else None

    lat = [r["stats"]["latency_s"] for r in rows]
    cost = [r["stats"]["cost_usd"] for r in rows]
    inp = sum(r["stats"]["input_tokens"] for r in rows)
    cr = sum(r["stats"]["cache_read_tokens"] for r in rows)
    cw = sum(r["stats"]["cache_write_tokens"] for r in rows)
    total_in = inp + cr + cw
    return {
        "n": n,
        "verdict_accuracy": correct / n if n else None,
        "blocker_recall_posting": posting_recall,
        "blocker_types": per_type,
        "confusion": confusion,
        "resume_top1": top1,
        "resume_top2": top2,
        "resume_n": len(with_resume),
        "fabricated_claims": sum(r["fabricated"] for r in rows),
        "dropped_by_grounding": sum(r["dropped"] for r in rows),
        "median_latency_s": statistics.median(lat) if lat else None,
        "mean_cost_usd": statistics.mean(cost) if cost else None,
        "total_cost_usd": sum(cost),
        "cache_hit_rate": cr / total_in if total_in else None,
        "output_tokens": sum(r["stats"]["output_tokens"] for r in rows),
    }


def _pct(x) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def to_markdown(m: dict, args, rows: list[dict]) -> str:
    out = [f"# Eval results: mode={args.mode}, match={args.match}, extractor={args.extractor_model or 'default'}",
           f"_{datetime.now():%Y-%m-%d %H:%M}, {m['n']} postings_", "",
           "| Metric | Value | Target |", "|---|---|---|",
           f"| Blocker recall (postings) | {_pct(m['blocker_recall_posting'])} | ≥ 95% |",
           f"| Verdict accuracy | {_pct(m['verdict_accuracy'])} | ≥ 90% |",
           f"| Resume top-1 / top-2 | {_pct(m['resume_top1'])} / {_pct(m['resume_top2'])} (n={m['resume_n']}) | top-2 ≥ 80% |",
           f"| Fabricated claims | {m['fabricated_claims']} (grounding removed {m['dropped_by_grounding']}) | 0 |",
           f"| Median latency | {m['median_latency_s']:.2f} s | < 30 s |",
           f"| Mean cost / posting | ${m['mean_cost_usd']:.4f} | < $0.05 |",
           f"| Cache hit rate | {_pct(m['cache_hit_rate'])} | |", "",
           "## Blocker types", "", "| Type | Support | Recall | Precision |", "|---|---|---|---|"]
    for t, v in m["blocker_types"].items():
        out.append(f"| {t} | {v['support']} | {_pct(v['recall'])} | {_pct(v['precision'])} |")
    out += ["", "## Confusion matrix (rows = expected, cols = predicted)", "",
            "| | " + " | ".join(STATUSES) + " |", "|---|" + "---|" * len(STATUSES)]
    for e in STATUSES:
        out.append(f"| {e} | " + " | ".join(str(m["confusion"][e][p]) for p in STATUSES) + " |")
    misses = [r for r in rows if r["status"] != r["expected_status"]
              or set(r["expected_blockers"]) - set(r["blockers"])]
    if misses:
        out += ["", "## Misses", ""]
        for r in misses:
            out.append(f"- `{r['id']}`: expected {r['expected_status']} {r['expected_blockers']}, "
                       f"got {r['status']} {r['blockers']} caveats={r['caveats']}")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["offline", "llm", "llm-only", "agent"], default="offline")
    ap.add_argument("--match", choices=["offline", "llm"], default=None, help="Resume matching (default: same as mode)")
    ap.add_argument("--extractor-model", default=None)
    ap.add_argument("--labels", default=str(HERE / "labels.jsonl"))
    ap.add_argument("--postings", default=str(HERE / "postings"))
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--ids", nargs="*", default=None)
    ap.add_argument("--batch", action="store_true", help="Run extraction through the Message Batches API")
    ap.add_argument("--min-recall", type=float, default=None, help="Exit 1 if posting-level blocker recall is below this")
    ap.add_argument("--out", default=str(HERE / "results"))
    ap.add_argument("--resume-dir", default=None,
                    help="Resume library to rank (default: JOBFIT_RESUME_DIR / resumes/). "
                         "Use data/sample_resumes for the synthetic sample postings.")
    args = ap.parse_args(argv)
    args.match = args.match or ("llm" if args.mode == "llm" else "offline")

    profile = load_profile()
    docs = load_library(Path(args.resume_dir) if args.resume_dir else resume_dir(), profile)
    labels = load_labels(Path(args.labels), args.limit, args.ids)
    postings = {lb["id"]: (Path(args.postings) / f"{lb['id']}.txt").read_text(encoding="utf-8") for lb in labels}
    stats = {lb["id"]: RunStats() for lb in labels}

    pre: dict[str, Requirements] = {}
    if args.batch and args.mode == "llm":
        pre = batch_extract(postings, args.extractor_model, stats)

    rows = []
    for lb in labels:
        try:
            row = run_one(lb, postings[lb["id"]], args, profile, docs, pre.get(lb["id"]), stats[lb["id"]])
        except budget.BudgetExceeded as e:
            print(f"STOPPED: {e}", file=sys.stderr)
            break
        except Exception as e:  # keep going; a crash counts as a miss
            print(f"  {lb['id']}: ERROR {e}", file=sys.stderr)
            row = {"id": lb["id"], "expected_status": lb["expected_status"], "status": "CAVEAT", "error": str(e),
                   "expected_blockers": lb.get("expected_blockers", []), "blockers": [], "caveats": [],
                   "expected_caveats": [], "expected_resume": lb.get("expected_resume"),
                   "acceptable": lb.get("acceptable", []), "resumes": [], "fabricated": 0, "dropped": 0,
                   "stats": stats[lb["id"]].model_dump()}
        mark = "ok " if row["status"] == row["expected_status"] else "XX "
        print(f"{mark}{row['id']:36s} {row['expected_status']:8s} -> {row['status']:8s} {row['blockers']}"
              f"{'  ' + row['resumes'][0] if row['resumes'] else ''}", file=sys.stderr)
        rows.append(row)

    if not rows:
        print("No postings were run.", file=sys.stderr)
        return 1
    m = metrics(rows)
    print(budget.summary(), file=sys.stderr)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{datetime.now():%Y%m%d-%H%M%S}-{args.mode}"
    (out / f"{stem}.json").write_text(json.dumps({"args": vars(args), "metrics": m, "rows": rows}, indent=2))
    md = to_markdown(m, args, rows)
    (out / f"{stem}.md").write_text(md)
    print(md)
    if args.min_recall is not None and (m["blocker_recall_posting"] or 0) < args.min_recall:
        print(f"FAIL: blocker recall {_pct(m['blocker_recall_posting'])} < {_pct(args.min_recall)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
