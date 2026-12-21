import uuid
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.modules.rag.context import build_context, citation_code
from app.modules.rag.retrieve import Retrieved, retrieve
from app.modules.tools.base import Tool, ToolContext, ToolOutcome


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


class SearchKnowledgeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=3, max_length=500, description="What to look up in the policies")


async def _run(ctx: ToolContext, args: SearchKnowledgeArgs) -> ToolOutcome:
    found = await search_knowledge(ctx.db, ctx.auth.org_id, args.query, ctx.settings)
    sources = [
        {
            "n": i,
            "code": citation_code(r.code, r.page),
            "filename": r.filename,
            "page": r.page,
            "score": round(r.score, 3),
        }
        for i, r in enumerate(found.items, start=1)
    ]
    result = {"insufficient": found.insufficient, "sources": sources, "context": found.context}
    return ToolOutcome(result, found.items)


TOOL = Tool(
    name="search_knowledge",
    description=(
        "Search the organisation's policy documents. Returns numbered sources with citation "
        "codes like DOC-04 p.3. insufficient=true means the knowledge base has no answer."
    ),
    args_model=SearchKnowledgeArgs,
    cls="read",
    run=_run,
)
