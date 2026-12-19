"""Resume library: load PDF / text / Markdown resumes with stable line ids.

Every non-empty line gets an id (L1, L2, ...) so any claim about the
candidate can cite `resume:line` and be checked mechanically.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from .schemas import Profile, ResumeDoc, ResumeLine
from .skills import find_skills

SUPPORTED = {".pdf", ".txt", ".md"}


def _pdf_text(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _clean(line: str) -> str:
    line = re.sub(r"^\s*(?:[-*•·◦▪]|#+)\s*", "", line)
    return re.sub(r"\s+", " ", line).strip()


def load_resume(path: Path, profile: Profile | None = None) -> ResumeDoc:
    raw = _pdf_text(path) if path.suffix.lower() == ".pdf" else path.read_text(encoding="utf-8")
    lines = [ResumeLine(id=f"L{i}", text=t) for i, t in enumerate((c for c in map(_clean, raw.splitlines()) if c), start=1)]
    st = path.stat()
    doc = ResumeDoc(name=path.name, size=st.st_size, modified=date.fromtimestamp(st.st_mtime), lines=lines)
    if profile:
        reasons = []
        if path.name in profile.resumes.outdated_files:
            reasons.append("listed as outdated in profile")
        low = doc.text.lower()
        for marker in profile.resumes.outdated_markers:
            if marker.lower() in low:
                reasons.append(f"contains outdated wording: {marker!r}")
        doc.outdated, doc.outdated_reasons = bool(reasons), reasons
        doc.warnings = gpa_warnings(doc, profile)
    doc.summary = summarize(doc)
    return doc


_GPA = re.compile(r"GPA\s*[:\-]?\s*([0-4]\.\d{1,3})(?!\s*/\s*(?:10|100))", re.IGNORECASE)


def gpa_matches(shown: str, actual: float) -> bool:
    """True when `shown` is `actual` written to the shown precision (3.667 may appear as 3.67 or 3.7)."""
    decimals = len(shown.split(".")[1])
    return round(actual, decimals) == float(shown)


def gpa_warnings(doc: ResumeDoc, profile: Profile) -> list[str]:
    """Flag any GPA on the resume that does not match a GPA in the profile."""
    if not profile.gpa:
        return []
    out = []
    for ln in doc.lines:
        for m in _GPA.finditer(ln.text):
            if not any(gpa_matches(m.group(1), g) for g in profile.gpa.values()):
                current = ", ".join(f"{k.upper()} {v}" for k, v in profile.gpa.items())
                out.append(f"GPA {m.group(1)} at {doc.name}:{ln.id} does not match your profile ({current}); update before sending")
    return out


def summarize(doc: ResumeDoc) -> str:
    """One-line profile of a resume: focus skills and GPA shown."""
    skills = find_skills(doc.text)[:8]
    gpa = re.search(r"GPA[:\s]*([0-4]\.\d+)", doc.text, re.IGNORECASE)
    parts = [", ".join(skills) or "no known skills found"]
    if gpa:
        parts.append(f"GPA {gpa.group(1)}")
    if doc.outdated:
        parts.append("OUTDATED")
    return " | ".join(parts)


def load_library(folder: str | Path, profile: Profile | None = None) -> list[ResumeDoc]:
    folder = Path(folder)
    if not folder.exists():
        return []
    docs = [load_resume(p, profile) for p in sorted(folder.iterdir()) if p.suffix.lower() in SUPPORTED and p.is_file()]
    return docs


def render_numbered(doc: ResumeDoc) -> str:
    """Resume text with line ids, the format the matcher model sees."""
    return "\n".join(f"[{ln.id}] {ln.text}" for ln in doc.lines)
