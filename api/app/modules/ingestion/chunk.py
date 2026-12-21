import re
from dataclasses import dataclass

from app.infrastructure.embeddings import count_tokens, token_spans
from app.modules.ingestion.extract import Page

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True, slots=True)
class Chunk:
    index: int
    page: int | None
    text: str
    token_count: int


def _units(text: str, size: int) -> list[tuple[str, int]]:
    """Sentences with token counts; a sentence over `size` is hard-split on token offsets."""
    units = []
    for para in text.split("\n\n"):
        for sentence in _SENTENCE_END.split(para):
            if not sentence.strip():
                continue
            spans = token_spans(sentence)
            for i in range(0, len(spans), size):
                piece = spans[i : i + size]
                units.append((sentence[piece[0][0] : piece[-1][1]], len(piece)))
    return units


def chunk(pages: list[Page], size: int, overlap: int) -> list[Chunk]:
    """Greedy sentence windows of at most `size` tokens per page, carrying ≤ `overlap` tokens."""
    chunks: list[Chunk] = []

    def emit(window: list[tuple[str, int]], page: int | None) -> None:
        text = " ".join(t for t, _ in window).strip()
        if text:
            chunks.append(Chunk(len(chunks), page, text, count_tokens(text)))

    for page in pages:
        window: list[tuple[str, int]] = []
        used = 0
        for unit in _units(page.text, size):
            if window and used + unit[1] > size:
                emit(window, page.number)
                carry: list[tuple[str, int]] = []
                carried = 0
                for prev in reversed(window):
                    if carried + prev[1] > overlap:
                        break
                    carry.insert(0, prev)
                    carried += prev[1]
                window, used = (carry, carried) if carried + unit[1] <= size else ([], 0)
            window.append(unit)
            used += unit[1]
        emit(window, page.number)
    return chunks
