"""Skill vocabulary: canonical names and the spellings that count as a match.

Used by the offline extractor (to find skills in postings) and by the matcher
(to find evidence lines in resumes). Matching is case-insensitive and on word
boundaries, so "Go" does not match "Google".
"""

from __future__ import annotations

import re
from functools import cache

SKILLS: dict[str, list[str]] = {
    # Languages
    "Python": ["python"],
    "Java": ["java"],
    "C++": [r"c\+\+", "cpp"],
    "C#": ["c#"],
    "Go": [r"golang", r"\bgo\b(?=\s*(?:,|/|\)|lang|and|or|\.|$))"],
    "Rust": ["rust"],
    "JavaScript": ["javascript", r"\bjs\b"],
    "TypeScript": ["typescript", r"\bts\b(?![/-]?sci)"],
    "SQL": ["sql", "postgres", "postgresql", "mysql", "sqlite"],
    "R": [r"\br\b(?=\s*(?:,|/|\)|and|or|programming|language))"],
    "Scala": ["scala"],
    "Bash": ["bash", "shell scripting"],
    # ML / AI
    "Machine Learning": ["machine learning", r"\bml\b"],
    "Deep Learning": ["deep learning"],
    "PyTorch": ["pytorch", "torch"],
    "TensorFlow": ["tensorflow", "keras"],
    "JAX": [r"\bjax\b"],
    "scikit-learn": ["scikit-learn", "sklearn", "scikit learn"],
    "NLP": [r"\bnlp\b", "natural language processing"],
    "Computer Vision": ["computer vision", r"\bcv\b(?= models| model|,)", "opencv", r"\bocr\b"],
    "LLMs": [r"\bllms?\b", "large language models?", r"\bgpt", r"claude api", "foundation models?"],
    "RAG": [r"\brag\b", "retrieval[- ]augmented"],
    "Agents": [r"ai agents?", "agentic", "tool use", "multi-agent"],
    "Prompt Engineering": ["prompt engineering", "prompting"],
    "Evaluation": [r"\bevals?\b", "evaluation framework", "llm-as-judge", "benchmarking"],
    "Embeddings": ["embeddings?", "vector search", "faiss", "vector database", "pinecone"],
    "Fine-tuning": ["fine[- ]?tun(?:e|ing)", "lora", "rlhf"],
    "Hugging Face": ["hugging ?face"],
    "Statistics": ["statistics", "statistical"],
    "Data Analysis": ["data analysis", "pandas", "numpy"],
    "MLOps": ["mlops", "mlflow", "model deployment", "kubeflow"],
    # Systems / backend
    "Distributed Systems": ["distributed systems?"],
    "Backend": ["backend", "back-end", "server-side"],
    "REST APIs": [r"rest(?:ful)? apis?", r"\bapis?\b"],
    "Microservices": ["microservices?"],
    "Kafka": ["kafka"],
    "Spark": [r"\bspark\b", "pyspark"],
    "Airflow": ["airflow"],
    "Linux": ["linux", "unix"],
    "Git": [r"\bgit\b", "github"],
    "Docker": ["docker", "containers?"],
    "Kubernetes": ["kubernetes", r"\bk8s\b"],
    "AWS": [r"\baws\b", "amazon web services", r"\bs3\b", r"\bec2\b", "lambda", "sagemaker"],
    "GCP": [r"\bgcp\b", "google cloud", "bigquery", "vertex ai"],
    "Azure": ["azure"],
    "CI/CD": ["ci/cd", "continuous integration", "github actions", "jenkins"],
    "Terraform": ["terraform"],
    # Web / frontend
    "React": ["react", "react\\.js", "reactjs"],
    "Next.js": [r"next\.?js"],
    "Node.js": [r"node\.?js", r"\bnode\b"],
    "FastAPI": ["fastapi"],
    "Django": ["django"],
    "Flask": ["flask"],
    "Streamlit": ["streamlit"],
    "GraphQL": ["graphql"],
    "MongoDB": ["mongodb", "mongo"],
    "Redis": ["redis"],
    # Other
    "Testing": ["unit tests?", "pytest", "testing", "test-driven"],
    "System Design": ["system design"],
    "Data Structures & Algorithms": ["data structures", "algorithms"],
}


@cache
def _patterns() -> dict[str, re.Pattern[str]]:
    out = {}
    for canon, aliases in SKILLS.items():
        parts = []
        for a in aliases:
            # Aliases that already carry regex anchors are used as-is.
            if a.startswith(r"\b") or "(?" in a or "\\" in a:
                parts.append(a)
            else:
                parts.append(r"(?<![\w+#])" + a + r"(?![\w+#])")
        out[canon] = re.compile("|".join(parts), re.IGNORECASE)
    return out


def find_skills(text: str) -> list[str]:
    """Canonical skills mentioned in `text`, in vocabulary order."""
    return [canon for canon, pat in _patterns().items() if pat.search(text)]


def canonical(skill: str) -> str:
    """Map a free-text skill (e.g. from the LLM extractor) to a canonical name if known."""
    s = skill.strip()
    for canon, pat in _patterns().items():
        if canon.lower() == s.lower() or pat.fullmatch(s):
            return canon
    hits = find_skills(s)
    return hits[0] if len(hits) == 1 else s


def mentions(skill: str, text: str) -> bool:
    """True when `text` mentions `skill` (canonical or free text)."""
    canon = canonical(skill)
    pat = _patterns().get(canon)
    if pat is not None:
        return bool(pat.search(text))
    return re.search(r"(?<!\w)" + re.escape(skill) + r"(?!\w)", text, re.IGNORECASE) is not None
