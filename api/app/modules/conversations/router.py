import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse

from app.core.deps import CurrentUser, Db
from app.core.sse import sse
from app.modules.conversations import service
from app.modules.conversations.models import Conversation
from app.modules.conversations.schemas import (
    ConversationIn,
    ConversationOut,
    ConversationPage,
    MessageIn,
    MessageOut,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])


def _out(c: Conversation) -> ConversationOut:
    return ConversationOut.model_validate(c, from_attributes=True)


@router.post("", status_code=201)
async def create(body: ConversationIn, ctx: CurrentUser, db: Db) -> ConversationOut:
    conv = Conversation(
        organization_id=ctx.org_id,
        user_id=ctx.user_id,
        title=body.title,
        session_id=ctx.session_id if ctx.is_demo else None,
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return _out(conv)


@router.get("")
async def list_conversations(
    ctx: CurrentUser,
    db: Db,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ConversationPage:
    rows, next_cursor = await service.list_own(db, ctx, cursor, limit)
    return ConversationPage(items=[_out(c) for c in rows], next_cursor=next_cursor)


@router.get("/{conv_id}")
async def get(conv_id: uuid.UUID, ctx: CurrentUser, db: Db) -> ConversationOut:
    return _out(await service.get_own(db, ctx, conv_id))


@router.delete("/{conv_id}", status_code=204)
async def delete(conv_id: uuid.UUID, ctx: CurrentUser, db: Db) -> Response:
    await db.delete(await service.get_own(db, ctx, conv_id))
    await db.commit()
    return Response(status_code=204)


@router.get("/{conv_id}/messages")
async def list_messages(conv_id: uuid.UUID, ctx: CurrentUser, db: Db) -> list[MessageOut]:
    conv = await service.get_own(db, ctx, conv_id)
    rows = await service.messages(db, conv.id)
    return [MessageOut.model_validate(m, from_attributes=True) for m in rows]


@router.post("/{conv_id}/messages", response_class=StreamingResponse)
async def post_message(
    conv_id: uuid.UUID, body: MessageIn, ctx: CurrentUser, db: Db, request: Request
) -> StreamingResponse:
    """Runs the agent; streams its events as SSE (docs/API.md). Disconnecting doesn't cancel."""
    request_id = str(getattr(request.state, "request_id", ""))
    _, queue = await service.post_message(
        db, request.app.state, ctx, conv_id, body.content, request_id
    )
    return sse(queue)
