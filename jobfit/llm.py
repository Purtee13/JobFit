"""Thin helpers around the Anthropic SDK: client, usage accounting."""

from __future__ import annotations

import os
from functools import lru_cache

from .config import cost_usd
from .schemas import RunStats


@lru_cache(maxsize=1)
def client():
    import anthropic

    return anthropic.Anthropic()


def has_credentials() -> bool:
    """Best-effort check so the CLI can fall back to offline mode with a clear message."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return os.path.isdir(os.path.expanduser("~/.config/anthropic"))


def add_usage(stats: RunStats, model: str, usage) -> None:
    """Add one response's token usage and cost to `stats`."""
    if usage is None:
        return
    inp = getattr(usage, "input_tokens", 0) or 0
    out = getattr(usage, "output_tokens", 0) or 0
    cr = getattr(usage, "cache_read_input_tokens", 0) or 0
    cw = getattr(usage, "cache_creation_input_tokens", 0) or 0
    stats.input_tokens += inp
    stats.output_tokens += out
    stats.cache_read_tokens += cr
    stats.cache_write_tokens += cw
    stats.cost_usd += cost_usd(model, inp, out, cr, cw)


def check_stop(resp) -> None:
    """Raise on stop reasons that mean the output cannot be trusted."""
    reason = getattr(resp, "stop_reason", None)
    if reason == "refusal":
        details = getattr(resp, "stop_details", None)
        raise RuntimeError(f"Model declined the request: {details}")
    if reason == "max_tokens":
        raise RuntimeError("Output hit max_tokens; raise the limit")
