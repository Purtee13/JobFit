
from jobfit.config import ROOT, load_profile
from jobfit.hooks import filter_ungrounded, redact
from jobfit.matcher import ground, match_offline
from jobfit.resumes import load_library
from jobfit.schemas import Evidence, Requirements
from jobfit.skills import canonical, find_skills, mentions

LIB = ROOT / "data" / "sample_resumes"


def library():
    return load_library(LIB, load_profile(ROOT / "profile.example.yaml"))


def test_outdated_resume_is_flagged_and_skipped():
    docs = library()
    old = next(d for d in docs if d.name == "Resume_old_2025.md")
    assert old.outdated
    m = match_offline(Requirements(required_skills=["Python", "PyTorch"]), docs)
    assert "Resume_old_2025.md" in m.skipped_outdated
    assert all(r.resume != "Resume_old_2025.md" for r in m.ranked)


def test_ml_posting_picks_ml_resume():
    req = Requirements(required_skills=["Python", "PyTorch", "LLMs", "RAG"], preferred_skills=["Embeddings"])
    assert match_offline(req, library()).best.resume == "Resume_ml_ai.md"


def test_backend_posting_picks_backend_resume():
    req = Requirements(required_skills=["Go", "Kubernetes", "Distributed Systems", "Kafka"])
    assert match_offline(req, library()).best.resume == "Resume_swe_backend.md"


def test_gaps_listed():
    req = Requirements(required_skills=["Python", "Rust"])
    assert match_offline(req, library()).gaps == ["Rust"]


def test_evidence_is_always_grounded():
    docs = library()
    m = match_offline(Requirements(required_skills=["Python", "Docker", "React"]), docs)
    for r in m.ranked:
        kept, dropped = ground(r.evidence, docs)
        assert not dropped and len(kept) == len(r.evidence)


def test_grounding_drops_fabricated_claims():
    docs = library()
    fake = [Evidence(requirement="Rust", resume="Resume_ml_ai.md", line_id="L5", quote="Wrote a Rust compiler"),
            Evidence(requirement="X", resume="nope.pdf", line_id="L1", quote="anything")]
    kept, dropped = ground(fake, docs)
    assert kept == [] and len(dropped) == 2


def test_line_ids_are_stable():
    d = next(d for d in library() if d.name == "Resume_ml_ai.md")
    assert d.lines[0].id == "L1" and d.line("L1").text == "Alex Sample"


def test_skill_vocabulary():
    assert canonical("pytorch") == "PyTorch"
    assert mentions("Kubernetes", "deployed on k8s")
    assert not mentions("Go", "Google Cloud")
    assert "LLMs" in find_skills("experience with large language models")


def test_filter_ungrounded():
    text = "You have strong PyTorch skills [Resume_ml_ai.md:L9]. You used Rust at scale. Apply soon."
    kept, removed = filter_ungrounded(text)
    assert "Rust" not in kept and removed == ["You used Rust at scale."]


def test_redaction():
    s = redact({"x": "mail a.b@c.com or call (555) 010-2030, SSN 123-45-6789"})["x"]
    assert "@" not in s and "555" not in s and "6789" not in s


def test_gpa_precision_matching():
    from jobfit.resumes import gpa_matches

    assert gpa_matches("3.667", 3.667) and gpa_matches("3.67", 3.667) and gpa_matches("3.7", 3.667)
    assert not gpa_matches("3.6", 3.667) and not gpa_matches("3.65", 3.667)


def test_old_gpa_is_warned(tmp_path):
    (tmp_path / "Resume_x.md").write_text("Jane\nMS Computer Science, GPA: 3.60\nPython projects\n")
    (tmp_path / "Resume_y.md").write_text("Jane\nMS Computer Science, GPA: 3.67\nPython projects\n")
    p = load_profile(ROOT / "profile.example.yaml").model_copy(update={"gpa": {"ms": 3.667}})
    docs = {d.name: d for d in load_library(tmp_path, p)}
    assert docs["Resume_x.md"].warnings and "3.60" in docs["Resume_x.md"].warnings[0]
    assert docs["Resume_y.md"].warnings == []
    m = match_offline(Requirements(required_skills=["Python"]), list(docs.values()))
    assert any(r.warnings for r in m.ranked)
