"""Barramento de eventos assíncrono (publicação para WebSocket e componentes)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Any

log = logging.getLogger("lumicontrol.events")


class EventBus:
    def __init__(self, queue_size: int = 500):
        self._subscribers: set[asyncio.Queue] = set()
        self.queue_size = queue_size

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=self.queue_size)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.discard(q)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def publish(self, event_type: str, data: Any = None) -> None:
        event = {"type": event_type, "data": data, "ts": time.time()}
        for q in list(self._subscribers):
            if q.full():
                # Cliente lento: descarta o evento mais antigo para não travar o servidor
                with contextlib.suppress(asyncio.QueueEmpty):
                    q.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                q.put_nowait(event)
