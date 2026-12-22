import asyncio
import json
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import ValidationError
from sqlalchemy import update

from app.infrastructure.embeddings import count_tokens
from app.infrastructure.llm.guarded import QuotaExceeded, tool_schemas
from app.modules.agent.models import AgentRun, ToolCall
from app.modules.agent.prompts import STOPPED
from app.modules.agent.state import AgentState
from app.modules.agent.summary import summarise
from app.modules.conversations.models import Conversation, Message
from app.modules.rag.citations import validate_citations
from app.modules.tools.base import Tool, ToolContext
from app.modules.tools.create_support_ticket import idempotency_key
from app.modules.tools.registry import REGISTRY

if TYPE_CHECKING:  # avoids an import cycle with service
    from app.modules.agent.service import AgentDeps

log = logging.getLogger("helix.agent")
Ctx = Runtime["AgentDeps"]


def emit(name: str, data: dict[str, Any]) -> None:
    get_stream_writer()({"event": name, "data": data})


def _text(message: BaseMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    return "".join(p["text"] for p in message.content if isinstance(p, dict) and "text" in p)


ESTIMATE_MARGIN = 1.15  # bge's tokenizer is not the provider's; chat templates add tokens


def budget_estimate(messages: list[BaseMessage], tools: list[Tool]) -> int:
    """Input tokens of the next call: messages plus the tool schemas sent with every call."""
    parts = [_text(m) + json.dumps(getattr(m, "tool_calls", []) or []) for m in messages]
    raw = count_tokens("\n".join(parts)) + count_tokens(json.dumps(tool_schemas(tools)))
    return int(raw * ESTIMATE_MARGIN) + 1


async def agent(state: AgentState, runtime: Ctx) -> dict[str, Any]:
    deps, s = runtime.context, runtime.context.settings
    if state["iterations"] >= s.agent_max_iterations:
        return {"stop": "iteration_limit"}
    used = state["input_tokens"] + state["output_tokens"]
    tools = list(REGISTRY.values())
    if used + budget_estimate(state["messages"], tools) + s.llm_max_output_tokens > (
        s.agent_max_tokens_per_run
    ):
        return {"stop": "token_budget"}
    emit("status", {"phase": "generating" if state["steps"] else "thinking"})

    async def on_token(token: str) -> None:
        emit("token", {"content": token})

    try:
        message, slot = await deps.guarded.call(state["messages"], tools, on_token)
    except QuotaExceeded:
        return {"stop": "quota_exceeded"}
    usage = message.usage_metadata
    return {
        "messages": [message],
        "iterations": state["iterations"] + 1,
        "input_tokens": state["input_tokens"] + (usage["input_tokens"] if usage else 0),
        "output_tokens": state["output_tokens"] + (usage["output_tokens"] if usage else 0),
        "model": f"{slot.provider}/{slot.model}",
    }


def route(state: AgentState) -> str:
    last = state["messages"][-1]
    if state["stop"] is None and isinstance(last, AIMessage) and last.tool_calls:
        return "tools"
    return "finalize"


def _preview(tool: str, status: str, result: dict[str, Any], error: str | None) -> str:
    if status != "SUCCEEDED":
        return (error or status.lower())[:160]
    if tool == "search_knowledge":
        n = len(result["sources"])
        return f"{n} source{'s' if n != 1 else ''}" if n else "no match (insufficient context)"
    if tool == "get_order_status":
        return f"{result['order_number']}: {result.get('status', result.get('error'))}"
    if tool == "create_support_ticket":
        return (
            f"{result['ticket']['code']} {'already exists' if result['duplicate'] else 'created'}"
        )
    return f"{len(result['products'])} product(s)"


def _validation_error(exc: ValidationError) -> str:
    parts = [f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in exc.errors()]
    return "invalid arguments: " + "; ".join(parts)


async def _invoke(
    deps: "AgentDeps", tool: Tool, ctx: ToolContext, args: Any
) -> tuple[str, dict[str, Any], list[Any], str | None]:
    """Run one validated call under TOOL_TIMEOUT_S: (status, result, retrieved, error)."""
    try:
        async with asyncio.timeout(deps.settings.tool_timeout_s):
            outcome = await tool.run(ctx, args)
        return "SUCCEEDED", outcome.result, outcome.retrieved, None
    except TimeoutError:
        await ctx.db.rollback()  # a query cancelled mid-flight leaves the session unusable
        return "TIMED_OUT", {}, [], f"timed out after {deps.settings.tool_timeout_s}s"
    except Exception as exc:
        log.warning("tool failed tool=%s error=%s", tool.name, type(exc).__name__)
        await ctx.db.rollback()
        return "FAILED", {}, [], "the tool failed; try again later"


def _ticket_summary(args: dict[str, Any]) -> str:
    order = f" for {args['order_number']}" if args.get("order_number") else ""
    return f'{args["priority"]} {args["category"]} ticket "{args["title"]}"{order}'


async def _ask_approval(db: Any, row: ToolCall, args: dict[str, Any], raw: dict[str, Any]) -> None:
    """Store the proposal; nothing is written until a person approves it."""
    row.status, row.requires_approval = "AWAITING_APPROVAL", True
    row.idempotency_key = idempotency_key(row.agent_run_id, args)
    db.add(row)
    await db.commit()
    emit(
        "approval_required",
        {
            "tool_call_id": str(row.id),
            "step": row.step,
            "tool": row.tool_name,
            "arguments": raw,
            "summary": _ticket_summary(args),
        },
    )


async def _run_tool(
    deps: "AgentDeps", name: str, raw: dict[str, Any], step: int
) -> tuple[str, dict[str, Any], str | None, list[Any], uuid.UUID]:
    """Validate, permission-scope (org from the session), time-box and persist one call."""
    tool = REGISTRY[name]
    async with deps.sessionmaker() as db:
        row = ToolCall(
            organization_id=deps.auth.org_id,
            agent_run_id=deps.run_id,
            step=step,
            tool_name=name,
            arguments=raw,
            status="PENDING",
        )
        db.add(row)
        await db.commit()
        emit(
            "step",
            {
                "tool_call_id": str(row.id),
                "step": step,
                "tool": name,
                "arguments": raw,
                "status": "PENDING",
            },
        )
        started = time.perf_counter()
        result: dict[str, Any] = {}
        retrieved: list[Any] = []
        error: str | None = None
        try:
            args = tool.args_model.model_validate(raw)
        except ValidationError as exc:
            status, error = "FAILED", _validation_error(exc)
        else:
            ctx = ToolContext(deps.auth, db, deps.settings, deps.run_id, step)
            if tool.cls == "write":
                error = await tool.preflight(ctx, args) if tool.preflight else None
                if error is None:
                    await _ask_approval(db, row, args.model_dump(), raw)
                    return "AWAITING_APPROVAL", {}, None, [], row.id
                status = "FAILED"
            else:
                status, result, retrieved, error = await _invoke(deps, tool, ctx, args)
        row.status, row.error_message = status, error
        # Sources only: the chunk text stays in document_chunks, not duplicated in the trace.
        row.result = {k: v for k, v in result.items() if k != "context"} if result else None
        row.latency_ms = round((time.perf_counter() - started) * 1000)
        db.add(row)
        await db.commit()
        emit(
            "step_result",
            {
                "tool_call_id": str(row.id),
                "step": step,
                "status": status,
                "result_preview": _preview(name, status, result, error),
                "latency_ms": row.latency_ms,
            },
        )
        payload = result if status == "SUCCEEDED" else {"error": status.lower(), "detail": error}
        return status, payload, error, retrieved, row.id


async def tools(state: AgentState, runtime: Ctx) -> dict[str, Any]:
    deps = runtime.context
    last = state["messages"][-1]
    assert isinstance(last, AIMessage)
    replies: list[ToolMessage] = []
    steps = list(state["steps"])
    retrieved = list(state["retrieved"])
    pending: dict[str, Any] | None = None
    for call in last.tool_calls:
        step, name, raw = len(steps) + 1, call["name"], call["args"]
        call_id = call.get("id") or f"call_{step}"
        if name not in REGISTRY:
            emit("status", {"phase": "calling_tool"})
            ghost = str(uuid.uuid4())  # never stored: the DB allowlist would refuse the name
            emit(
                "step",
                {
                    "tool_call_id": ghost,
                    "step": step,
                    "tool": name,
                    "arguments": raw,
                    "status": "PENDING",
                },
            )
            emit(
                "step_result",
                {
                    "tool_call_id": ghost,
                    "step": step,
                    "status": "FAILED",
                    "result_preview": f"unknown tool {name}",
                    "latency_ms": 0,
                },
            )
            steps.append({"tool": name, "status": "FAILED", "arguments": raw, "result": None})
            payload: dict[str, Any] = {"error": "unknown_tool", "allowed": sorted(REGISTRY)}
            replies.append(ToolMessage(json.dumps(payload), tool_call_id=call_id, name=name))
            continue
        if REGISTRY[name].cls == "write" and pending is not None:
            refused = {"error": "refused", "detail": "one write per turn; propose one ticket"}
            replies.append(ToolMessage(json.dumps(refused), tool_call_id=call_id, name=name))
            continue
        emit("status", {"phase": "retrieving" if name == "search_knowledge" else "calling_tool"})
        status, payload, _, found, row_id = await _run_tool(deps, name, raw, step)
        if status == "AWAITING_APPROVAL":  # its ToolMessage is added after the decision
            pending = {
                "tool_call_id": str(row_id),
                "call_id": call_id,
                "name": name,
                "arguments": raw,
                "step": step,
            }
            steps.append({"tool": name, "status": status, "arguments": raw, "result": None})
            continue
        retrieved += found
        steps.append({"tool": name, "status": status, "arguments": raw, "result": payload})
        replies.append(
            ToolMessage(json.dumps(payload, default=str), tool_call_id=call_id, name=name)
        )
    return {"messages": replies, "steps": steps, "retrieved": retrieved, "pending": pending}


def after_tools(state: AgentState) -> str:
    return "approval" if state["pending"] else "agent"


async def approval(state: AgentState, runtime: Ctx) -> dict[str, Any]:
    """Pause for a person. interrupt() comes first, so a resume re-runs nothing before it."""
    pending = state["pending"]
    assert pending is not None
    decision = interrupt({"tool_call_id": pending["tool_call_id"]})
    deps, tool = runtime.context, REGISTRY[pending["name"]]
    result: dict[str, Any] = {}
    error: str | None
    async with deps.sessionmaker() as db:
        row = await db.get(ToolCall, uuid.UUID(pending["tool_call_id"]))
        assert row is not None
        started = time.perf_counter()
        if decision == "reject":
            status, error = "REJECTED", "rejected by user"
        elif row.status != "APPROVED":  # only the decision endpoint records an approval
            status, error = "FAILED", "not approved"
            row.status, row.error_message = status, error
        else:
            ctx = ToolContext(deps.auth, db, deps.settings, deps.run_id, pending["step"])
            args = tool.args_model.model_validate(pending["arguments"])
            status, result, _, error = await _invoke(deps, tool, ctx, args)
            row.status, row.error_message, row.result = status, error, result or None
            row.latency_ms = round((time.perf_counter() - started) * 1000)
        db.add(row)
        await db.commit()
        latency = row.latency_ms or 0
    emit(
        "step_result",
        {
            "tool_call_id": pending["tool_call_id"],
            "step": pending["step"],
            "status": status,
            "result_preview": _preview(tool.name, status, result, error),
            "latency_ms": latency,
        },
    )
    payload = result if status == "SUCCEEDED" else {"error": status.lower(), "detail": error}
    steps = list(state["steps"])
    steps[pending["step"] - 1] = {**steps[pending["step"] - 1], "status": status, "result": payload}
    reply = ToolMessage(
        json.dumps(payload, default=str), tool_call_id=pending["call_id"], name=tool.name
    )
    return {
        "messages": [reply],
        "steps": steps,
        "pending": None,
        "stop": "rejected" if decision == "reject" else None,
    }


def after_approval(state: AgentState) -> str:
    return "finalize" if state["stop"] else "agent"


def usage(state: AgentState, s: Any) -> dict[str, Any]:
    return {
        "input_tokens": state["input_tokens"],
        "output_tokens": state["output_tokens"],
        "iterations": state["iterations"],
        "budget": {
            "max_tokens": s.agent_max_tokens_per_run,
            "max_iterations": s.agent_max_iterations,
        },
    }


async def finalize(state: AgentState, runtime: Ctx) -> dict[str, Any]:
    deps, stop = runtime.context, state["stop"]
    citations: list[dict[str, Any]] = []
    if stop:
        content, status = STOPPED[stop], "REJECTED" if stop == "rejected" else "FAILED"
    else:
        answer, found, _ = validate_citations(_text(state["messages"][-1]), state["retrieved"])
        content, status = answer.strip(), "COMPLETED"
        citations = [
            {
                "code": c.code,
                "chunk_id": str(c.chunk_id),
                "document_id": str(c.document_id),
                "page": c.page,
                "filename": c.filename,
                "score": round(c.score, 4),
            }
            for c in found
        ]
    for citation in citations:
        emit("citation", citation)
    provider, _, model = state["model"].partition("/")
    async with deps.sessionmaker() as db:
        run = await db.get(AgentRun, deps.run_id)
        assert run is not None
        message = Message(
            conversation_id=run.conversation_id,
            organization_id=deps.auth.org_id,
            role="assistant",
            content=content,
            citations=citations,
            agent_run_id=run.id,
        )
        db.add(message)
        run.status, run.error_code = status, stop if status == "FAILED" else None
        run.iterations = state["iterations"]
        run.input_tokens, run.output_tokens = state["input_tokens"], state["output_tokens"]
        run.provider, run.model = provider or None, model or None
        run.reasoning_summary = summarise(state["steps"], stop)
        # Active time: a run paused for approval adds each segment.
        run.latency_ms = (run.latency_ms or 0) + round((time.perf_counter() - deps.started) * 1000)
        run.completed_at = datetime.now(UTC)
        await db.execute(
            update(Conversation)
            .where(Conversation.id == run.conversation_id)
            .values(updated_at=datetime.now(UTC))
        )
        await db.commit()
    emit("usage", usage(state, deps.settings))
    emit("done", {"run_id": str(deps.run_id), "status": status, "message_id": str(message.id)})
    return {}
