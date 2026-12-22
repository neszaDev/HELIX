"""Read-only state for the UI: the caller's run quota and, for admins, the AI configuration.

Names of configured providers and models only: no key, secret or URL credential is ever returned.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Request
from sqlalchemy import exists, select

from app.core.deps import AdminUser, CurrentUser, Db
from app.core.ratelimit import peek
from app.infrastructure.llm.breaker import LlmBreaker
from app.infrastructure.llm.guarded import any_slot_available
from app.modules.agent.models import AgentRun
from app.modules.conversations.service import limit_key, llm_slots

router = APIRouter(tags=["settings"])


@router.get("/quota")
async def quota(ctx: CurrentUser, db: Db, request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    limit = settings.demo_quota_runs_per_day if ctx.is_demo else settings.quota_runs_per_day
    used = await peek(db, f"{limit_key(ctx)}:runs:day", timedelta(days=1))
    models_up = await any_slot_available(db, llm_slots(request.app.state))
    replay = bool(await db.scalar(select(exists().where(AgentRun.is_showcase.is_(True)))))
    return {
        "runs_used": used,
        "runs_limit": limit,
        "live": used < limit and models_up,
        "replay_available": replay,
    }


@router.get("/settings/ai")
async def ai_settings(ctx: AdminUser, db: Db, request: Request) -> dict[str, Any]:
    s = request.app.state.settings
    rows = await db.execute(
        select(LlmBreaker.provider, LlmBreaker.model, LlmBreaker.open_until).where(
            LlmBreaker.open_until > datetime.now(UTC)
        )
    )
    tripped = {(p, m): until for p, m, until in rows}
    providers = []
    for slot in llm_slots(request.app.state):
        until = tripped.get((slot.provider, slot.model))
        providers.append(
            {
                "name": f"{slot.provider}/{slot.model}",
                "configured": True,
                "healthy": until is None,
                "circuit": "closed" if until is None else "open",
                "quota_state": "ok" if until is None else "rate_limited",
                "open_until": until.isoformat() if until else None,
            }
        )
    return {
        "active_provider": s.llm_provider,
        "providers": providers,
        "embedding_model": s.embedding_model,
        "embedding_dim": s.embedding_dim,
        "retrieval": {
            "top_k": s.top_k,
            "threshold": s.similarity_threshold,
            "chunk_size": s.chunk_tokens,
            "overlap": s.chunk_overlap,
        },
        "limits": {
            "max_iterations": s.agent_max_iterations,
            "max_tokens_per_run": s.agent_max_tokens_per_run,
            "runs_per_day": s.quota_runs_per_day,
            "demo_runs_per_day": s.demo_quota_runs_per_day,
            "global_llm_calls_per_day": s.global_llm_calls_per_day,
        },
    }
