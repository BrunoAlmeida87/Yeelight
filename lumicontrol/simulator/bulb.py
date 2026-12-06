"""Simulador de lâmpadas Yeelight que implementa o protocolo LAN Control real.

Usado nos testes automatizados e no "modo de simulação" da aplicação. Todo
dispositivo simulado anuncia o cabeçalho ``x-lumicontrol-simulated: 1`` e o
LumiControl o identifica claramente como SIMULADO na interface — ele nunca é
confundido com um dispositivo real.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
from dataclasses import dataclass, field
from typing import Any

from ..adapters.yeelight import protocol as p

log = logging.getLogger("lumicontrol.simulator")

FULL_SUPPORT = [
    "get_prop", "set_default", "set_power", "toggle", "set_bright", "start_cf", "stop_cf", "set_scene",
    "cron_add", "cron_get", "cron_del", "set_ct_abx", "set_rgb", "set_hsv", "set_adjust", "set_music", "set_name",
]
WHITE_SUPPORT = ["get_prop", "set_default", "set_power", "toggle", "set_bright", "start_cf", "stop_cf", "set_scene",
                 "cron_add", "cron_get", "cron_del", "set_ct_abx", "set_adjust", "set_name"]
MONO_SUPPORT = ["get_prop", "set_default", "set_power", "toggle", "set_bright", "set_adjust", "set_name",
                "cron_add", "cron_get", "cron_del"]

PRESETS = [
    ("color", "Sim Sala", FULL_SUPPORT),
    ("ceiling1", "Sim Teto", WHITE_SUPPORT),
    ("stripe", "Sim Fita", FULL_SUPPORT),
    ("mono", "Sim Branca", MONO_SUPPORT),
    ("bslamp1", "Sim Abajur", FULL_SUPPORT),
    ("color4", "Sim Varanda", FULL_SUPPORT),
]


@dataclass
class SimulatedBulb:
    id: str
    model: str = "color"
    name: str = ""
    support: list[str] = field(default_factory=lambda: list(FULL_SUPPORT))
    host: str = "127.0.0.1"
    port: int = 0
    fw_ver: str = "18"
    latency: float = 0.0  # atraso artificial das respostas (s)
    max_connections: int = 4

    def __post_init__(self) -> None:
        self.state: dict[str, Any] = {
            "power": "off", "bright": 80, "ct": 4000, "rgb": 0xFF8800, "hue": 30, "sat": 100,
            "color_mode": 2, "flowing": 0, "delayoff": 0, "music_on": 0, "name": self.name,
        }
        self.default_state = dict(self.state)
        self._server: asyncio.base_events.Server | None = None
        self._clients: set[asyncio.StreamWriter] = set()
        self._flow_task: asyncio.Task | None = None
        self.commands: list[tuple[str, list]] = []  # histórico (útil nos testes)
        self.fail_next: str | None = None

    # ------------------------------------------------------------------ servidor
    @property
    def running(self) -> bool:
        return self._server is not None

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, self.host, self.port)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        """Simula a lâmpada sendo desligada da tomada (encerra conexões)."""
        if self._flow_task:
            self._flow_task.cancel()
        if self._server is not None:
            self._server.close()
            for w in list(self._clients):
                w.close()
            with contextlib.suppress(Exception):
                await self._server.wait_closed()
            self._server = None
        self._clients.clear()

    def discovery_response(self, notify: bool = False) -> bytes:
        start = "NOTIFY * HTTP/1.1" if notify else "HTTP/1.1 200 OK"
        lines = [
            start,
            "Cache-Control: max-age=3600",
            "Date: ",
            "Ext: ",
            f"Location: yeelight://{self.host}:{self.port}",
            "Server: POSIX UPnP/1.0 YGLC/1",
            f"id: {self.id}",
            f"model: {self.model}",
            f"fw_ver: {self.fw_ver}",
            f"support: {' '.join(self.support)}",
            f"power: {self.state['power']}",
            f"bright: {self.state['bright']}",
            f"color_mode: {self.state['color_mode']}",
            f"ct: {self.state['ct']}",
            f"rgb: {self.state['rgb']}",
            f"hue: {self.state['hue']}",
            f"sat: {self.state['sat']}",
            f"name: {self.state['name']}",
            f"{p.SIMULATED_HEADER}: 1",
        ]
        if notify:
            lines.insert(1, f"Host: {p.MULTICAST_ADDR}:{p.DISCOVERY_PORT}")
            lines.insert(2, "NTS: ssdp:alive")
        return ("\r\n".join(lines) + "\r\n").encode()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if len(self._clients) >= self.max_connections:
            writer.close()
            return
        self._clients.add(writer)
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                await self._process(line, writer)
        except (ConnectionError, OSError):
            pass
        finally:
            self._clients.discard(writer)
            with contextlib.suppress(Exception):
                writer.close()

    async def _send(self, writer: asyncio.StreamWriter, msg: dict) -> None:
        try:
            writer.write((json.dumps(msg) + "\r\n").encode())
            await writer.drain()
        except (ConnectionError, OSError):
            pass

    async def _notify(self, changes: dict[str, Any]) -> None:
        if not changes:
            return
        msg = {"method": "props", "params": {k: v for k, v in changes.items()}}
        for w in list(self._clients):
            await self._send(w, msg)

    async def _process(self, line: bytes, writer: asyncio.StreamWriter) -> None:
        try:
            msg = json.loads(line)
            req_id = msg["id"]
            method = msg["method"]
            params = msg.get("params", [])
        except (ValueError, KeyError, TypeError):
            await self._send(writer, {"id": -1, "error": {"code": -1, "message": "invalid command"}})
            return
        if self.latency:
            await asyncio.sleep(self.latency)
        self.commands.append((method, params))
        if self.fail_next and self.fail_next in (method, "*"):
            self.fail_next = None
            await self._send(writer, {"id": req_id, "error": {"code": -5000, "message": "general error"}})
            return
        if method not in self.support:
            await self._send(writer, {"id": req_id, "error": {"code": -1, "message": "method not supported"}})
            return
        try:
            result, changes = await self._execute(method, params)
        except (ValueError, IndexError, TypeError) as exc:
            await self._send(writer, {"id": req_id, "error": {"code": -1, "message": f"invalid params: {exc}"}})
            return
        await self._send(writer, {"id": req_id, "result": result})
        await self._notify(changes)

    def _set(self, **values: Any) -> dict[str, Any]:
        changes = {k: v for k, v in values.items() if self.state.get(k) != v}
        self.state.update(changes)
        return changes

    def _stop_flow(self) -> dict[str, Any]:
        if self._flow_task and not self._flow_task.done():
            self._flow_task.cancel()
        self._flow_task = None
        return self._set(flowing=0)

    async def _execute(self, method: str, params: list) -> tuple[list, dict]:
        s = self.state
        on = s["power"] == "on"
        if method == "get_prop":
            return [str(s.get(name, "")) for name in params], {}
        if method == "set_power":
            if params[0] not in ("on", "off"):
                raise ValueError("power")
            changes = self._stop_flow() if params[0] == "off" else {}
            changes |= self._set(power=params[0])
            if params[0] == "on" and len(params) > 3:
                mode = int(params[3])
                if mode in (1, 2, 3):
                    changes |= self._set(color_mode={1: 2, 2: 1, 3: 3}[mode])
            return ["ok"], changes
        if method == "toggle":
            return ["ok"], self._stop_flow() | self._set(power="off" if on else "on")
        if method in ("set_bright", "set_ct_abx", "set_rgb", "set_hsv") and not on:
            raise ValueError("light is off")
        if method == "set_bright":
            b = int(params[0])
            if not 1 <= b <= 100:
                raise ValueError("bright")
            return ["ok"], self._set(bright=b)
        if method == "set_ct_abx":
            ct = int(params[0])
            if not 1700 <= ct <= 6500:
                raise ValueError("ct")
            return ["ok"], self._stop_flow() | self._set(ct=ct, color_mode=2)
        if method == "set_rgb":
            v = int(params[0])
            if not 0 <= v <= 0xFFFFFF:
                raise ValueError("rgb")
            return ["ok"], self._stop_flow() | self._set(rgb=v, color_mode=1)
        if method == "set_hsv":
            h, sat = int(params[0]), int(params[1])
            if not (0 <= h <= 359 and 0 <= sat <= 100):
                raise ValueError("hsv")
            return ["ok"], self._stop_flow() | self._set(hue=h, sat=sat, color_mode=3)
        if method == "set_scene":
            kind = params[0]
            changes = self._stop_flow()
            if kind == "color":
                changes |= self._set(power="on", rgb=int(params[1]), bright=int(params[2]), color_mode=1)
            elif kind == "ct":
                changes |= self._set(power="on", ct=int(params[1]), bright=int(params[2]), color_mode=2)
            elif kind == "hsv":
                changes |= self._set(power="on", hue=int(params[1]), sat=int(params[2]), bright=int(params[3]),
                                     color_mode=3)
            elif kind == "cf":
                changes |= self._set(power="on")
                self._start_flow(int(params[1]), int(params[2]), str(params[3]))
                changes |= self._set(flowing=1)
            elif kind == "auto_delay_off":
                changes |= self._set(power="on", bright=int(params[1]), delayoff=int(params[2]))
            else:
                raise ValueError("scene")
            return ["ok"], changes
        if method == "start_cf":
            if not on:
                raise ValueError("light is off")
            self._stop_flow()
            self._start_flow(int(params[0]), int(params[1]), str(params[2]))
            return ["ok"], self._set(flowing=1)
        if method == "stop_cf":
            return ["ok"], self._stop_flow()
        if method == "set_default":
            self.default_state = dict(s)
            return ["ok"], {}
        if method == "set_name":
            return ["ok"], self._set(name=str(params[0]))
        if method == "cron_add":
            return ["ok"], self._set(delayoff=int(params[1]))
        if method == "cron_del":
            return ["ok"], self._set(delayoff=0)
        if method == "cron_get":
            return [{"type": 0, "delay": s["delayoff"], "mix": 0}], {}
        if method in ("set_adjust", "set_music"):
            return ["ok"], {}
        raise ValueError("unsupported")

    def _start_flow(self, count: int, action: int, expr: str) -> None:
        values = [int(x) for x in expr.split(",")]
        if len(values) % 4 != 0 or not values:
            raise ValueError("flow expression")
        steps = [values[i:i + 4] for i in range(0, len(values), 4)]
        original = dict(self.state)

        async def run() -> None:
            n = 0
            try:
                while count == 0 or n < count:
                    duration, mode, value, bright = steps[n % len(steps)]
                    await asyncio.sleep(duration / 1000 / SIM_SPEED)
                    changes: dict[str, Any] = {}
                    if mode == 1:
                        changes = self._set(rgb=value, color_mode=1)
                    elif mode == 2:
                        changes = self._set(ct=value, color_mode=2)
                    if mode != 7 and bright > 0:
                        changes |= self._set(bright=bright)
                    await self._notify(changes)
                    n += 1
                changes = self._set(flowing=0)
                if action == 0:
                    changes |= self._set(**{k: original[k] for k in ("bright", "ct", "rgb", "color_mode")})
                elif action == 2:
                    changes |= self._set(power="off")
                await self._notify(changes)
            except asyncio.CancelledError:
                pass

        self._flow_task = asyncio.create_task(run())


SIM_SPEED = 1.0  # fator de aceleração dos fluxos (testes usam valores altos)


class _UDPResponder(asyncio.DatagramProtocol):
    def __init__(self, hub: SimulatorHub):
        self.hub = hub
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport) -> None:  # type: ignore[override]
        self.transport = transport

    def datagram_received(self, data: bytes, addr: tuple) -> None:
        if b"M-SEARCH" not in data or b"wifi_bulb" not in data:
            return
        for bulb in self.hub.bulbs:
            if bulb.running and self.transport is not None:
                self.transport.sendto(bulb.discovery_response(), addr)


class SimulatorHub:
    """Conjunto de lâmpadas simuladas + respondedor UDP de descoberta."""

    def __init__(self, count: int = 4, host: str = "127.0.0.1", udp_port: int = 0, seed: int | None = None):
        self.host = host
        self.udp_port = udp_port
        self.bulbs: list[SimulatedBulb] = []
        rnd = random.Random(seed)
        for i in range(count):
            model, name, support = PRESETS[i % len(PRESETS)]
            if i >= len(PRESETS):
                name = f"{name} {i // len(PRESETS) + 1}"
            bulb_id = f"0x5100{rnd.getrandbits(48):012x}"
            self.bulbs.append(SimulatedBulb(id=bulb_id, model=model, name=name, support=list(support), host=host))
        self._transport: asyncio.DatagramTransport | None = None

    async def start(self) -> None:
        for bulb in self.bulbs:
            await bulb.start()
        loop = asyncio.get_running_loop()
        self._transport, _ = await loop.create_datagram_endpoint(
            lambda: _UDPResponder(self), local_addr=(self.host, self.udp_port))
        self.udp_port = self._transport.get_extra_info("sockname")[1]
        log.info("Simulador iniciado: %d lâmpadas, descoberta UDP em %s:%d", len(self.bulbs), self.host,
                 self.udp_port)

    async def stop(self) -> None:
        for bulb in self.bulbs:
            await bulb.stop()
        if self._transport:
            self._transport.close()
            self._transport = None

    @property
    def discovery_target(self) -> tuple[str, int]:
        return self.host, self.udp_port
