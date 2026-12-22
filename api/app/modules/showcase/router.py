import uuid
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.core.deps import Db
from app.core.errors import ApiError
from app.core.sse import sse
from app.modules.conversations.service import spawn
from app.modules.showcase import service

router = APIRouter(prefix="/showcase", tags=["showcase"])


def _demo_only(request: Request) -> None:
    if not request.app.state.settings.demo_mode:
        raise ApiError(404, "not_found")


@router.get("/runs")
async def showcase_runs(request: Request, db: Db) -> dict[str, Any]:
    """Public in demo mode: recorded real runs of the demo org, newest first."""
    _demo_only(request)
    return {"items": await service.list_showcase(db)}


@router.get("/runs/{run_id}/stream", response_class=StreamingResponse)
async def replay(run_id: uuid.UUID, request: Request, db: Db) -> StreamingResponse:
    """Re-emits a recorded run as SSE, first `replay {recorded_at}`; never calls a model."""
    _demo_only(request)
    items = await service.recorded_events(db, run_id, request.app.state.settings)
    pace = getattr(request.app.state, "replay_pace", 1.0)
    _, queue = spawn(service.paced(items, pace))
    return sse(queue)
