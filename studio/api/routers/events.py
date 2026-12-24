"""Server-Sent Events endpoint."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from ...core.files import utc_now_iso
from ..deps import AppState, get_state
from ..events import format_sse

router = APIRouter(tags=["events"])


@router.get("/api/events")
async def stream_events(
    request: Request, state: AppState = Depends(get_state)
) -> StreamingResponse:
    loop = asyncio.get_running_loop()
    queue = state.broker.register(loop)

    async def event_stream():
        try:
            yield "retry: 3000\n\n"
            yield format_sse("connected", {"ok": True, "at": utc_now_iso()})
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                yield format_sse(
                    event.type,
                    {"type": event.type, "at": event.at, **event.data},
                )
        finally:
            state.broker.unregister(queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
