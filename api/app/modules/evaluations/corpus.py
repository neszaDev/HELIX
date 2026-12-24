"""The eval corpus (the authored demo documents) as an in-memory exact-cosine index.

Built with the production extract → normalise → chunk → embed code, so chunking configs can be
compared without re-ingesting anyone's documents.
"""

from dataclasses import dataclass
from functools import cache, lru_cache

import numpy as np

from app.cli.seed import demo_document_files
from app.infrastructure.embeddings import embed_passages, embed_query
from app.modules.ingestion.chunk import chunk
from app.modules.ingestion.extract import Page, extract
from app.modules.ingestion.normalize import normalize


@dataclass(frozen=True, slots=True)
class Hit:
    filename: str
    page: int | None
    text: str
    score: float


def _pages() -> list[tuple[str, list[Page]]]:
    out = []
    for name, data in demo_document_files():
        mime = "application/pdf" if name.endswith(".pdf") else "text/plain"
        out.append((name, normalize(extract(data, mime))))
    return out


@cache
def corpus_pages() -> dict[tuple[str, int | None], str]:
    return {(name, p.number): p.text for name, pages in _pages() for p in pages}


class CorpusIndex:
    def __init__(
        self, size: int, overlap: int, documents: list[tuple[str, list[Page]]] | None = None
    ) -> None:
        """`documents` defaults to the demo corpus; the v2 benchmark passes its own."""
        self.chunks: list[tuple[str, int | None, str]] = []
        vectors: list[list[float]] = []
        for name, pages in _pages() if documents is None else documents:
            chunks = chunk(pages, size, overlap)
            self.chunks += [(name, c.page, c.text) for c in chunks]
            # One batch per document, like ingestion: batch padding shifts the quantised model's
            # output by ~1e-4, enough to swap near-tied ranks against the DB path.
            vectors += embed_passages([c.text for c in chunks])
        self.matrix = np.asarray(vectors, dtype=np.float32)

    def search(self, question: str, k: int) -> list[Hit]:
        scores = self.matrix @ np.asarray(embed_query(question), dtype=np.float32)
        top = np.argsort(-scores, kind="stable")[:k]
        hits = []
        for i in top:
            name, page, text = self.chunks[i]
            hits.append(Hit(name, page, text, float(scores[i])))
        return hits


@lru_cache(maxsize=4)  # one index per (size, overlap); admins can request any pair
def corpus_index(size: int, overlap: int) -> CorpusIndex:
    return CorpusIndex(size, overlap)
