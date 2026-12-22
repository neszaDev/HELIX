from typing import Any

from fastapi import APIRouter

from app.core.deps import CurrentUser, Db
from app.modules.metrics.service import Range, overview

router = APIRouter(prefix="/metrics", tags=["metrics"])


@router.get("/overview")
async def metrics_overview(ctx: CurrentUser, db: Db, range: Range = "7d") -> dict[str, Any]:
    return await overview(db, ctx, range)
