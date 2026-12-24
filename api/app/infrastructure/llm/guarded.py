"""Every agent model call: breaker and global-cap checks, 429 rotation, and an llm_calls row.

The llm_calls row holds provider, model, tokens, latency and status only, never content.
"""

import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta
from typing import Any

from fastapi import HTTPException
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    SystemMessage,
    message_chunk_to_message,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.ratelimit import hit
from app.infrastructure.llm.breaker import closed_slots, open_until, trip
from app.infrastructure.llm.factory import ModelSlot
from app.modules.agent.models import LlmCall
from app.modules.tools.base import Tool

log = logging.getLogger("helix.llm")
OnToken = Callable[[str], Awaitable[None]]


class QuotaExceeded(Exception):
    """Every configured free model is rate limited, or the global daily cap is spent."""


class ToolCallRejected(Exception):
    """The provider rejected the model's tool call against the tool's schema, before any text."""


REJECTED = (
    "The provider rejected your last tool call: {reason}. Call the tool again with arguments "
    "that match its schema, or answer without it."
)


def _tool_use_failed(exc: BaseException) -> str | None:
    """The provider's reason when it refused a tool call that broke the schema (Groq), else None."""
    body = getattr(exc, "body", None)
    if isinstance(body, dict) and body.get("code") == "tool_use_failed":
        return str(body.get("message") or exc)
    return None


# A connection that dropped or was refused (groq/openai SDKs, httpx). Matched by exact name, so
# the SDKs' timeout subclass is not retried: a timeout already spent the whole request budget.
DROPPED = frozenset({"APIConnectionError", "ConnectError", "RemoteProtocolError"})


def _status_429(exc: BaseException) -> str | None:
    """Retry-After ('' when absent) for a rate-limit error, else None."""
    if getattr(exc, "status_code", None) != 429:
        return None
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    return str(headers.get("retry-after", ""))


def tool_schemas(tools: Sequence[Tool]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.args_model.model_json_schema(),
            },
        }
        for t in tools
    ]


async def any_slot_available(db: AsyncSession, slots: list[ModelSlot]) -> bool:
    return bool(await closed_slots(db, slots))


class GuardedModel:
    def __init__(
        self,
        slots: list[ModelSlot],
        sessionmaker: async_sessionmaker[AsyncSession],
        org_id: uuid.UUID,
        run_id: uuid.UUID | None,
        settings: Settings,
        request_id: str = "",
        purpose: str = "agent",
    ) -> None:
        self.slots, self.maker, self.org_id, self.run_id = slots, sessionmaker, org_id, run_id
        self.settings, self.request_id, self.purpose = settings, request_id, purpose

    async def _record(self, slot: ModelSlot, started: float, status: str, **extra: Any) -> None:
        async with self.maker() as db:
            db.add(
                LlmCall(
                    organization_id=self.org_id,
                    agent_run_id=self.run_id,
                    request_id=self.request_id[:40],
                    purpose=self.purpose,
                    provider=slot.provider,
                    model=slot.model,
                    latency_ms=round((time.perf_counter() - started) * 1000),
                    status=status,
                    **extra,
                )
            )
            await db.commit()

    async def _count_global(self) -> None:
        async with self.maker() as db:
            try:
                await hit(
                    db, "global:llm:day", timedelta(days=1), self.settings.global_llm_calls_per_day
                )
            except HTTPException as exc:
                if exc.status_code == 429:
                    raise QuotaExceeded("global daily LLM call cap reached") from None
                raise

    async def _attempt(
        self,
        slot: ModelSlot,
        messages: list[BaseMessage],
        schemas: list[dict[str, Any]],
        on_token: OnToken,
    ) -> AIMessage | None:
        """One streamed call on one slot; None when that slot is rate limited."""
        await self._count_global()
        started = time.perf_counter()
        acc: AIMessageChunk | None = None
        try:
            model = slot.chat.bind_tools(schemas) if schemas else slot.chat
            async for chunk in model.astream(messages):
                assert isinstance(chunk, AIMessageChunk)
                if isinstance(chunk.content, str) and chunk.content:
                    await on_token(chunk.content)
                acc = chunk if acc is None else acc + chunk
        except Exception as exc:
            retry_after = _status_429(exc)
            if retry_after is None or acc is not None:
                reason = _tool_use_failed(exc)
                code = "tool_use_failed" if reason else type(exc).__name__[:50]
                await self._record(slot, started, "ERROR", error_code=code)
                if reason and acc is None:
                    raise ToolCallRejected(reason) from exc
                if retry_after is not None:
                    # text already reached the user, so fail; the next calls skip this model
                    async with self.maker() as db:
                        await trip(db, slot, open_until(retry_after), "rate_limited")
                raise
            async with self.maker() as db:
                await trip(db, slot, open_until(retry_after), "rate_limited")
            await self._record(slot, started, "QUOTA", error_code="rate_limited")
            log.warning("llm rate limited provider=%s model=%s", slot.provider, slot.model)
            return None
        message = message_chunk_to_message(acc or AIMessageChunk(content=""))
        assert isinstance(message, AIMessage)
        usage = message.usage_metadata
        await self._record(
            slot,
            started,
            "OK",
            input_tokens=usage["input_tokens"] if usage else 0,
            output_tokens=usage["output_tokens"] if usage else 0,
        )
        return message

    async def call(
        self, messages: list[BaseMessage], tools: Sequence[Tool], on_token: OnToken
    ) -> tuple[AIMessage, ModelSlot]:
        async with self.maker() as db:
            available = await closed_slots(db, self.slots)
        schemas = tool_schemas(tools)
        streamed = False

        async def tap(token: str) -> None:
            nonlocal streamed
            streamed = True
            await on_token(token)

        for slot in available:
            try:
                message = await self._attempt(slot, messages, schemas, tap)
            except ToolCallRejected as exc:
                # The provider checks arguments before our tool node can return the error to the
                # model; tell the model why, once. A second rejection fails the call.
                retry = [*messages, SystemMessage(REJECTED.format(reason=exc))]
                message = await self._attempt(slot, retry, schemas, tap)
            except Exception as exc:
                # A dropped connection before any text reached the user: try the same model once.
                if streamed or type(exc).__name__ not in DROPPED:
                    raise
                log.warning(
                    "llm connection dropped provider=%s model=%s", slot.provider, slot.model
                )
                message = await self._attempt(slot, messages, schemas, tap)
            if message is not None:
                return message, slot
        raise QuotaExceeded("every configured model is rate limited")
