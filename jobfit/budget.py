"""Hard spending cap for the Anthropic API.

Every paid call goes through `guard(estimate)` first and `record(cost)` after.
Spend is kept in a local ledger (gitignored). Once the recorded total plus the
worst-case estimate of the next call would pass the budget, the call is refused
with `BudgetExceeded` instead of being sent.

    JOBFIT_BUDGET_USD      total budget, default 4.50 (keeps a buffer under $5)
    JOBFIT_SPEND_LEDGER    ledger file, default .jobfit_spend.json in the repo
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from .config import ROOT

DEFAULT_BUDGET = 4.50

# Worst-case cost estimates per call, in USD (generous on purpose).
EST_EXTRACT = 0.005
EST_MATCH = 0.20
EST_LLM_ONLY = 0.03
EST_AGENT = 0.50


class BudgetExceeded(RuntimeError):
    pass


def budget() -> float:
    return float(os.environ.get("JOBFIT_BUDGET_USD", DEFAULT_BUDGET))


def ledger_path() -> Path:
    return Path(os.environ.get("JOBFIT_SPEND_LEDGER", ROOT / ".jobfit_spend.json"))


def _load() -> dict:
    p = ledger_path()
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"total_usd": 0.0, "calls": 0, "entries": []}


def spent() -> float:
    return _load()["total_usd"]


def remaining() -> float:
    return max(0.0, budget() - spent())


def guard(estimate: float, what: str = "API call") -> None:
    """Refuse the call if it could push total spend past the budget."""
    total = spent()
    if total + estimate > budget():
        raise BudgetExceeded(
            f"Budget guard: {what} could cost up to ${estimate:.3f}; spent ${total:.3f} of ${budget():.2f}. "
            "Use --offline / --fast-match, or raise JOBFIT_BUDGET_USD on purpose."
        )


def record(cost: float, what: str, model: str = "") -> None:
    if cost <= 0:
        return
    data = _load()
    data["total_usd"] = round(data["total_usd"] + cost, 6)
    data["calls"] += 1
    data["entries"] = (data["entries"] + [{
        "ts": datetime.now(UTC).isoformat(timespec="seconds"), "what": what, "model": model,
        "cost_usd": round(cost, 6)}])[-500:]
    p = ledger_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")


def summary() -> str:
    d = _load()
    return f"Spent ${d['total_usd']:.4f} of ${budget():.2f} budget over {d['calls']} calls (${remaining():.4f} left)."
