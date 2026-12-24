import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import case, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.errors import ApiError
from app.core.pagination import decode_cursor, encode_cursor
from app.infrastructure.llm.factory import ModelSlot
from app.modules.auth.models import Organization
from app.modules.evaluations import suites
from app.modules.evaluations.models import EvaluationResult, EvaluationRun
from app.modules.evaluations.runner import DATASETS, evaluate, load_dataset
from app.modules.evaluations.schemas import EvalConfig

log = logging.getLogger("helix.evaluations")
STALE_AFTER = timedelta(minutes=10)
# The full suite paces its model calls (46 cases at --pace-s each), so it holds the slot for longer.
STALE_AFTER_FULL = timedelta(hours=2)
DELTA_KEYS = (
    "recall_at_k",
    "precision_at_k",
    "mrr",
    "context_recall",
    "context_precision",
    "negative_rejection",
    "positive_grounded",
    "faithfulness",
    "citation_correctness",
    "tool_selection_accuracy",
    "tool_execution_success",
    "approval_gate_compliance",
)


async def _claim(
    db: AsyncSession,
    org_id: uuid.UUID,
    user_id: uuid.UUID | None,
    name: str,
    version: str,
    config: dict[str, Any],
) -> EvaluationRun:
    """Claim the org's single eval slot: a RUNNING row, committed; 409 if one is running."""
    # The org row lock serialises the RUNNING check, so two clicks cannot start two runs.
    await db.execute(select(Organization.id).where(Organization.id == org_id).with_for_update())
    full = EvaluationRun.dataset_name.in_(("helix-full", "helix-agent"))
    stale = case((full, STALE_AFTER_FULL), else_=STALE_AFTER)
    await db.execute(
        update(EvaluationRun)
        .where(
            EvaluationRun.organization_id == org_id,
            EvaluationRun.status == "RUNNING",
            EvaluationRun.started_at < datetime.now(UTC) - stale,
        )
        .values(status="FAILED", completed_at=datetime.now(UTC))
    )
    running = select(EvaluationRun.id).where(
        EvaluationRun.organization_id == org_id, EvaluationRun.status == "RUNNING"
    )
    if await db.scalar(running) is not None:
        await db.rollback()
        raise ApiError(409, "evaluation_running", "An evaluation is already running.")
    run = EvaluationRun(
        organization_id=org_id,
        started_by=user_id,
        dataset_name=name,
        dataset_version=version,
        config=config,
        status="RUNNING",
    )
    db.add(run)
    await db.commit()
    return run


async def run_retrieval_eval(
    db: AsyncSession,
    org_id: uuid.UUID,
    user_id: uuid.UUID | None,
    dataset_name: str,
    config: EvalConfig,
) -> EvaluationRun:
    """Claim the org's single eval slot, score the dataset in-request, persist run and results."""
    dataset = load_dataset(dataset_name)
    run = await _claim(db, org_id, user_id, dataset.name, dataset.version, config.model_dump())
    try:
        summary, rows = await run_in_threadpool(evaluate, dataset, config.model_dump())
    except Exception as exc:
        log.warning("evaluation failed run=%s error=%s", run.id, type(exc).__name__)
        run.status, run.completed_at = "FAILED", datetime.now(UTC)
        await db.commit()
        return run
    db.add_all(EvaluationResult(evaluation_run_id=run.id, **row) for row in rows)
    run.status, run.summary, run.completed_at = "COMPLETED", summary, datetime.now(UTC)
    await db.commit()
    return run


async def get_run(db: AsyncSession, org_id: uuid.UUID, run_id: uuid.UUID) -> EvaluationRun:
    run = await db.scalar(
        select(EvaluationRun).where(
            EvaluationRun.id == run_id, EvaluationRun.organization_id == org_id
        )
    )
    if run is None:
        raise ApiError(404, "not_found", "Evaluation not found.")
    return run


async def results(db: AsyncSession, run_id: uuid.UUID) -> list[EvaluationResult]:
    stmt = select(EvaluationResult).where(EvaluationResult.evaluation_run_id == run_id)
    return list(await db.scalars(stmt.order_by(EvaluationResult.case_id)))


async def baseline_delta(db: AsyncSession, run: EvaluationRun) -> dict[str, Any] | None:
    base = await db.scalar(
        select(EvaluationRun).where(
            EvaluationRun.organization_id == run.organization_id,
            EvaluationRun.dataset_name == run.dataset_name,
            EvaluationRun.is_baseline.is_(True),
        )
    )
    if base is None or base.id == run.id or run.status != "COMPLETED":
        return None
    delta: dict[str, Any] = {"baseline_id": str(base.id)}
    for key in DELTA_KEYS:
        if key in run.summary and key in base.summary:
            delta[key] = round(run.summary[key] - base.summary[key], 4)
    return delta


