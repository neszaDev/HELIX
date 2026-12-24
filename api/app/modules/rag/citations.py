import re
import uuid
from dataclasses import dataclass
from functools import cache

from app.modules.rag.context import citation_code
from app.modules.rag.retrieve import Retrieved

_DASH = "[-\u2010\u2011\u2012\u2013\u2014]"
# "p.4", ", p 4", "page 4", "pp. 4-5" (a range cites its first page).
_PAGE = rf"\s*,?\s*(?:pp?\.?|pages?)\s*(\d+)(?:\s*{_DASH}\s*\d+)?"
_PAGE_ONLY = re.compile(rf"(?:{_PAGE})?\s*", re.IGNORECASE)
# Bracketed "[DOC-02 …]" / "(DOC-2, …)" takes everything up to the closing bracket, so text it
# cannot parse ("p.4 and p.5") drops the citation instead of leaving debris; bare "DOC-02 p4".
# Each with an optional leading space to remove.
_MARKER = re.compile(
    rf"\s?(?:[\[(]\s*DOC{_DASH}\s*(\d+)([^\[\]()\n]*)[\])]|\bDOC{_DASH}(\d+)((?:{_PAGE})?))",
    re.IGNORECASE,
)


@cache
def _tool_marker() -> re.Pattern[str]:
    """A registered tool name alone in square or round brackets, with an optional leading space.

    Built on first use: the tool registry imports modules that import this one's package.
    """
    from app.modules.tools.registry import REGISTRY

    names = "|".join(re.escape(n) for n in sorted(REGISTRY, key=len, reverse=True))
    return re.compile(rf"\s?[\[(]\s*(?:{names})\s*[\])]", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Citation:
    code: str  # "DOC-02 p.4" or "DOC-06"
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    page: int | None
    filename: str
    score: float


def _match(doc: str, page: int | None, retrieved: list[Retrieved]) -> Retrieved | None:
    same_doc = [r for r in retrieved if r.code == doc]
    if not same_doc:
        return None
    if page is None or all(r.page is None for r in same_doc):
        return max(same_doc, key=lambda r: r.score)  # no page given, or a TXT document
    return next((r for r in same_doc if r.page == page), None)


def validate_citations(answer: str, retrieved: list[Retrieved]) -> tuple[str, list[Citation], int]:
    """Keep citations of chunks retrieved for this answer, canonicalised; strip the rest."""
    citations: dict[uuid.UUID, Citation] = {}
    dropped = 0

    def replace(m: re.Match[str]) -> str:
        nonlocal dropped
        number, rest = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        parsed = _PAGE_ONLY.fullmatch(rest)
        hit = None
        if parsed and len(number) <= 4:
            page = int(parsed.group(1)) if parsed.group(1) else None
            hit = _match(f"DOC-{int(number):02d}", page, retrieved)
        if hit is None:
            dropped += 1
            return ""
        code = citation_code(hit.code, hit.page)
        citations.setdefault(
            hit.chunk_id,
            Citation(code, hit.chunk_id, hit.document_id, hit.page, hit.filename, hit.score),
        )
        lead = " " if m.group(0)[:1].isspace() else ""
        return f"{lead}[{code}]"

    text = _MARKER.sub(replace, answer)
    # Tool names are not sources: strip "[get_order_status]" after DOC handling, uncounted.
    text = _tool_marker().sub("", text)
    return text, list(citations.values()), dropped
