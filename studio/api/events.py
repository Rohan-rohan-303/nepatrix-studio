"""Thread-safe event broker for Server-Sent Events."""

from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import dataclass
from typing import Any

from ..core.files import utc_now_iso


@dataclass(frozen=True)
class Event:
    type: str
    data: dict[str, Any]
    at: str


class EventBroker:
    """Fan-out events to any connected SSE clients."""

    def __init__(self) -> None:
        self._subscribers: dict[asyncio.Queue[Event], asyncio.AbstractEventLoop] = {}
        self._lock = threading.Lock()

    def register(
        self, loop: asyncio.AbstractEventLoop | None = None
    ) -> asyncio.Queue[Event]:
        if loop is None:
            loop = asyncio.get_running_loop()
        queue: asyncio.Queue[Event] = asyncio.Queue()
        with self._lock:
            self._subscribers[queue] = loop
        return queue

    def unregister(self, queue: asyncio.Queue[Event]) -> None:
        with self._lock:
            self._subscribers.pop(queue, None)

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def publish(self, event_type: str, data: dict[str, Any] | None = None) -> Event:
        event = Event(event_type, data or {}, utc_now_iso())
        with self._lock:
            subscribers = list(self._subscribers.items())
        for queue, loop in subscribers:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, event)
            except RuntimeError:
                # The subscriber's event loop has already closed.
                continue
        return event


def format_sse(event_type: str, data: dict[str, Any]) -> str:
    safe_type = event_type.replace("\r", " ").replace("\n", " ")
    payload = json.dumps(
        {"type": event_type, "data": data},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return f"event: {safe_type}\ndata: {payload}\n\n"
