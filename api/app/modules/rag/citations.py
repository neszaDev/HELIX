import re
import uuid
from dataclasses import dataclass

from app.modules.rag.context import citation_code
from app.modules.rag.retrieve import Retrieved

# [DOC-02 p.4], (DOC-2, p. 4), DOC-02 p4, doc-02 — with an optional leading space to remove.
_MARKER = re.compile(
    r"\s?[\[(]?\s*\bDOC-(\d{1,4})(?:\s*,?\s*p\.?\s*(\d{1,4}))?\s*[\])]?", re.IGNORECASE
)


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
        doc = f"DOC-{int(m.group(1)):02d}"
        page = int(m.group(2)) if m.group(2) else None
        hit = _match(doc, page, retrieved)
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

    return _MARKER.sub(replace, answer), list(citations.values()), dropped
