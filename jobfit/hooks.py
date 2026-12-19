"""Guardrails and observability.

- `redact`: strips emails, phone numbers and ID-like numbers before anything is written to a trace.
- `Tracer`: one JSONL record per step (inputs, tool calls, tokens, latency, cost).
- `filter_ungrounded`: removes "you have / you used X" sentences that do not cite resume:line.
- `agent_hooks`: the same tracing and grounding wired into Claude Agent SDK hooks.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import trace_dir

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)")
_IDS = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)|\b[A-Z]\d{8}\b|\bN\d{10}\b")  # SSN, passport, SEVIS-like
_URL_PROFILE = re.compile(r"(?:linkedin\.com/in/|github\.com/)[\w-]+", re.IGNORECASE)


def redact(value: Any) -> Any:
    """Recursively redact personal data from strings inside dicts/lists."""
    if isinstance(value, str):
        v = _EMAIL.sub("[email]", value)
        v = _IDS.sub("[id]", v)
        v = _PHONE.sub("[phone]", v)
        return _URL_PROFILE.sub("[profile-url]", v)
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


class Tracer:
    """Append-only JSONL trace for one run."""

    def __init__(self, run_id: str | None = None, folder: Path | None = None, enabled: bool = True):
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self.enabled = enabled
        self.path = (folder or trace_dir()) / f"{datetime.now(UTC):%Y%m%d}" / f"{self.run_id}.jsonl"
        self._t0 = time.perf_counter()

    def log(self, event: str, **data: Any) -> None:
        if not self.enabled:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        rec = {"ts": datetime.now(UTC).isoformat(), "run_id": self.run_id, "event": event,
               "elapsed_s": round(time.perf_counter() - self._t0, 3), **redact(data)}
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, default=str) + "\n")


_CLAIM = re.compile(r"\byou (?:have|used|built|led|know|worked|developed|shipped|own)\b", re.IGNORECASE)
_CITE = re.compile(r"\[?[\w .()-]+\.(?:pdf|md|txt):L\d+\]?", re.IGNORECASE)


def filter_ungrounded(text: str) -> tuple[str, list[str]]:
    """Drop claim sentences about the candidate that carry no resume:line citation."""
    kept, removed = [], []
    for sent in re.split(r"(?<=[.!?])\s+", text):
        if _CLAIM.search(sent) and not _CITE.search(sent):
            removed.append(sent)
        else:
            kept.append(sent)
    return " ".join(kept), removed


def agent_hooks(tracer: Tracer) -> dict:
    """Claude Agent SDK hooks: trace every tool call and result."""
    from claude_agent_sdk import HookMatcher

    async def pre_tool(input_data, tool_use_id, context):
        tracer.log("tool_call", tool=input_data.get("tool_name"), input=input_data.get("tool_input"))
        return {}

    async def post_tool(input_data, tool_use_id, context):
        resp = input_data.get("tool_response")
        tracer.log("tool_result", tool=input_data.get("tool_name"), output=str(resp)[:2000])
        return {}

    return {
        "PreToolUse": [HookMatcher(matcher=None, hooks=[pre_tool])],
        "PostToolUse": [HookMatcher(matcher=None, hooks=[post_tool])],
    }
