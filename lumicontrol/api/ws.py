"""WebSocket de eventos em tempo real."""

from __future__ import annotations

import asyncio
import contextlib
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

ws_router = APIRouter()


@ws_router.websocket("/ws")
async def events_ws(websocket: WebSocket) -> None:
    state = websocket.app.state.lumi
    await websocket.accept()
    queue = state.events.subscribe()
    try:
        await websocket.send_text(json.dumps({"type": "hello", "data": {"summary": state.hub.summary()}}))

        async def pump() -> None:
            while True:
                event = await queue.get()
                if event["type"] in ("device_state", "device_updated", "device_added", "device_removed"):
                    event = {**event, "summary": state.hub.summary()}
                await websocket.send_text(json.dumps(event, default=str))

        async def receive() -> None:
            while True:
                msg = await websocket.receive_text()
                if msg == "ping":
                    await websocket.send_text('{"type":"pong"}')

        tasks = [asyncio.create_task(pump()), asyncio.create_task(receive())]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in pending:
            t.cancel()
        for t in done:
            with contextlib.suppress(WebSocketDisconnect, RuntimeError, asyncio.CancelledError):
                t.result()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        state.events.unsubscribe(queue)
