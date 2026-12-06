"""Hub: registro de dispositivos, estado, comandos coletivos, cenas e efeitos."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Any

from ..config import Settings
from ..db import Database
from .adapter import DeviceAdapter
from .effects import EFFECTS, build_flow
from .events import EventBus
from .models import (
    STATUS_OFFLINE,
    STATUS_ONLINE,
    CommandError,
    Device,
    EffectCommand,
    LightCommand,
    Target,
)

log = logging.getLogger("lumicontrol.hub")

STATE_KEYS = ("power", "brightness", "color_temp", "rgb", "hue", "saturation", "color_mode", "flowing",
              "delay_off_min", "music")


class Hub:
    def __init__(self, db: Database, settings: Settings, events: EventBus | None = None):
        self.db = db
        self.settings = settings
        self.events = events or EventBus()
        self.adapters: dict[str, DeviceAdapter] = {}
        self.devices: dict[str, Device] = {}
        self._dirty: set[str] = set()
        self._flush_task: asyncio.Task | None = None
        self._ramps: dict[str, asyncio.Task] = {}
        self.started_at = time.time()
        self._load()

    # ------------------------------------------------------------------ inicialização
    def _load(self) -> None:
        for row in self.db.load_devices():
            dev = Device(
                id=row["id"], adapter=row["adapter"], native_id=row["native_id"], name=row["name"],
                model=row["model"], firmware=row["firmware"], host=row["host"], port=row["port"],
                support=row["support"], capabilities=row["capabilities"], ct_min=row["ct_min"],
                ct_max=row["ct_max"], device_name=row["device_name"], simulated=row["simulated"],
                manual=row["manual"], room_id=row["room_id"], favorite=row["favorite"], position=row["position"],
                state={k: v for k, v in row["last_state"].items() if k in STATE_KEYS},
                last_seen=row["last_seen"], created_at=row["created_at"],
            )
            self.devices[dev.id] = dev

    def register_adapter(self, adapter: DeviceAdapter) -> None:
        self.adapters[adapter.name] = adapter

    async def start(self) -> None:
        for adapter in self.adapters.values():
            try:
                await adapter.start()
            except Exception:  # noqa: BLE001
                log.exception("Falha ao iniciar o adaptador %s", adapter.name)
        self._flush_task = asyncio.create_task(self._flush_loop(), name="hub-flush")

    async def stop(self) -> None:
        for task in list(self._ramps.values()):
            task.cancel()
        if self._flush_task:
            self._flush_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._flush_task
        for adapter in self.adapters.values():
            with contextlib.suppress(Exception):
                await adapter.stop()
        self.flush()

    async def _flush_loop(self) -> None:
        while True:
            await asyncio.sleep(5)
            self.flush()

    def flush(self) -> None:
        dirty, self._dirty = self._dirty, set()
        for device_id in dirty:
            dev = self.devices.get(device_id)
            if dev is not None:
                self.db.save_device_state(dev.id, dev.state, dev.last_seen)

    # ------------------------------------------------------------------ registro de dispositivos
    def upsert_device(self, device_id: str, *, default_name: str, **fields: Any) -> tuple[Device, bool, bool]:
        """Cria ou atualiza um dispositivo descoberto. Retorna (device, criado, endereço_mudou)."""
        dev = self.devices.get(device_id)
        created = moved = False
        if dev is None:
            # Dispositivo cadastrado manualmente sem id oficial e agora descoberto: migra o registro
            for other in list(self.devices.values()):
                if other.native_id.startswith("manual-") and other.host == fields.get("host") \
                        and other.adapter == fields.get("adapter"):
                    dev = self._rekey(other, device_id, fields.get("native_id", other.native_id))
                    break
        if dev is None:
            dev = Device(id=device_id, name=default_name, position=len(self.devices), **fields)
            self.devices[device_id] = dev
            created = True
            log.info("Novo dispositivo: %s (%s, %s:%s)%s", dev.name, dev.model, dev.host, dev.port,
                     " [SIMULADO]" if dev.simulated else "")
        else:
            moved = (fields.get("host"), fields.get("port")) != (dev.host, dev.port)
            for key, value in fields.items():
                if key == "device_name" and not value:
                    continue
                if key == "support" and not value:
                    continue
                setattr(dev, key, value)
        dev.last_seen = time.time()
        self.db.save_device(dev)
        self.events.publish("device_added" if created else "device_updated", dev.to_dict())
        return dev, created, moved

    def _rekey(self, dev: Device, new_id: str, native_id: str) -> Device:
        old_id = dev.id
        log.info("Associando cadastro manual %s ao identificador oficial %s", old_id, new_id)
        self.db.rename_device_id(old_id, new_id)
        self.devices.pop(old_id, None)
        dev.id = new_id
        dev.native_id = native_id
        self.devices[new_id] = dev
        adapter = self.adapters.get(dev.adapter)
        if adapter is not None and hasattr(adapter, "rekeyed"):
            asyncio.create_task(adapter.rekeyed(old_id, dev))
        self.events.publish("device_removed", {"id": old_id})
        return dev

    def mark_manual(self, dev: Device) -> None:
        if not dev.manual:
            dev.manual = True
            self.db.save_device(dev)

    def set_status(self, dev: Device, status: str, error: str | None | Any = ...) -> None:
        changed = dev.status != status
        dev.status = status
        if error is not ...:
            changed = changed or dev.last_error != error
            dev.last_error = error
        if status == STATUS_ONLINE:
            dev.last_seen = time.time()
        if changed:
            self.events.publish("device_updated", dev.to_dict())

    def update_state(self, dev: Device, changes: dict[str, Any], source: str = "device") -> None:
        changes = {k: v for k, v in changes.items() if k in STATE_KEYS}
        diff = {k: v for k, v in changes.items() if dev.state.get(k) != v}
        if changes.get("flowing") is False and dev.effect:
            dev.effect = None
            diff["flowing"] = False
        if not diff:
            return
        dev.state.update(diff)
        dev.last_seen = time.time()
        self._dirty.add(dev.id)
        self.events.publish("device_state", {"id": dev.id, "state": dev.state, "changes": diff, "source": source,
                                             "effect": dev.effect})

    def get(self, device_id: str) -> Device:
        dev = self.devices.get(device_id)
        if dev is None:
            raise KeyError(device_id)
        return dev

    def adapter_for(self, dev: Device) -> DeviceAdapter:
        adapter = self.adapters.get(dev.adapter)
        if adapter is None:
            raise CommandError(f"adaptador '{dev.adapter}' indisponível", "unsupported")
        return adapter

    def save(self, dev: Device) -> None:
        self.db.save_device(dev)
        self.events.publish("device_updated", dev.to_dict())

    async def remove_device(self, device_id: str) -> None:
        dev = self.get(device_id)
        adapter = self.adapters.get(dev.adapter)
        if adapter is not None:
            await adapter.forget(dev)
        self.devices.pop(device_id, None)
        self.db.delete_device(device_id)
        self.events.publish("device_removed", {"id": device_id})

    # ------------------------------------------------------------------ descoberta
    async def discover(self, timeout: float = 3.0) -> dict[str, Any]:
        results = {}
        for adapter in self.adapters.values():
            try:
                results[adapter.name] = await adapter.discover(timeout)
            except Exception as exc:  # noqa: BLE001
                log.exception("Falha na descoberta (%s)", adapter.name)
                results[adapter.name] = {"error": str(exc)}
        return results

    # ------------------------------------------------------------------ alvos
    def resolve(self, target: Target) -> list[Device]:
        if target.type == "all":
            devs = list(self.devices.values())
        elif target.type == "favorites":
            devs = [d for d in self.devices.values() if d.favorite]
        elif target.type == "room":
            devs = [d for d in self.devices.values() if d.room_id == target.id]
        elif target.type == "group":
            group = next((g for g in self.db.list_groups() if g["id"] == target.id), None)
            ids = group["device_ids"] if group else []
            devs = [self.devices[i] for i in ids if i in self.devices]
        else:
            devs = [self.devices[i] for i in target.ids if i in self.devices]
        return sorted(devs, key=lambda d: (d.position, d.name))

    # ------------------------------------------------------------------ comandos
    def _cancel_ramp(self, device_id: str) -> None:
        task = self._ramps.pop(device_id, None)
        if task is not None:
            task.cancel()

    async def command(self, dev: Device, cmd: LightCommand, *, keep_ramp: bool = False) -> dict[str, Any]:
        """Executa um comando em um dispositivo. Nunca lança exceção: devolve o resultado."""
        if not keep_ramp:
            self._cancel_ramp(dev.id)
        if cmd.transition_ms is None:
            cmd = cmd.model_copy(update={"transition_ms": int(self.settings.get("default_transition_ms", 400))})
        started = time.monotonic()
        try:
            if dev.status != STATUS_ONLINE:
                raise CommandError("dispositivo offline", "offline")
            await self.adapter_for(dev).apply(dev, cmd)
            dev.effect = None if cmd.sets_color() or cmd.power is False else dev.effect
            result = {"id": dev.id, "ok": True, "state": dev.state,
                      "elapsed_ms": round((time.monotonic() - started) * 1000)}
        except CommandError as exc:
            result = {"id": dev.id, "ok": False, "error": str(exc), "kind": exc.kind}
        except Exception as exc:  # noqa: BLE001
            log.exception("Erro inesperado ao comandar %s", dev.name)
            result = {"id": dev.id, "ok": False, "error": str(exc), "kind": "error"}
        if not result["ok"]:
            log.warning("Comando para %s falhou: %s", dev.name, result["error"])
        self.events.publish("command_result", result)
        return result

    async def command_many(self, devices: list[Device], cmd: LightCommand | dict[str, LightCommand]) -> dict[str, Any]:
        """Envia comandos em paralelo; falhas individuais não interrompem os demais."""
        if not devices:
            return {"ok": True, "results": [], "succeeded": 0, "failed": 0}

        async def run(dev: Device) -> dict[str, Any]:
            c = cmd[dev.id] if isinstance(cmd, dict) else cmd
            return await self.command(dev, self._adapt(dev, c))

        results = await asyncio.gather(*(run(d) for d in devices))
        failed = sum(1 for r in results if not r["ok"])
        return {"ok": failed == 0, "results": results, "succeeded": len(results) - failed, "failed": failed}

    @staticmethod
    def _adapt(dev: Device, cmd: LightCommand) -> LightCommand:
        """Ajusta um comando coletivo às capacidades de cada dispositivo."""
        update: dict[str, Any] = {}
        if cmd.rgb is not None and not dev.has("rgb"):
            update["rgb"] = None
            if dev.has("color_temp"):
                update["color_temp"] = dev.ct_min
        if cmd.hue is not None and not dev.has("hsv"):
            update["hue"] = update["saturation"] = None
        if cmd.color_temp is not None and not dev.has("color_temp"):
            update["color_temp"] = None
        if cmd.brightness is not None and not dev.has("brightness"):
            update["brightness"] = None
        if not update:
            return cmd
        data = cmd.model_dump()
        data.update(update)
        adapted = LightCommand.model_construct(**data)
        if adapted.is_empty() and (cmd.brightness is not None or cmd.sets_color()):
            adapted = LightCommand(power=True, transition_ms=cmd.transition_ms)
        return adapted

    async def command_target(self, target: Target, cmd: LightCommand) -> dict[str, Any]:
        devices = self.resolve(target)
        if cmd.toggle:
            # Alternância coletiva: se algum estiver ligado, desliga todos; senão liga todos
            any_on = any(d.state.get("power") for d in devices if d.online)
            cmd = LightCommand(power=not any_on, transition_ms=cmd.transition_ms)
        return await self.command_many(devices, cmd)

    # ------------------------------------------------------------------ efeitos
    async def effect(self, dev: Device, eff: EffectCommand) -> dict[str, Any]:
        self._cancel_ramp(dev.id)
        try:
            if dev.status != STATUS_ONLINE:
                raise CommandError("dispositivo offline", "offline")
            if eff.effect == "stop":
                await self.adapter_for(dev).stop_flow(dev)
                dev.effect = None
            else:
                flow = build_flow(dev, eff.effect, duration_s=eff.duration_s, brightness=eff.brightness,
                                  color=eff.color, loops=eff.loops)
                if dev.has("flow"):
                    await self.adapter_for(dev).run_flow(dev, flow)
                elif eff.effect in ("sunrise", "sunset", "fade_off"):
                    self._ramps[dev.id] = asyncio.create_task(self._ramp_fallback(dev, eff))
                else:
                    raise CommandError("este modelo não suporta efeitos de luz", "unsupported")
                dev.effect = eff.effect
            self.events.publish("device_state", {"id": dev.id, "state": dev.state, "changes": {},
                                                 "source": "effect", "effect": dev.effect})
            result = {"id": dev.id, "ok": True, "effect": dev.effect}
        except (CommandError, ValueError) as exc:
            kind = exc.kind if isinstance(exc, CommandError) else "error"
            result = {"id": dev.id, "ok": False, "error": str(exc), "kind": kind}
        self.events.publish("command_result", result)
        return result

    async def effect_many(self, devices: list[Device], eff: EffectCommand) -> dict[str, Any]:
        results = await asyncio.gather(*(self.effect(d, eff) for d in devices))
        failed = sum(1 for r in results if not r["ok"])
        return {"ok": failed == 0, "results": results, "succeeded": len(results) - failed, "failed": failed}

    async def _ramp_fallback(self, dev: Device, eff: EffectCommand) -> None:
        """Rampa executada pelo servidor (dispositivos sem fluxo de cor)."""
        info = EFFECTS[eff.effect]
        duration = eff.duration_s or info.default_duration_s or 600
        try:
            if eff.effect == "sunrise":
                await self.command(dev, LightCommand(power=True, brightness=1, transition_ms=0), keep_ramp=True)
                await self._ramp_steps(dev, eff.brightness or 100, duration)
            else:
                await self._ramp_steps(dev, 1, duration)
                await self.command(dev, LightCommand(power=False, transition_ms=1000), keep_ramp=True)
        except asyncio.CancelledError:
            pass
        finally:
            dev.effect = None
            self._ramps.pop(dev.id, None)

    async def _ramp_steps(self, dev: Device, to_brightness: int, duration_s: float) -> dict[str, Any]:
        start_b = int(dev.state.get("brightness") or 1) if dev.state.get("power") else 1
        steps = max(1, min(120, int(duration_s // 30)))
        interval = duration_s / steps
        result: dict[str, Any] = {"id": dev.id, "ok": True}
        for i in range(1, steps + 1):
            b = max(1, min(100, round(start_b + (to_brightness - start_b) * i / steps)))
            result = await self.command(dev, LightCommand(brightness=b, transition_ms=int(interval * 1000)),
                                        keep_ramp=True)
            await asyncio.sleep(interval)
        return result

    async def ramp(self, dev: Device, to_brightness: int, duration_s: int) -> dict[str, Any]:
        """Altera a intensidade progressivamente (executado pelo servidor; funciona em qualquer modelo)."""
        self._cancel_ramp(dev.id)
        task = asyncio.create_task(self._ramp_steps(dev, to_brightness, duration_s))
        self._ramps[dev.id] = task
        try:
            return await task
        except asyncio.CancelledError:
            return {"id": dev.id, "ok": False, "error": "rampa interrompida por outro comando", "kind": "error"}
        finally:
            if self._ramps.get(dev.id) is task:
                self._ramps.pop(dev.id, None)

    # ------------------------------------------------------------------ cenas
    def snapshot(self, devices: list[Device]) -> dict[str, dict[str, Any]]:
        snap = {}
        for d in devices:
            st = d.state
            entry: dict[str, Any] = {"power": bool(st.get("power"))}
            if st.get("power"):
                if st.get("brightness"):
                    entry["brightness"] = st["brightness"]
                mode = st.get("color_mode")
                if mode == "rgb" and st.get("rgb") and d.has("rgb"):
                    entry["rgb"] = st["rgb"]
                elif mode == "hsv" and st.get("hue") is not None and d.has("hsv"):
                    entry["hue"], entry["saturation"] = st["hue"], st.get("saturation", 100)
                elif st.get("color_temp") and d.has("color_temp"):
                    entry["color_temp"] = st["color_temp"]
            snap[d.id] = entry
        return snap

    async def apply_scene(self, scene: dict[str, Any]) -> dict[str, Any]:
        transition = int(scene.get("transition_ms", 800))
        target = Target(**(scene.get("target") or {"type": "all"}))
        device_states: dict[str, dict] = scene.get("device_states") or {}
        default = scene.get("default_state")
        devices = self.resolve(target)
        if target.type == "all" and device_states and not default:
            devices = [self.devices[i] for i in device_states if i in self.devices]
        commands: dict[str, LightCommand] = {}
        effects: dict[str, EffectCommand] = {}
        for d in devices:
            entry = device_states.get(d.id) or default
            if not entry:
                continue
            entry = dict(entry)
            effect = entry.pop("effect", None)
            if effect and not d.has("flow") and effect not in ("sunrise", "sunset", "fade_off"):
                # modelo sem efeitos: aproxima com um estado estático
                commands[d.id] = LightCommand(power=True, brightness=entry.get("brightness") or 100,
                                              transition_ms=transition)
                continue
            if effect:
                effects[d.id] = EffectCommand(effect=effect, duration_s=entry.get("duration_s"),
                                              brightness=entry.get("brightness"))
                continue
            entry.pop("duration_s", None)
            entry.setdefault("transition_ms", entry.pop("transition", transition))
            try:
                commands[d.id] = LightCommand(**entry)
            except ValueError as exc:
                log.warning("Estado inválido na cena %s para %s: %s", scene.get("name"), d.name, exc)
        targets = [self.devices[i] for i in commands]
        result = await self.command_many(targets, commands)
        if effects:
            eff_results = await asyncio.gather(*(self.effect(self.devices[i], e) for i, e in effects.items()))
            result["results"] += eff_results
            failed = sum(1 for r in eff_results if not r["ok"])
            result["failed"] += failed
            result["succeeded"] += len(eff_results) - failed
            result["ok"] = result["failed"] == 0
        self.events.publish("scene_applied", {"id": scene.get("id"), "name": scene.get("name"),
                                              "ok": result["ok"], "failed": result["failed"]})
        return result

    # ------------------------------------------------------------------ resumo
    def summary(self) -> dict[str, Any]:
        devs = list(self.devices.values())
        return {
            "total": len(devs),
            "online": sum(1 for d in devs if d.status == STATUS_ONLINE),
            "offline": sum(1 for d in devs if d.status == STATUS_OFFLINE),
            "on": sum(1 for d in devs if d.status == STATUS_ONLINE and d.state.get("power")),
            "simulated": sum(1 for d in devs if d.simulated),
        }
