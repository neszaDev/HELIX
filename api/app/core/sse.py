import asyncio
import json
from collections.abc import AsyncIterator

from fastapi.responses import StreamingResponse

from app.modules.agent.events import Event

HEARTBEAT_S = 15


async def _frames(queue: "asyncio.Queue[Event | None]") -> AsyncIterator[str]:
    seq = 0
    while True:
        try:
            event = await asyncio.wait_for(queue.get(), HEARTBEAT_S)
        except TimeoutError:
            yield ": ping\n\n"
            continue
        if event is None:
            return
        seq += 1
        yield f"id: {seq}\nevent: {event.name}\ndata: {json.dumps(event.data, default=str)}\n\n"


def sse(queue: "asyncio.Queue[Event | None]") -> StreamingResponse:
    """Drain a run's event queue as text/event-stream. Leaving early never stops the run."""
    return StreamingResponse(
        _frames(queue),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
