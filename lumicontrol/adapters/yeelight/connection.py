"""Conexão TCP assíncrona com um dispositivo Yeelight.

- Mantém uma conexão persistente (necessária para receber notificações ``props``).
- Associa respostas às requisições pelo campo ``id``.
- Aplica limite de frequência (janela deslizante de 60 s) para respeitar a cota
  de comandos do dispositivo.
"""

from __future__ import annotations

import asyncio
import collections
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from .protocol import ProtocolError, decode_message, encode_command

log = logging.getLogger("lumicontrol.yeelight.conn")

PropsCallback = Callable[[dict[str, Any]], Awaitable[None] | None]
CloseCallback = Callable[[str], Awaitable[None] | None]


class RateLimiter:
    """Janela deslizante: no máximo ``limit`` comandos a cada ``window`` segundos."""

    def __init__(self, limit: int = 55, window: float = 60.0):
        self.limit = max(1, limit)
        self.window = window
        self._stamps: collections.deque[float] = collections.deque()
        self._lock = asyncio.Lock()

    def _purge(self, now: float) -> None:
        while self._stamps and now - self._stamps[0] >= self.window:
            self._stamps.popleft()

    def available(self) -> int:
        self._purge(time.monotonic())
        return self.limit - len(self._stamps)

    async def acquire(self) -> float:
        """Aguarda uma vaga; devolve quanto tempo esperou (s)."""
        waited = 0.0
        async with self._lock:
            while True:
                now = time.monotonic()
                self._purge(now)
                if len(self._stamps) < self.limit:
                    self._stamps.append(now)
                    return waited
                delay = self.window - (now - self._stamps[0]) + 0.01
                waited += delay
                await asyncio.sleep(delay)


class YeelightConnection:
    def __init__(
        self,
        host: str,
        port: int,
        *,
        on_props: PropsCallback | None = None,
        on_close: CloseCallback | None = None,
        timeout: float = 5.0,
        rate_limiter: RateLimiter | None = None,
    ):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.on_props = on_props
        self.on_close = on_close
        self.rate_limiter = rate_limiter or RateLimiter()
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._read_task: asyncio.Task | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._next_id = 1
        self._write_lock = asyncio.Lock()
        self._closed_by_us = False
        self.last_rtt_ms: float | None = None
        self.connected_at: float | None = None

    @property
    def connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def connect(self) -> None:
        self._closed_by_us = False
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), timeout=self.timeout
        )
        self._reader, self._writer = reader, writer
        self.connected_at = time.monotonic()
        self._read_task = asyncio.create_task(self._read_loop(), name=f"yeelight-read-{self.host}")

    async def close(self) -> None:
        self._closed_by_us = True
        await self._teardown("fechada pelo LumiControl", notify=False)

    async def _teardown(self, reason: str, notify: bool = True) -> None:
        writer = self._writer
        self._writer = None
        self._reader = None
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(ConnectionError(f"conexão encerrada: {reason}"))
        self._pending.clear()
        if writer is not None:
            try:
                writer.close()
                await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
            except Exception:  # noqa: BLE001 - encerramento best-effort
                pass
        task = self._read_task
        self._read_task = None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
        if notify and self.on_close is not None:
            result = self.on_close(reason)
            if asyncio.iscoroutine(result):
                await result

    async def _read_loop(self) -> None:
        reason = "conexão encerrada pelo dispositivo"
        try:
            assert self._reader is not None
            while True:
                line = await self._reader.readline()
                if not line:
                    break
                try:
                    msg = decode_message(line)
                except ProtocolError as exc:
                    log.debug("%s: mensagem ignorada (%s)", self.host, exc)
                    continue
                await self._dispatch(msg)
        except asyncio.CancelledError:
            return
        except (ConnectionError, OSError) as exc:
            reason = f"erro de conexão: {exc}"
        except Exception as exc:  # noqa: BLE001
            log.exception("%s: erro inesperado na leitura", self.host)
            reason = f"erro inesperado: {exc}"
        if not self._closed_by_us:
            await self._teardown(reason)

    async def _dispatch(self, msg: dict[str, Any]) -> None:
        if msg.get("method") == "props" and isinstance(msg.get("params"), dict):
            if self.on_props is not None:
                result = self.on_props(msg["params"])
                if asyncio.iscoroutine(result):
                    await result
            return
        msg_id = msg.get("id")
        fut = self._pending.pop(msg_id, None) if isinstance(msg_id, int) else None
        if fut is None or fut.done():
            return
        if "error" in msg:
            err = msg["error"]
            if isinstance(err, dict):
                fut.set_exception(ProtocolError(str(err.get("message", err)), err.get("code")))
            else:
                fut.set_exception(ProtocolError(str(err)))
        else:
            fut.set_result(msg.get("result", []))

    async def send(self, method: str, params: list[Any] | None = None, timeout: float | None = None) -> list[Any]:
        """Envia um comando e aguarda a resposta do dispositivo."""
        if not self.connected:
            raise ConnectionError("dispositivo não conectado")
        await self.rate_limiter.acquire()
        if not self.connected:
            raise ConnectionError("dispositivo não conectado")
        loop = asyncio.get_running_loop()
        req_id = self._next_id
        self._next_id = 1 if self._next_id >= 1_000_000 else self._next_id + 1
        fut: asyncio.Future = loop.create_future()
        self._pending[req_id] = fut
        start = time.monotonic()
        try:
            async with self._write_lock:
                assert self._writer is not None
                self._writer.write(encode_command(req_id, method, params))
                await self._writer.drain()
            result = await asyncio.wait_for(fut, timeout=timeout or self.timeout)
        except TimeoutError as exc:
            raise TimeoutError(f"sem resposta para {method} em {timeout or self.timeout:.0f}s") from exc
        except (ConnectionError, OSError) as exc:
            if not self._closed_by_us:
                await self._teardown(f"falha ao enviar: {exc}")
            raise ConnectionError(str(exc)) from exc
        finally:
            self._pending.pop(req_id, None)
        self.last_rtt_ms = (time.monotonic() - start) * 1000
        return result if isinstance(result, list) else [result]
