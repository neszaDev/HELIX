"""Usage figures for the dashboard: one aggregate query and one bucketed series, scoped like the
runs list (admins: the org; employees: their own runs; demo visitors: their session)."""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import AuthContext
from app.modules.agent.models import AgentRun
from app.modules.agent.service import visible_runs
from app.modules.documents.models import Document
from app.modules.evaluations.models import EvaluationRun

Range = Literal["24h", "7d", "30d"]
TERMINAL = ("COMPLETED", "FAILED", "REJECTED", "CANCELLED")


def buckets(range_: Range, now: datetime) -> tuple[str, list[datetime]]:
    """(date_trunc unit, bucket starts as naive UTC, oldest first); the last bucket holds now."""
    now = now.astimezone(UTC).replace(tzinfo=None)
    if range_ == "24h":
        last = now.replace(minute=0, second=0, microsecond=0)
        return "hour", [last - timedelta(hours=i) for i in range(23, -1, -1)]
    days = 7 if range_ == "7d" else 30
    last = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return "day", [last - timedelta(days=i) for i in range(days - 1, -1, -1)]


async def overview(db: AsyncSession, ctx: AuthContext, range_: Range) -> dict[str, Any]:
    unit, starts = buckets(range_, datetime.now(UTC))
    since = starts[0].replace(tzinfo=UTC)
    where = [*visible_runs(ctx), AgentRun.started_at >= since]
    terminal = AgentRun.status.in_(TERMINAL)
    latency = AgentRun.latency_ms
    agg = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(AgentRun.status == "COMPLETED"),
                func.count().filter(terminal),
                func.count().filter(AgentRun.status == "FAILED"),
                func.coalesce(func.sum(AgentRun.input_tokens), 0),
                func.coalesce(func.sum(AgentRun.output_tokens), 0),
                func.percentile_cont(0.5).within_group(latency).filter(terminal),
                func.percentile_cont(0.95).within_group(latency).filter(terminal),
            ).where(*where)
        )
    ).one()
    runs, completed, ended, errors, tokens_in, tokens_out, p50, p95 = agg
    bucket = func.date_trunc(unit, func.timezone("UTC", AgentRun.started_at))
    rows = await db.execute(
        select(
            bucket,
            func.count(),
            func.count().filter(AgentRun.status == "FAILED"),
            func.coalesce(func.sum(AgentRun.input_tokens + AgentRun.output_tokens), 0),
            func.count().filter(AgentRun.status == "COMPLETED"),
        )
        .where(*where)
        .group_by(bucket)
    )
    by_start = {b: (n, e, t, c) for b, n, e, t, c in rows}
    pending = await db.scalar(
        select(func.count()).where(*visible_runs(ctx), AgentRun.status == "AWAITING_APPROVAL")
    )
    ready, processing, failed_docs = (
        await db.execute(
            select(
                func.count().filter(Document.status == "READY"),
                func.count().filter(Document.status.in_(("PENDING", "PROCESSING"))),
                func.count().filter(Document.status == "FAILED"),
            ).where(Document.organization_id == ctx.org_id)
        )
    ).one()
    recent = await db.execute(
        select(AgentRun).where(*visible_runs(ctx)).order_by(AgentRun.started_at.desc()).limit(5)
    )
    latest = None
    if ctx.role == "ADMIN":
        run = await db.scalar(
            select(EvaluationRun)
            .where(EvaluationRun.organization_id == ctx.org_id, EvaluationRun.status == "COMPLETED")
            .order_by(EvaluationRun.completed_at.desc())
            .limit(1)
        )
        if run is not None:
            summary = {k: v for k, v in (run.summary or {}).items() if k != "threshold_sweep"}
            latest = {
                "id": str(run.id),
                "dataset": run.dataset_name,
                "completed_at": run.completed_at.isoformat() if run.completed_at else None,
                "summary": summary,
            }
    return {
        "range": range_,
        "runs": runs,
        "success_rate": round(completed / ended, 4) if ended else None,
        "p50_latency_ms": round(p50) if p50 is not None else None,
        "p95_latency_ms": round(p95) if p95 is not None else None,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "errors": errors,
        "pending_approvals": pending or 0,
        "documents_ready": ready,
        "documents_processing": processing,
        "documents_failed": failed_docs,
        "latest_eval": latest,
        "series": [
            {
                "bucket": s.replace(tzinfo=UTC).isoformat(),
                "runs": by_start.get(s, (0, 0, 0, 0))[0],
                "errors": by_start.get(s, (0, 0, 0, 0))[1],
                "tokens": by_start.get(s, (0, 0, 0, 0))[2],
                "completed": by_start.get(s, (0, 0, 0, 0))[3],
            }
            for s in starts
        ],
        "recent_runs": [
            {
                "id": str(run.id),
                "run_code": f"RUN-{run.run_number:04d}",
                "status": run.status,
                "input": run.input,
                "started_at": run.started_at.isoformat(),
            }
            for run in recent.scalars()
        ],
    }
