import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import ValidationError

from app.core.deps import AdminUser, Db
from app.core.errors import ApiError
from app.core.ratelimit import hit
from app.modules.evaluations import service
from app.modules.evaluations.schemas import (
    EvalConfig,
    EvalCreate,
    EvalDetail,
    EvalPage,
    EvalResultOut,
    EvalRunOut,
)

router = APIRouter(prefix="/evaluations", tags=["evaluations"])
# Each run stores ~60 result rows; cap per org so a public demo cannot fill a free-tier DB.
EVAL_WINDOW = timedelta(hours=1)
EVAL_LIMIT = 20


def _config(request: Request, body: EvalCreate) -> EvalConfig:
    s = request.app.state.settings
    base = {
        "chunk_size": s.chunk_tokens,
        "overlap": s.chunk_overlap,
        "top_k": s.top_k,
        "threshold": s.similarity_threshold,
        "embedding_model": s.embedding_model,
    }
    overrides = body.config_overrides.model_dump(exclude_none=True) if body.config_overrides else {}
    try:
        return EvalConfig(**(base | overrides))
    except ValidationError as exc:
        raise ApiError(422, "validation_error", str(exc.errors()[0]["msg"])) from None


@router.post("", status_code=201)
async def create(body: EvalCreate, ctx: AdminUser, request: Request, db: Db) -> EvalRunOut:
    """Runs the retrieval suite synchronously (seconds) and returns the finished run (ADR-0008)."""
    config = _config(request, body)
    await hit(db, f"eval:{ctx.org_id}", EVAL_WINDOW, EVAL_LIMIT)
    run = await service.run_retrieval_eval(db, ctx.org_id, ctx.user_id, body.dataset, config)
    return EvalRunOut.model_validate(run, from_attributes=True)


@router.get("")
async def list_runs(
    ctx: AdminUser,
    db: Db,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> EvalPage:
    rows, next_cursor = await service.list_runs(db, ctx.org_id, cursor, limit)
    items = [EvalRunOut.model_validate(r, from_attributes=True) for r in rows]
    return EvalPage(items=items, next_cursor=next_cursor)


@router.get("/{run_id}")
async def detail(run_id: uuid.UUID, ctx: AdminUser, db: Db) -> EvalDetail:
    run = await service.get_run(db, ctx.org_id, run_id)
    rows = [
        EvalResultOut.model_validate(r, from_attributes=True)
        for r in await service.results(db, run.id)
    ]
    return EvalDetail(
        **EvalRunOut.model_validate(run, from_attributes=True).model_dump(),
        results=rows,
        baseline_delta=await service.baseline_delta(db, run),
    )


@router.post("/{run_id}/baseline")
async def mark_baseline(run_id: uuid.UUID, ctx: AdminUser, db: Db) -> EvalRunOut:
    if ctx.is_demo:  # the demo org is shared by every visitor; its baseline is seeded
        raise ApiError(403, "demo_restricted", "The demo baseline is read-only.")
    run = await service.get_run(db, ctx.org_id, run_id)
    if run.status != "COMPLETED":
        raise ApiError(409, "not_completed", "Only a completed run can be the baseline.")
    await service.set_baseline(db, run)
    return EvalRunOut.model_validate(run, from_attributes=True)
