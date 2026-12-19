"""Paths, model routing and profile loading. Everything can be overridden by env vars."""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

from .schemas import Profile

ROOT = Path(__file__).resolve().parent.parent

# Every entry point (CLI, evals, UI, MCP server) imports this module, so .env is read once, here,
# before the overrides below. Variables already set in the shell win.
load_dotenv(ROOT / ".env")

# Model routing: a small, fast model reads postings; a stronger one orchestrates and matches.
EXTRACTOR_MODEL = os.environ.get("JOBFIT_EXTRACTOR_MODEL", "claude-haiku-5-5")
MATCHER_MODEL = os.environ.get("JOBFIT_MATCHER_MODEL", "claude-sonnet-5-5")
ORCHESTRATOR_MODEL = os.environ.get("JOBFIT_ORCHESTRATOR_MODEL", "claude-sonnet-5-5")

# USD per million tokens: (input, output, cache read, cache write 5m).
# Check https://platform.claude.com/docs/en/about-claude/pricing before quoting numbers.
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
}


def profile_path() -> Path:
    env = os.environ.get("JOBFIT_PROFILE")
    if env:
        return Path(env)
    real = ROOT / "profile.yaml"
    return real if real.exists() else ROOT / "profile.example.yaml"


def resume_dir() -> Path:
    env = os.environ.get("JOBFIT_RESUME_DIR")
    if env:
        return Path(env)
    real = ROOT / "resumes"
    return real if real.exists() and any(real.iterdir()) else ROOT / "data" / "sample_resumes"


def trace_dir() -> Path:
    return Path(os.environ.get("JOBFIT_TRACE_DIR", ROOT / "traces"))


def tracker_path() -> Path:
    return Path(os.environ.get("JOBFIT_TRACKER", ROOT / "applications.csv"))


def load_profile(path: str | Path | None = None) -> Profile:
    with open(path or profile_path(), encoding="utf-8") as f:
        return Profile.model_validate(yaml.safe_load(f))


def cost_usd(model: str, inp: int, out: int, cache_read: int = 0, cache_write: int = 0) -> float:
    p = PRICES.get(model)
    if not p:
        return 0.0
    return (inp * p[0] + out * p[1] + cache_read * p[2] + cache_write * p[3]) / 1_000_000
