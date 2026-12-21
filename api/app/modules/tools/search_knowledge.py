import uuid
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.modules.rag.context import build_context
from app.modules.rag.retrieve import Retrieved, retrieve


@dataclass(frozen=True, slots=True)
class SearchResult:
    insufficient: bool  # no chunk cleared the similarity threshold
    items: list[Retrieved] = field(default_factory=list)
    context: str = ""


async def search_knowledge(
    db: AsyncSession, org_id: uuid.UUID, query: str, settings: Settings
) -> SearchResult:
    """The agent's knowledge tool: grounded only when a chunk scores ≥ SIMILARITY_THRESHOLD."""
    query = query.strip()
    if not query:
        return SearchResult(True)
    found = await retrieve(db, org_id, query, settings.top_k)
    kept = [r for r in found if r.score >= settings.similarity_threshold]
    return SearchResult(False, kept, build_context(kept)) if kept else SearchResult(True)
