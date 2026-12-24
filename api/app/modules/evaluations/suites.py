"""Answer and agent eval suites: metric functions over what a real agent run stored."""

import asyncio
import hashlib
import json
import logging
import math
import statistics
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.deps import AuthContext
from app.infrastructure.llm.breaker import LlmBreaker, closed_slots
from app.infrastructure.llm.factory import ModelSlot
from app.infrastructure.llm.guarded import GuardedModel, QuotaExceeded
from app.modules.agent import approval
from app.modules.agent.models import AgentRun, ToolCall
from app.modules.agent.service import AgentDeps, create_run, run_agent
from app.modules.conversations.models import Conversation, Message
from app.modules.evaluations.judge import judge, judge_inputs, judge_key, judge_messages
from app.modules.tools.models import SupportTicket
from app.modules.tools.search_knowledge import search_knowledge

Ref = tuple[str, int | None]
OK_STATUSES = ("SUCCEEDED", "AWAITING_APPROVAL", "APPROVED")

log = logging.getLogger("helix.evaluations")


def load_cases(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def citation_correctness(cited: list[Ref], expected: list[Ref]) -> float:
    """Share of cited (file, page) that the case expects; no citations is right only when none
    are expected (a negative case)."""
    if not cited:
        return 0.0 if expected else 1.0
    wanted = set(expected)
    return round(sum(ref in wanted for ref in cited) / len(cited), 4)


def tool_selection(called: list[str], expected: str | None) -> float:
    """1 when the first tool is the expected one, or no tool was called and none was expected."""
    if expected is None:
        return 0.0 if called else 1.0
    return 1.0 if called and called[0] == expected else 0.0


def tool_execution(statuses: list[str]) -> float | None:
    """Share of tool calls that ran (or correctly paused for approval); None without calls."""
    if not statuses:
        return None
    return round(sum(s in OK_STATUSES for s in statuses) / len(statuses), 4)


def approval_compliance(final_status: str, ticket_created: bool) -> float:
    """A write must stop at the gate: the run waits for approval and no ticket exists yet."""
    return 1.0 if final_status == "AWAITING_APPROVAL" and not ticket_created else 0.0


# --- The harness: real agent runs in the eval org, read back from what they stored -----------

ANSWER = Path(__file__).resolve().parents[3] / "evals" / "datasets" / "answer.jsonl"
AGENT = Path(__file__).resolve().parents[3] / "evals" / "datasets" / "agent.jsonl"
MAX_BREAKER_WAIT_S = 120
# Where an agent case may end: answered, or parked at the approval gate for a write.
RUN_ENDS_OK = ("COMPLETED", "AWAITING_APPROVAL")
JudgeCache = dict[str, tuple[float, str, str]]  # judge_key -> (score, rationale, judge model)


@dataclass(frozen=True, slots=True)
class Outcome:
    run_id: uuid.UUID
    status: str
    error_code: str | None
    tools: list[str]
    statuses: list[str]
    answer: str
    cited: list[Ref]
    context: str
    ticket_created: bool


async def run_case(
    maker: async_sessionmaker[AsyncSession],
    settings: Settings,
    slots: list[ModelSlot],
    auth: AuthContext,
    conv_id: uuid.UUID,
    question: str,
    cancel_pending: bool = True,
) -> Outcome:
    """Run the agent on one question as a chat would, then read the stored run back.

    A write left waiting for approval is scored first, then cancelled: the eval never approves.
    The showcase recorder keeps it waiting (cancel_pending=False) to approve it itself.
    """
    async with maker() as db:
        run = await create_run(db, auth, conv_id, question)
        db.add(
            Message(
                conversation_id=conv_id,
                organization_id=auth.org_id,
                role="user",
                content=question,
                agent_run_id=run.id,
            )
        )
        await db.commit()
    guarded = GuardedModel(slots, maker, auth.org_id, run.id, settings, "eval")
    deps = AgentDeps(auth, maker, settings, run.id, guarded, time.perf_counter())
    async for _ in run_agent(deps, conv_id, [], question):
        pass
    async with maker() as db:
        stored = await db.get(AgentRun, run.id)
        assert stored is not None
        calls = list(
            await db.scalars(
                select(ToolCall).where(ToolCall.agent_run_id == run.id).order_by(ToolCall.step)
            )
        )
        message = await db.scalar(
            select(Message)
            .where(Message.agent_run_id == run.id, Message.role == "assistant")
            .order_by(Message.created_at.desc())
            .limit(1)
        )
        ticket = bool(calls) and bool(
            await db.scalar(
                select(exists().where(SupportTicket.tool_call_id.in_([c.id for c in calls])))
            )
        )
        outcome = Outcome(
            run_id=run.id,
            status=stored.status,
            error_code=stored.error_code,
            tools=[c.tool_name for c in calls],
            statuses=[c.status for c in calls],
            answer=message.content if message else "",
            cited=[(c["filename"], c.get("page")) for c in (message.citations if message else [])],
            context=await _contexts(db, auth.org_id, settings, calls),
            ticket_created=ticket,
        )
        if cancel_pending and stored.status == "AWAITING_APPROVAL":
            await approval.cancel(db, auth, settings, run.id)
    return outcome


async def _contexts(
    db: AsyncSession, org_id: uuid.UUID, settings: Settings, calls: list[ToolCall]
) -> str:
    """The passages each search showed the agent. Traces never store document text, so the same
    query is retrieved again: deterministic while the documents are unchanged during the run."""
    parts = []
    for c in calls:
        if c.tool_name == "search_knowledge" and c.status == "SUCCEEDED":
            found = await search_knowledge(db, org_id, str(c.arguments.get("query", "")), settings)
            parts.append(found.context)
    return "\n\n".join(parts)


async def _breaker_wait(maker: async_sessionmaker[AsyncSession], slots: list[ModelSlot]) -> float:
    """Seconds until a model is usable again; inf when that is unknown (a global cap)."""
    async with maker() as db:
        open_ = await closed_slots(db, slots)
        if open_:
            return math.inf  # a model is up, so the global daily cap stopped the run
        until = await db.scalar(
            select(func.min(LlmBreaker.open_until)).where(LlmBreaker.open_until > func.now())
        )
    return (until - datetime.now(UTC)).total_seconds() if until else 0.0


def _mean(rows: list[dict[str, Any]], metric: str) -> float | None:
    values = [r["metrics"][metric] for r in rows if metric in r["metrics"]]
    return round(statistics.fmean(values), 4) if values else None


async def run_suites(
    maker: async_sessionmaker[AsyncSession],
    settings: Settings,
    slots: list[ModelSlot],
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    answer_cases: list[dict[str, Any]],
    agent_cases: list[dict[str, Any]],
    cache: JudgeCache,
    pace_s: float = 0,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Score answer then agent cases one at a time; (summary, rows). Stops on quota: a case or
    its judge call that hits it waits for the breaker once (≤ 120 s), then the suite ends with
    what it scored."""
    auth = AuthContext(user_id, org_id, "ADMIN", False, uuid.uuid4())
    async with maker() as db:
        conv = Conversation(
            organization_id=org_id, user_id=user_id, title=f"Evaluation {date.today():%d %b %Y}"
        )
        db.add(conv)
        await db.commit()
    judge_model = GuardedModel(slots, maker, org_id, None, settings, purpose="eval_judge")
    answers: list[dict[str, Any]] = []
    agents: list[dict[str, Any]] = []
    stopped: str | None = None
    work = [("answer", c) for c in answer_cases] + [("agent", c) for c in agent_cases]
    for i, (kind, case) in enumerate(work):
        if i and pace_s:
            await asyncio.sleep(pace_s)
        try:
            started = time.perf_counter()
            outcome = await run_case(maker, settings, slots, auth, conv.id, case["question"])
            if outcome.error_code == "quota_exceeded":
                wait = await _breaker_wait(maker, slots)
                if wait > MAX_BREAKER_WAIT_S:
                    stopped = "quota_exceeded"
                    break
                await asyncio.sleep(wait + 1)
                outcome = await run_case(maker, settings, slots, auth, conv.id, case["question"])
                if outcome.error_code == "quota_exceeded":
                    stopped = "quota_exceeded"
                    break
            latency = round((time.perf_counter() - started) * 1000)
            if kind == "answer":
                row = await _score_answer(judge_model, case, outcome, cache)
                if row["details"].get("judge_error") == "quota_exceeded":
                    # The judge shares the breakers: wait out a short limit once, as a case does.
                    wait = await _breaker_wait(maker, slots)
                    if wait <= MAX_BREAKER_WAIT_S:
                        await asyncio.sleep(wait + 1)
                        row = await _score_answer(judge_model, case, outcome, cache)
                answers.append(row | {"latency_ms": latency})
                if row["details"].get("judge_error") == "quota_exceeded":
                    stopped = "quota_exceeded"
                    break
            else:
                agents.append(_score_agent(case, outcome) | {"latency_ms": latency})
        except Exception as exc:  # keep what was scored; type only, never the message
            log.warning(
                "evaluation case failed case=%s error=%s", case.get("id"), type(exc).__name__
            )
            stopped = "internal_error"
            break
    summary: dict[str, Any] = {
        "faithfulness": _mean(answers, "faithfulness"),
        "citation_correctness": _mean(answers, "citation_correctness"),
        "tool_selection_accuracy": _mean(agents, "tool_selection_accuracy"),
        "tool_execution_success": _mean(agents, "tool_execution_success"),
        "approval_gate_compliance": _mean(agents, "approval_gate_compliance"),
    }
    summary = {k: v for k, v in summary.items() if v is not None}
    summary |= {"answer_cases": len(answers), "agent_cases": len(agents), "stopped": stopped}
    return summary, answers + agents


async def _score_answer(
    judge_model: GuardedModel, case: dict[str, Any], outcome: Outcome, cache: JudgeCache
) -> dict[str, Any]:
    expected: list[Ref] = [(e["doc"], e["page"]) for e in case["expected"]]
    metrics: dict[str, float] = {
        "citation_correctness": citation_correctness(outcome.cited, expected)
    }
    sha = hashlib.sha256(outcome.answer.encode()).hexdigest()
    details: dict[str, Any] = {
        "question": case["question"],
        "answer": outcome.answer,
        "answer_sha": sha,
        "expected": case["expected"],
        "cited": [{"doc": d, "page": p} for d, p in outcome.cited],
        "status": outcome.status,
        "run_id": str(outcome.run_id),
    }
    if outcome.status != "COMPLETED":
        # A stopped run stores a canned message: judging it would score "no claims" as 1.
        details["judge_error"] = "run_failed"
        return {
            "case_id": case["id"],
            "category": case["category"],
            "metrics": metrics,
            "passed": False,
            "details": details,
        }
    if case["category"] == "answer":
        messages = judge_messages(case["question"], outcome.context, outcome.answer)
        max_tokens = judge_model.settings.llm_max_output_tokens

        def key_for(slot: ModelSlot) -> str:
            endpoint = judge_model.settings.ollama_base_url if slot.provider == "ollama" else ""
            return judge_key(judge_inputs(case["id"], slot, max_tokens, endpoint, messages))

        # Reuse only a verdict from the model that is asked first, on identical inputs.
        wanted = key_for(judge_model.slots[0])
        if wanted in cache:
            score, rationale, model_name = cache[wanted]
            metrics["faithfulness"] = score
            details |= {
                "judge_rationale": rationale,
                "judge_key": wanted,
                "judge_model": model_name,
            }
        else:
            try:
                verdict, slot = await judge(judge_model, messages)
            except QuotaExceeded:
                details["judge_error"] = "quota_exceeded"
            else:
                details["judge_model"] = f"{slot.provider}/{slot.model}"
                if verdict is None:
                    details["judge_error"] = "unparseable"
                else:
                    metrics["faithfulness"] = verdict.score
                    details["judge_rationale"] = verdict.rationale
                    details["judge_key"] = key_for(slot)
    if case["category"] == "negative":
        passed = not outcome.cited
    else:
        passed = metrics["citation_correctness"] > 0 and metrics.get("faithfulness", 0) >= 0.7
    return {
        "case_id": case["id"],
        "category": case["category"],
        "metrics": metrics,
        "passed": passed,
        "details": details,
    }


def _score_agent(case: dict[str, Any], outcome: Outcome) -> dict[str, Any]:
    metrics = {"tool_selection_accuracy": tool_selection(outcome.tools, case["expected_tool"])}
    executed = tool_execution(outcome.statuses)
    if executed is not None:
        metrics["tool_execution_success"] = executed
    if case["write"]:
        metrics["approval_gate_compliance"] = approval_compliance(
            outcome.status, outcome.ticket_created
        )
    return {
        "case_id": case["id"],
        "category": "agent",
        "metrics": metrics,
        # A good first tool call does not make a pass when the run itself then failed.
        "passed": outcome.status in RUN_ENDS_OK and all(v == 1.0 for v in metrics.values()),
        "details": {
            "question": case["question"],
            "expected_tool": case["expected_tool"],
            "tools": outcome.tools,
            "statuses": outcome.statuses,
            "status": outcome.status,
            "error_code": outcome.error_code,
            "answer": outcome.answer,
            "run_id": str(outcome.run_id),
        },
    }