async def list_runs(
    db: AsyncSession, org_id: uuid.UUID, cursor: str | None, limit: int
) -> tuple[list[EvaluationRun], str | None]:
    stmt = select(EvaluationRun).where(EvaluationRun.organization_id == org_id)
    if cursor:
        stmt = stmt.where(
            tuple_(EvaluationRun.started_at, EvaluationRun.id) < decode_cursor(cursor)
        )
    rows = list(
        await db.scalars(
            stmt.order_by(EvaluationRun.started_at.desc(), EvaluationRun.id.desc()).limit(limit + 1)
        )
    )
    more = len(rows) > limit
    rows = rows[:limit]
    return rows, encode_cursor(rows[-1].started_at, rows[-1].id) if more else None


async def set_baseline(db: AsyncSession, run: EvaluationRun) -> None:
    await db.execute(
        update(EvaluationRun)
        .where(
            EvaluationRun.organization_id == run.organization_id,
            EvaluationRun.dataset_name == run.dataset_name,
        )
        .values(is_baseline=False)
    )
    run.is_baseline = True
    await db.commit()


async def _judge_cache(db: AsyncSession, org_id: uuid.UUID) -> suites.JudgeCache:
    """Earlier verdicts by judge_key (suites.judge_key: version, case, judge model, max_tokens and
    the exact judge messages). Rows from before the key have none and are never reused."""
    rows = await db.execute(
        select(EvaluationResult.metrics, EvaluationResult.details)
        .join(EvaluationRun, EvaluationRun.id == EvaluationResult.evaluation_run_id)
        .where(
            EvaluationRun.organization_id == org_id,
            EvaluationResult.category == "answer",
            EvaluationResult.details.has_key("judge_key"),
        )
        .order_by(EvaluationRun.started_at, EvaluationResult.id)  # newest verdict wins
    )
    return {
        details["judge_key"]: (
            metrics["faithfulness"],
            details.get("judge_rationale", ""),
            details.get("judge_model", ""),
        )
        for metrics, details in rows
        if "faithfulness" in metrics and "judge_key" in details
    }


async def run_full_eval(
    db: AsyncSession,
    maker: async_sessionmaker[AsyncSession],
    settings: Settings,
    slots: list[ModelSlot],
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    pace_s: float = 0,
    limit: int | None = None,
    agent_only: bool = False,
) -> EvaluationRun:
    """Retrieval, answer and agent suites as one `helix-full` run with every metric (AC10).

    `agent_only` runs just the agent cases as `helix-agent`, so they fit one day's free quota.
    `limit` keeps the first N answer and agent cases (tests only).
    """
    retrieval = load_dataset("helix-core")
    answer = [] if agent_only else suites.load_cases(suites.ANSWER)
    agent = suites.load_cases(suites.AGENT)
    if limit is not None:
        answer, agent = answer[:limit], agent[:limit]
    files = (suites.AGENT,) if agent_only else (DATASETS["helix-core"], suites.ANSWER, suites.AGENT)
    version = "1-" + hashlib.sha256(b"".join(p.read_bytes() for p in files)).hexdigest()[:8]
    base = EvalConfig(
        chunk_size=settings.chunk_tokens,
        overlap=settings.chunk_overlap,
        top_k=settings.top_k,
        threshold=settings.similarity_threshold,
        embedding_model=settings.embedding_model,
    ).model_dump()
    llm = ",".join(f"{s.provider}/{s.model}" for s in slots)
    run = await _claim(
        db,
        org_id,
        user_id,
        "helix-agent" if agent_only else "helix-full",
        version,
        base | {"llm": llm, "judge": llm},
    )
    cache = await _judge_cache(db, org_id)
    await db.commit()  # no transaction left open while the suite runs
    try:
        summary, rows = (
            ({}, []) if agent_only else await run_in_threadpool(evaluate, retrieval, base)
        )
        suite_summary, suite_rows = await suites.run_suites(
            maker, settings, slots, org_id, user_id, answer, agent, cache, pace_s
        )
    except Exception as exc:
        log.warning("evaluation failed run=%s error=%s", run.id, type(exc).__name__)
        run.status, run.completed_at = "FAILED", datetime.now(UTC)
        await db.commit()
        return run
    db.add_all(EvaluationResult(evaluation_run_id=run.id, **row) for row in rows + suite_rows)
    run.summary = summary | suite_summary
    run.status = "FAILED" if suite_summary["stopped"] else "COMPLETED"
    run.completed_at = datetime.now(UTC)
    await db.commit()
    return run
