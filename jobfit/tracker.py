"""Applications tracker: one CSV row per screened posting."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from .config import tracker_path

FIELDS = ["date", "company", "title", "verdict", "status", "blockers", "resume", "score", "url", "notes"]


def log_application(company: str | None, title: str | None, verdict: str, status: str, blockers: list[str],
                    resume: str | None, score: int | None, url: str | None = None, notes: str = "",
                    path: Path | None = None) -> Path:
    path = path or tracker_path()
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow({"date": date.today().isoformat(), "company": company or "", "title": title or "",
                    "verdict": verdict, "status": status, "blockers": ";".join(blockers), "resume": resume or "",
                    "score": "" if score is None else score, "url": url or "", "notes": notes})
    return path
