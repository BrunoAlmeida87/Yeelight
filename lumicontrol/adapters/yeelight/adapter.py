"""Adaptador Yeelight (LAN Control) para o núcleo do LumiControl."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ...core.adapter import DeviceAdapter
from ...core.effects import Flow
from ...core.models import (
    STATUS_CONNECTING,
    STATUS_OFFLINE,
    STATUS_ONLINE,
    CommandError,
    Device,
    LightCommand,
)
from ...netinfo import list_interfaces
from . import protocol as p
from .connection import RateLimiter, YeelightConnection
from .discovery import AdvertisementListener, SearchReport, search

if TYPE_CHECKING:
    from ...core.hub import Hub

log = logging.getLogger("lumicontrol.yeelight")

BACKOFF = [1, 2, 5, 10, 20, 30, 60, 120]


@dataclass
class _Op:
    key: str
    calls: list[tuple[str, list[Any]]]
    command: LightCommand | None
    futures: list[asyncio.Future] = field(default_factory=list)


class YeelightHandler:
    """Gerencia conexão, fila de comandos e estado de uma lâmpada."""

    def __init__(self, adapter: YeelightAdapter, device: Device):
        self.adapter = adapter
        self.device = device
        self.conn: YeelightConnection | None = None
        self.queue: list[_Op] = []
        self.queue_event = asyncio.Event()
        self.worker: asyncio.Task | None = None
        self.supervisor: asyncio.Task | None = None
        self.wake = asyncio.Event()
        self.failures = 0
        self.last_update = 0.0
        self.closed = False
        self.rate_limiter = RateLimiter(adapter.rate_limit)

    @property
    def hub(self) -> Hub:
        return self.adapter.hub

    # ------------------------------------------------------------- ciclo de vida
    def start(self) -> None:
        if self.supervisor is None or self.supervisor.done():
            self.supervisor = asyncio.create_task(self._supervise(), name=f"yeelight-sup-{self.device.id}")
        if self.worker is None or self.worker.done():
            self.worker = asyncio.create_task(self._work(), name=f"yeelight-work-{self.device.id}")

    async def stop(self) -> None:
        self.closed = True
        for task in (self.supervisor, self.worker):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        if self.conn is not None:
            await self.conn.close()
            self.conn = None
        for op in self.queue:
            for fut in op.futures:
                if not fut.done():
                    fut.set_exception(CommandError("dispositivo removido", "offline"))
        self.queue.clear()

    def poke(self) -> None:
        """Pede reconexão imediata (ex.: o dispositivo apareceu na descoberta)."""
        self.failures = 0
        self.wake.set()

    async def _supervise(self) -> None:
        dev = self.device
        while not self.closed:
            if self.conn is None or not self.conn.connected:
                self.hub.set_status(dev, STATUS_CONNECTING if self.failures == 0 else dev.status)
                try:
                    conn = YeelightConnection(
                        dev.host, dev.port, on_props=self._on_props, on_close=self._on_close,
                        timeout=self.adapter.timeout, rate_limiter=self.rate_limiter,
                    )
                    await conn.connect()
                    self.conn = conn
                    self.failures = 0
                    await self._refresh()
                    self.hub.set_status(dev, STATUS_ONLINE, error=None)
                    log.info("Conectado a %s (%s:%s)", dev.name, dev.host, dev.port)
                except Exception as exc:  # noqa: BLE001
                    self.failures += 1
                    if self.conn is not None:
                        with contextlib.suppress(Exception):
                            await self.conn.close()
                    self.conn = None
                    self.hub.set_status(dev, STATUS_OFFLINE, error=f"Falha de conexão: {exc}")
                    if self.failures in (1, 5) or self.failures % 20 == 0:
                        log.warning("Não foi possível conectar a %s (%s:%s): %s", dev.name, dev.host, dev.port, exc)
            delay = self.adapter.poll_interval if self.conn and self.conn.connected else \
                BACKOFF[min(self.failures, len(BACKOFF) - 1)]
            self.wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.wake.wait(), timeout=delay)
            # Consulta periódica moderada (somente se não houve notificações recentes)
            if self.conn and self.conn.connected and time.monotonic() - self.last_update >= self.adapter.poll_interval:
                try:
                    await self._refresh()
                except Exception as exc:  # noqa: BLE001
                    log.debug("Falha na consulta periódica de %s: %s", dev.name, exc)

    async def _on_close(self, reason: str) -> None:
        self.conn = None
        if not self.closed:
            log.warning("Conexão perdida com %s: %s", self.device.name, reason)
            self.hub.set_status(self.device, STATUS_OFFLINE, error=reason)
            self.failures = max(self.failures, 1)
            self.wake.set()

    async def _on_props(self, params: dict[str, Any]) -> None:
        self.last_update = time.monotonic()
        state = p.props_to_state(params)
        device_name = state.pop("device_name", None)
        if device_name:
            self.device.device_name = device_name
        if state:
            self.hub.update_state(self.device, state, source="device")

    async def _refresh(self) -> None:
        conn = self.conn
        if conn is None:
            raise CommandError("dispositivo não conectado", "offline")
        result = await conn.send("get_prop", list(p.STATE_PROPS))
        props = {name: result[i] for i, name in enumerate(p.STATE_PROPS) if i < len(result)}
        self.device.latency_ms = conn.last_rtt_ms
        await self._on_props(props)

    # ------------------------------------------------------------- fila de comandos
    def enqueue(self, key: str, calls: list[tuple[str, list[Any]]], command: LightCommand | None = None
                ) -> asyncio.Future:
        fut = asyncio.get_running_loop().create_future()
        if key:
            for op in self.queue:
                if op.key == key:
                    # Coalescência: substitui o comando pendente pelo mais recente
                    op.calls, op.command = calls, command
                    op.futures.append(fut)
                    return fut
        self.queue.append(_Op(key, calls, command, [fut]))
        self.device.pending = len(self.queue)
        self.queue_event.set()
        return fut

    async def _work(self) -> None:
        while not self.closed:
            await self.queue_event.wait()
            while self.queue:
                op = self.queue.pop(0)
                try:
                    await self._execute(op)
                    for fut in op.futures:
                        if not fut.done():
                            fut.set_result(True)
                except Exception as exc:  # noqa: BLE001
                    err = exc if isinstance(exc, CommandError) else _to_command_error(exc)
                    for fut in op.futures:
                        if not fut.done():
                            fut.set_exception(err)
                self.device.pending = len(self.queue)
            self.queue_event.clear()

    async def _execute(self, op: _Op) -> None:
        conn = self.conn
        if conn is None or not conn.connected:
            raise CommandError("dispositivo offline ou desconectado", "offline")
        for method, params in op.calls:
            if method != "get_prop" and method not in self.device.support and self.device.support:
                raise CommandError(f"o dispositivo não suporta {method}", "unsupported")
            result = await conn.send(method, params)
            self.device.latency_ms = conn.last_rtt_ms
            if method == "get_prop":
                continue
            if result and result[0] != "ok":
                raise CommandError(f"resposta inesperada para {method}: {result}")
            # Confirmação recebida: aplica o efeito esperado do comando ao estado
            confirmed = _expected_state(method, params, self.device)
            if confirmed:
                self.last_update = time.monotonic()
                self.hub.update_state(self.device, confirmed, source="confirm")


def _to_command_error(exc: Exception) -> CommandError:
    if isinstance(exc, TimeoutError):
        return CommandError(str(exc) or "tempo esgotado", "timeout")
    if isinstance(exc, ConnectionError | OSError):
        return CommandError(f"falha de comunicação: {exc}", "offline")
    if isinstance(exc, p.ProtocolError):
        msg = str(exc)
        kind = "unsupported" if "support" in msg.lower() else "error"
        return CommandError(f"o dispositivo recusou o comando: {msg}", kind)
    return CommandError(str(exc))


def _expected_state(method: str, params: list[Any], device: Device) -> dict[str, Any]:
    if method == "set_power":
        st: dict[str, Any] = {"power": params[0] == "on"}
        if params[0] == "on" and len(params) > 3:
            mode = {p.POWER_MODE_CT: "ct", p.POWER_MODE_RGB: "rgb", p.POWER_MODE_HSV: "hsv"}.get(params[3])
            if mode:
                st["color_mode"] = mode
        return st
    if method == "toggle":
        return {"power": not device.state.get("power", False)}
    if method == "set_bright":
        return {"brightness": int(params[0])}
    if method == "set_ct_abx":
        return {"color_temp": int(params[0]), "color_mode": "ct", "flowing": False}
    if method == "set_rgb":
        return {"rgb": p.rgb_to_hex(*p.int_to_rgb(params[0])), "color_mode": "rgb", "flowing": False}
    if method == "set_hsv":
        return {"hue": int(params[0]), "saturation": int(params[1]), "color_mode": "hsv", "flowing": False}
    if method == "set_scene":
        kind = params[0]
        if kind == "color":
            return {"power": True, "rgb": p.rgb_to_hex(*p.int_to_rgb(params[1])), "brightness": int(params[2]),
                    "color_mode": "rgb", "flowing": False}
        if kind == "ct":
            return {"power": True, "color_temp": int(params[1]), "brightness": int(params[2]), "color_mode": "ct",
                    "flowing": False}
        if kind == "hsv":
            return {"power": True, "hue": int(params[1]), "saturation": int(params[2]),
                    "brightness": int(params[3]), "color_mode": "hsv", "flowing": False}
        return {"power": True}
    if method == "start_cf":
        return {"flowing": True, "power": True}
    if method == "stop_cf":
        return {"flowing": False}
    return {}


def build_calls(device: Device, cmd: LightCommand) -> list[tuple[str, list[Any]]]:
    """Traduz um :class:`LightCommand` para chamadas do protocolo Yeelight."""
    calls: list[tuple[str, list[Any]]] = []
    effect, duration = p.effect_params(cmd.transition_ms if cmd.transition_ms is not None else 400)
    is_on = bool(device.state.get("power"))
    supports = set(device.support) if device.support else set(p.METHOD_CAPABILITIES)

    def need(method: str) -> None:
        if method not in supports:
            cap = p.METHOD_CAPABILITIES.get(method, method)
            raise CommandError(f"recurso não suportado por este modelo ({cap})", "unsupported")

    if cmd.toggle:
        need("toggle")
        return [("toggle", [])]

    if cmd.power is False:
        need("set_power")
        return [("set_power", ["off", effect, duration])]

    ct = None
    if cmd.color_temp is not None:
        need("set_ct_abx")
        ct = int(p.clamp(cmd.color_temp, device.ct_min, device.ct_max))
    if cmd.rgb is not None:
        need("set_rgb")
    if cmd.hue is not None:
        need("set_hsv")
    if cmd.brightness is not None:
        need("set_bright")

    turning_on = cmd.power is True or (not is_on and (cmd.brightness is not None or cmd.sets_color()))
    if turning_on and not is_on:
        bright = cmd.brightness or int(device.state.get("brightness") or 100)
        # set_scene liga e ajusta cor + brilho de uma vez (sem "piscar" no estado antigo)
        if "set_scene" in supports and (cmd.transition_ms or 0) <= 600 and cmd.sets_color():
            if ct is not None:
                return [("set_scene", ["ct", ct, bright])]
            if cmd.rgb is not None:
                return [("set_scene", ["color", p.rgb_to_int(*p.hex_to_rgb(cmd.rgb)), bright])]
            return [("set_scene", ["hsv", cmd.hue, cmd.saturation, bright])]
        need("set_power")
        params: list[Any] = ["on", effect, duration]
        if ct is not None:
            params.append(p.POWER_MODE_CT)
        elif cmd.rgb is not None:
            params.append(p.POWER_MODE_RGB)
        elif cmd.hue is not None:
            params.append(p.POWER_MODE_HSV)
        calls.append(("set_power", params))
    elif cmd.power is True and not calls and not cmd.sets_color() and cmd.brightness is None:
        need("set_power")
        calls.append(("set_power", ["on", effect, duration]))

    if ct is not None:
        calls.append(("set_ct_abx", [ct, effect, duration]))
    elif cmd.rgb is not None:
        calls.append(("set_rgb", [p.rgb_to_int(*p.hex_to_rgb(cmd.rgb)), effect, duration]))
    elif cmd.hue is not None:
        calls.append(("set_hsv", [cmd.hue, cmd.saturation, effect, duration]))
    if cmd.brightness is not None:
        calls.append(("set_bright", [cmd.brightness, effect, duration]))
    if not calls:
        raise CommandError("comando vazio", "error")
    return calls


def flow_to_params(device: Device, flow: Flow) -> list[Any]:
    steps = []
    for s in flow.steps:
        if s.kind == "sleep":
            mode, value = p.FLOW_MODE_SLEEP, 0
        elif s.kind == "rgb" and device.has("rgb"):
            mode, value = p.FLOW_MODE_COLOR, s.value
        else:
            mode = p.FLOW_MODE_CT
            value = int(p.clamp(s.value if s.kind == "ct" else 2700, device.ct_min, device.ct_max))
        steps.append(p.FlowStep(s.duration_ms, mode, value, s.brightness))
    action = {"recover": p.CF_ACTION_RECOVER, "stay": p.CF_ACTION_STAY, "off": p.CF_ACTION_OFF}[flow.end]
    count = flow.loops * len(steps) if flow.loops else 0
    return [count, action, p.encode_flow(steps)]


class YeelightAdapter(DeviceAdapter):
    name = "yeelight"
    title = "Yeelight (LAN Control)"

    def __init__(self, hub: Hub, options: dict[str, Any] | None = None):
        super().__init__(hub, options)
        opts = self.options
        self.timeout = float(opts.get("timeout", 5.0))
        self.poll_interval = float(opts.get("poll_interval", 60.0))
        self.rate_limit = int(opts.get("rate_limit_per_minute", 55))
        self.discovery_interval = float(opts.get("discovery_interval", 300.0))
        self.search_timeout = float(opts.get("search_timeout", 3.0))
        self.listen_advertisements = bool(opts.get("listen_advertisements", True))
        self.unicast_targets: list[tuple[str, int]] = list(opts.get("unicast_targets", []))
        self.multicast = bool(opts.get("multicast", True))
        self.handlers: dict[str, YeelightHandler] = {}
        self.listener: AdvertisementListener | None = None
        self._discovery_task: asyncio.Task | None = None
        self.last_search: SearchReport | None = None
        self.last_search_at: float | None = None
        self._search_lock = asyncio.Lock()

    # ------------------------------------------------------------------ interfaces
    def interface_ips(self) -> list[str]:
        selected = self.hub.settings.get("network_interface") or "auto"
        ifaces = [i for i in list_interfaces() if i.usable]
        if selected != "auto":
            chosen = [i.ip for i in ifaces if i.ip == selected]
            if chosen:
                return chosen
        private = [i.ip for i in ifaces if i.private]
        return private or [i.ip for i in ifaces]

    # ------------------------------------------------------------------ ciclo de vida
    async def start(self) -> None:
        for device in self.hub.devices.values():
            if device.adapter == self.name:
                self._handler(device).start()
        if self.listen_advertisements and self.multicast:
            self.listener = AdvertisementListener(self._on_advertisement, self.interface_ips())
            await self.listener.start()
        self._discovery_task = asyncio.create_task(self._discovery_loop(), name="yeelight-discovery")

    async def stop(self) -> None:
        if self._discovery_task:
            self._discovery_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._discovery_task
        if self.listener:
            self.listener.stop()
        await asyncio.gather(*(h.stop() for h in self.handlers.values()), return_exceptions=True)
        self.handlers.clear()

    async def _discovery_loop(self) -> None:
        await asyncio.sleep(0.2)
        while True:
            try:
                await self.discover(self.search_timeout)
            except Exception:  # noqa: BLE001
                log.exception("Falha na descoberta periódica")
            await asyncio.sleep(self.discovery_interval)

    def _handler(self, device: Device) -> YeelightHandler:
        h = self.handlers.get(device.id)
        if h is None or h.device is not device:
            h = YeelightHandler(self, device)
            self.handlers[device.id] = h
        return h

    def _on_advertisement(self, info: p.DiscoveryInfo) -> None:
        self._ingest(info)

    def _ingest(self, info: p.DiscoveryInfo) -> Device:
        device_id = f"{self.name}:{info.id}"
        ct_min, ct_max = p.ct_range_for_model(info.model)
        caps = info.capabilities
        if "color_temp" not in caps:
            ct_min = ct_max = 2700
        device, created, moved = self.hub.upsert_device(
            device_id,
            adapter=self.name,
            native_id=info.id,
            host=info.host,
            port=info.port,
            model=info.model,
            firmware=info.fw_ver,
            support=info.support,
            capabilities=caps,
            ct_min=ct_min,
            ct_max=ct_max,
            device_name=info.name,
            simulated=info.simulated,
            default_name=info.name or _friendly_model(info.model),
        )
        handler = self._handler(device)
        if created:
            initial = p.props_to_state(info.props)
            initial.pop("device_name", None)
            if initial:
                self.hub.update_state(device, initial, source="discovery")
            handler.start()
        elif moved:
            log.info("%s mudou de endereço para %s:%s — reconectando", device.name, info.host, info.port)
            if handler.conn is not None:
                asyncio.create_task(handler.conn.close())
                handler.conn = None
            handler.poke()
        elif not device.online:
            handler.poke()
        handler.start()
        return device

    # ------------------------------------------------------------------ API do adaptador
    async def discover(self, timeout: float = 3.0) -> dict[str, Any]:
        async with self._search_lock:
            report = await search(
                self.interface_ips() if self.multicast else None,
                timeout=timeout,
                unicast_targets=self.unicast_targets,
                multicast=self.multicast,
            )
            self.last_search = report
            self.last_search_at = time.time()
        found = []
        for info in report.devices.values():
            device = self._ingest(info)
            found.append(device.id)
        self.hub.events.publish("discovery", {"adapter": self.name, "found": found, "at": self.last_search_at})
        return {"found": found, "responses": report.responses, "sent": report.sent,
                "duration_ms": round(report.duration_ms)}

    async def add_manual(self, host: str, port: int | None = None) -> Device:
        port = port or p.DEFAULT_CONTROL_PORT
        # 1) Busca unicast direta: obtém id, modelo e capacidades oficiais
        report = await search(None, timeout=2.0, unicast_targets=[(host, p.DISCOVERY_PORT)], multicast=False)
        for info in report.devices.values():
            if info.host == host:
                device = self._ingest(info)
                self.hub.mark_manual(device)
                return device
        # 2) Fallback: conexão TCP + get_prop (sem identificador oficial)
        conn = YeelightConnection(host, port, timeout=self.timeout)
        try:
            await conn.connect()
            result = await conn.send("get_prop", list(p.STATE_PROPS))
        except Exception as exc:  # noqa: BLE001
            raise CommandError(
                f"Nenhum dispositivo Yeelight respondeu em {host}:{port}. Verifique o IP e se o "
                f"'Controle LAN' está ativado no app Yeelight. ({exc})", "offline") from exc
        finally:
            await conn.close()
        props = {name: result[i] for i, name in enumerate(p.STATE_PROPS) if i < len(result)}
        support = ["get_prop", "set_power", "toggle", "set_bright"]
        if props.get("ct"):
            support.append("set_ct_abx")
        if props.get("rgb"):
            support += ["set_rgb", "set_hsv"]
        info = p.DiscoveryInfo(id=f"manual-{host.replace('.', '-')}", host=host, port=port,
                               model="unknown", support=support, name=props.get("name") or "", props=props)
        device = self._ingest(info)
        self.hub.mark_manual(device)
        return device

    def _get(self, device: Device) -> YeelightHandler:
        h = self.handlers.get(device.id)
        if h is None:
            h = self._handler(device)
            h.start()
        return h

    async def _run(self, device: Device, key: str, calls: list[tuple[str, list[Any]]],
                   command: LightCommand | None = None) -> None:
        handler = self._get(device)
        if handler.conn is None or not handler.conn.connected:
            raise CommandError("dispositivo offline", "offline")
        fut = handler.enqueue(key, calls, command)
        try:
            await asyncio.wait_for(fut, timeout=self.timeout * (len(calls) + 1) + 70)
        except TimeoutError as exc:
            raise CommandError("tempo esgotado aguardando o dispositivo", "timeout") from exc

    async def apply(self, device: Device, command: LightCommand) -> None:
        calls = build_calls(device, command)
        await self._run(device, "cmd:" + command.coalesce_key() if command.coalesce_key() else "", calls, command)

    async def run_flow(self, device: Device, flow: Flow) -> None:
        if "start_cf" not in device.support:
            raise CommandError("este modelo não suporta efeitos (start_cf)", "unsupported")
        calls: list[tuple[str, list[Any]]] = []
        if not device.state.get("power"):
            calls.append(("set_power", ["on", "smooth", 300]))
        calls.append(("start_cf", flow_to_params(device, flow)))
        await self._run(device, "", calls)

    async def stop_flow(self, device: Device) -> None:
        await self._run(device, "", [("stop_cf", [])])

    async def refresh(self, device: Device) -> None:
        handler = self._get(device)
        if handler.conn is None:
            raise CommandError("dispositivo offline", "offline")
        await handler._refresh()

    async def set_name(self, device: Device, name: str) -> None:
        await self._run(device, "", [("set_name", [name])])
        device.device_name = name

    async def set_default(self, device: Device) -> None:
        await self._run(device, "", [("set_default", [])])

    async def connect(self, device: Device) -> None:
        self._get(device).poke()

    async def forget(self, device: Device) -> None:
        h = self.handlers.pop(device.id, None)
        if h is not None:
            await h.stop()

    async def rekeyed(self, old_id: str, device: Device) -> None:
        h = self.handlers.pop(old_id, None)
        if h is not None:
            h.device = device
            self.handlers[device.id] = h

    async def diagnose(self, device: Device) -> dict[str, Any]:
        """Testa TCP e tempo de resposta usando uma conexão temporária."""
        result: dict[str, Any] = {"host": device.host, "port": device.port}
        t0 = time.monotonic()
        conn = YeelightConnection(device.host, device.port, timeout=3.0, rate_limiter=RateLimiter(5))
        try:
            await conn.connect()
            result["tcp_ok"] = True
            result["tcp_connect_ms"] = round((time.monotonic() - t0) * 1000, 1)
            res = await conn.send("get_prop", ["power", "bright"])
            result["command_ok"] = True
            result["response_ms"] = round(conn.last_rtt_ms or 0, 1)
            result["sample"] = res
        except Exception as exc:  # noqa: BLE001
            result.setdefault("tcp_ok", False)
            result["command_ok"] = False
            result["error"] = str(exc) or exc.__class__.__name__
        finally:
            await conn.close()
        return result

    def status(self) -> dict[str, Any]:
        return {
            "listener": {
                "active": bool(self.listener and self.listener.transport),
                "error": self.listener.error if self.listener else ("desativado" if not self.multicast else None),
                "received": self.listener.received if self.listener else 0,
            },
            "last_search_at": self.last_search_at,
            "last_search": {
                "responses": self.last_search.responses,
                "found": len(self.last_search.devices),
                "sent": self.last_search.sent,
                "first_response_ms": self.last_search.first_response_ms,
            } if self.last_search else None,
            "interfaces": self.interface_ips() if self.multicast else [],
            "rate_limit_per_minute": self.rate_limit,
            "poll_interval": self.poll_interval,
        }


def _friendly_model(model: str) -> str:
    m = (model or "").lower()
    if m.startswith("ceil"):
        return "Luminária de teto"
    if m.startswith("strip") or m.startswith("stripe"):
        return "Fita LED"
    if m.startswith("bslamp"):
        return "Abajur"
    if m.startswith("desklamp") or m.startswith("lamp"):
        return "Luminária de mesa"
    if m.startswith("color"):
        return "Lâmpada colorida"
    if m.startswith("mono") or m.startswith("ct"):
        return "Lâmpada branca"
    return "Lâmpada Yeelight"
