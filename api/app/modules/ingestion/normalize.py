import re
import unicodedata
from collections import Counter

from app.modules.ingestion.extract import Page

_PAGE_NO = re.compile(r"^\s*(page\s+)?\d+(\s*(of|/)\s*\d+)?\s*$", re.IGNORECASE)
_HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)")


def _edge_key(line: str) -> str:
    return re.sub(r"\d+", "#", line.strip().lower())


def _edges(lines: list[str]) -> set[str]:
    content = [ln for ln in lines if ln.strip()]
    return {_edge_key(content[0]), _edge_key(content[-1])} if content else set()


def normalize(pages: list[Page]) -> list[Page]:
    """NFKC, de-hyphenate line breaks, drop page numbers and repeated headers/footers."""
    split = [unicodedata.normalize("NFKC", p.text).replace("\r\n", "\n").split("\n") for p in pages]
    repeated: set[str] = set()
    if len(pages) >= 3:
        counts = Counter(key for lines in split for key in _edges(lines))
        repeated = {key for key, n in counts.items() if n >= len(pages) / 2}
    out = []
    for page, lines in zip(pages, split, strict=True):
        edges = _edges(lines) & repeated
        kept = [ln for ln in lines if not _PAGE_NO.match(ln) and _edge_key(ln) not in edges]
        text = _HYPHEN_BREAK.sub(r"\1\2", "\n".join(kept))
        paragraphs = (re.sub(r"\s+", " ", para).strip() for para in re.split(r"\n\s*\n", text))
        out.append(Page(page.number, "\n\n".join(p for p in paragraphs if p)))
    return out
