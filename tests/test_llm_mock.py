"""LLM code paths against a mocked HTTP transport (no API key, no network)."""

import json

import anthropic
import httpx2
import pytest

import jobfit.extractor as extractor_mod
import jobfit.matcher as matcher_mod
from jobfit.config import ROOT, load_profile
from jobfit.resumes import load_library
from jobfit.schemas import Requirements, RunStats


def fake_client(reply_json: str, sent: list):
    def handler(req):
        body = json.loads(req.content)
        sent.append(body)
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": body["model"],
            "content": [{"type": "text", "text": reply_json}], "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 500,
                      "cache_creation_input_tokens": 0},
        })

    return anthropic.Anthropic(api_key="test", http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))


def test_extractor_sends_cached_structured_request(monkeypatch):
    sent: list = []
    reply = Requirements(sponsorship="never", sponsorship_quote="No sponsorship.", required_skills=["pytorch"])
    client = fake_client(reply.model_dump_json(), sent)
    monkeypatch.setattr(extractor_mod, "client", lambda: client)
    stats = RunStats()
    req = extractor_mod.extract("No sponsorship.", stats)
    assert req.sponsorship == "never" and req.required_skills == ["PyTorch"]
    body = sent[0]
    assert body["model"] == "claude-haiku-5-5"
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert stats.cache_read_tokens == 500 and stats.cost_usd > 0

    from jobfit import budget

    assert budget.spent() == pytest.approx(stats.cost_usd)  # every call lands in the ledger


def _count_limits(schema) -> tuple[int, int]:
    """(optional fields, nullable/union fields) anywhere in a JSON schema."""
    optional = unions = 0
    if isinstance(schema, dict):
        props = schema.get("properties")
        if isinstance(props, dict):
            optional += len(set(props) - set(schema.get("required", [])))
        unions += "anyOf" in schema or isinstance(schema.get("type"), list)
    children = schema.values() if isinstance(schema, dict) else schema if isinstance(schema, list) else []
    for child in children:
        o, u = _count_limits(child)
        optional, unions = optional + o, unions + u
    return optional, unions


def test_extractor_schema_fits_api_limits():
    # The API rejects schemas with more than 24 optional or 16 union-typed fields.
    optional, unions = _count_limits(anthropic.transform_schema(extractor_mod.ExtractedRequirements))
    assert optional <= 24 and unions <= 16


def test_extractor_blank_strings_become_none(monkeypatch):
    reply = Requirements(company="", sponsorship_quote=" ", title="Engineer").model_dump()
    reply["grad_window"] = {"start": "2026-05", "end": ""}
    client = fake_client(json.dumps(reply), [])
    monkeypatch.setattr(extractor_mod, "client", lambda: client)
    req = extractor_mod.extract("x")
    assert type(req) is Requirements
    assert req.company is None and req.sponsorship_quote is None and req.title == "Engineer"
    assert req.grad_window.start == "2026-05" and req.grad_window.end is None


def test_llm_matcher_grounding_drops_fabrication(monkeypatch):
    profile = load_profile(ROOT / "profile.example.yaml")
    docs = load_library(ROOT / "data" / "sample_resumes", profile)
    ml = next(d for d in docs if d.name == "Resume_ml_ai.md")
    real = next(ln for ln in ml.lines if "RAG system" in ln.text)
    reply = {"ranked": [{
        "resume": "Resume_ml_ai.md", "score": 91, "rationale": "Strong RAG work.",
        "evidence": [
            {"requirement": "RAG", "resume": "Resume_ml_ai.md", "line_id": real.id, "quote": "Built a RAG system"},
            {"requirement": "Rust", "resume": "Resume_ml_ai.md", "line_id": real.id, "quote": "Wrote Rust services"},
        ]}]}
    sent: list = []
    monkeypatch.setattr(matcher_mod, "client", lambda: fake_client(json.dumps(reply), sent))
    req = Requirements(required_skills=["RAG", "Rust"])
    m = matcher_mod.match_llm(req, docs, stats=RunStats())
    assert m.best.resume == "Resume_ml_ai.md" and m.best.required_covered == ["RAG"]
    assert len(m.dropped_claims) == 1 and "Rust" in m.dropped_claims[0]
    # The resume library sits in the cached system prefix.
    assert sent[0]["system"][-1]["cache_control"] == {"type": "ephemeral"}


def test_refusal_raises(monkeypatch):
    def handler(req):
        return httpx2.Response(200, json={
            "id": "m", "type": "message", "role": "assistant", "model": "claude-haiku-5-5", "content": [],
            "stop_reason": "refusal", "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 0}})

    client = anthropic.Anthropic(api_key="t", http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    monkeypatch.setattr(extractor_mod, "client", lambda: client)
    with pytest.raises(RuntimeError):
        extractor_mod.extract("x")


def test_agent_tools_build():
    from jobfit.agent import build_server

    server, profile, docs = build_server({"stats": RunStats()})
    assert server["type"] == "sdk" and docs
