"""Getting posting text in: plain text, a URL, or a PDF."""

from __future__ import annotations

import re
import urllib.request
from html.parser import HTMLParser
from pathlib import Path


class _TextExtractor(HTMLParser):
    _SKIP = {"script", "style", "noscript", "svg", "head"}
    _BLOCK = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "tr", "section", "ul", "ol"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip += 1
        elif tag in self._BLOCK:
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("- ")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip:
            self._skip -= 1
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _TextExtractor()
    p.feed(html)
    text = "".join(p.parts)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def fetch_posting(url: str, timeout: float = 20.0) -> str:
    """Fetch a posting page and return its readable text."""
    if not url.startswith(("http://", "https://")):
        raise ValueError("URL must start with http:// or https://")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (JobFit posting reader)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        html = resp.read().decode(charset, errors="replace")
    return html_to_text(html)


def read_posting(source: str) -> str:
    """Read a posting from a URL, a .pdf / .txt / .html file path, or return the text itself."""
    if source.startswith(("http://", "https://")):
        return fetch_posting(source)
    path = Path(source)
    if len(source) < 500 and path.exists():
        if path.suffix.lower() == ".pdf":
            from pypdf import PdfReader

            return "\n".join(pg.extract_text() or "" for pg in PdfReader(str(path)).pages)
        text = path.read_text(encoding="utf-8")
        return html_to_text(text) if path.suffix.lower() in (".html", ".htm") else text
    return source
