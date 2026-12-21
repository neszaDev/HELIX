import re
import unicodedata
from collections import Counter

from app.modules.ingestion.extract import Page

_PAGE_NO = re.compile(r"^\s*(page\s+)?\d+(\s*(of|/)\s*\d+)?\s*$", re.IGNORECASE)
_HYPHEN_BREAK = re.compile(r"([a-z])-\n([a-z])")  # exam-/ple → example
_CODE_BREAK = re.compile(r"-\n(?=\S)")  # BRK-/2040 → BRK-2040: keep the hyphen, drop the break


def _edge_key(line: str) -> str:
    key = line.strip().lower()
    # Only footers that name a page vary by number ("Returns Policy - Page 3").
    return re.sub(r"\d+", "#", key) if "page" in key else key


def _edges(lines: list[str]) -> tuple[set[int], set[int]]:
    """(page-number lines, header/footer candidates): the outermost non-page-number line per end."""
    content = [i for i, line in enumerate(lines) if line.strip()]
    numbers: set[int] = set()
    candidates: set[int] = set()
    for ordered in (content, content[::-1]):
        for i in ordered[:2]:
            if _PAGE_NO.match(lines[i]):
                numbers.add(i)
            else:
                candidates.add(i)
                break
    return numbers, candidates


def normalize(pages: list[Page]) -> list[Page]:
    """NFKC, join hyphenated line breaks, and drop page numbers and repeated headers/footers.

    Only the first and last lines of PDF pages are ever removed; TXT keeps every line.
    """
    split = [unicodedata.normalize("NFKC", p.text).replace("\r\n", "\n").split("\n") for p in pages]
    repeated: set[str] = set()
    if len(pages) >= 3:
        per_page = [{_edge_key(lines[i]) for i in _edges(lines)[1]} for lines in split]
        counts = Counter(key for keys in per_page for key in keys)
        repeated = {key for key, n in counts.items() if n >= len(pages) / 2}
    out = []
    for page, lines in zip(pages, split, strict=True):
        drop: set[int] = set()
        if page.number is not None:
            numbers, candidates = _edges(lines)
            drop = numbers | {i for i in candidates if _edge_key(lines[i]) in repeated}
        kept = [line for i, line in enumerate(lines) if i not in drop]
        text = _CODE_BREAK.sub("-", _HYPHEN_BREAK.sub(r"\1\2", "\n".join(kept)))
        paragraphs = (re.sub(r"\s+", " ", para).strip() for para in re.split(r"\n\s*\n", text))
        out.append(Page(page.number, "\n\n".join(p for p in paragraphs if p)))
    return out
