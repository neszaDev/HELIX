import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

log = logging.getLogger("helix.schema")


async def check_embedding_dim(conn: AsyncConnection, expected: int) -> None:
    """Refuse to run when EMBEDDING_DIM differs from the migrated vector column."""
    dim = (
        await conn.execute(
            text(
                "select atttypmod from pg_attribute where attrelid = "
                "to_regclass('document_chunks') and attname = 'embedding'"
            )
        )
    ).scalar_one_or_none()
    if dim is None:
        log.warning("document_chunks.embedding not found; migrations not applied yet")
        return
    if dim != expected:
        raise RuntimeError(
            f"EMBEDDING_DIM={expected} but document_chunks.embedding is vector({dim}); "
            "migrate and re-embed before changing the embedding model"
        )
