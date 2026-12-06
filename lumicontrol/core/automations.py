"""Motor de automações (agendamentos, temporizadores e sequências).

As automações ficam no banco local e voltam a funcionar quando o servidor é
reiniciado. Elas só são executadas enquanto o servidor LumiControl estiver em
execução: horários perdidos com o servidor desligado não são executados depois
(exceto se o atraso for menor que ``GRACE_SECONDS``).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from datetime import datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator

from .effects import EFFECTS
from .hub import Hub
from .models import EffectCommand, LightCommand, Target

log = logging.getLogger("lumicontrol.automations")

GRACE_SECONDS = 90


# ---------------------------------------------------------------------- validação
class TimeTrigger(BaseModel):
    type: Literal["time"] = "time"
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    days: list[int] = Field(default_factory=lambda: list(range(7)))  # 0 = segunda

    @field_validator("days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        v = sorted(set(v))
        if not v or any(d < 0 or d > 6 for d in v):
            raise ValueError("dias devem estar entre 0 (segunda) e 6 (domingo)")
        return v


class OnceTrigger(BaseModel):
    type: Literal["once"] = "once"
    at: str  # ISO 8601 (horário local se sem fuso)

    @field_validator("at")
    @classmethod
    def _at(cls, v: str) -> str:
        datetime.fromisoformat(v)
        return v


class Action(BaseModel):
    type: Literal["power", "state", "scene", "effect", "ramp", "delay"]
    target: Target | None = None
    on: bool | None = None
    state: LightCommand | None = None
    scene_id: int | None = None
    effect: str | None = None
    duration_s: int | None = Field(default=None, ge=1, le=4 * 3600)
    brightness: int | None = Field(default=None, ge=1, le=100)
    transition_ms: int | None = Field(default=None, ge=0, le=600_000)
    seconds: int | None = Field(default=None, ge=1, le=6 * 3600)

    def check(self) -> None:
        t = self.type
        if t in ("power", "state", "effect", "ramp") and self.target is None:
            raise ValueError(f"ação '{t}' requer um alvo")
        if t == "power" and self.on is None:
            raise ValueError("ação 'power' requer 'on'")
        if t == "state" and (self.state is None or self.state.is_empty()):
            raise ValueError("ação 'state' requer um estado")
        if t == "scene" and self.scene_id is None:
            raise ValueError("ação 'scene' requer scene_id")
        if t == "effect" and (self.effect not in EFFECTS and self.effect != "stop"):
            raise ValueError("efeito inválido")
        if t == "ramp" and (self.brightness is None or self.duration_s is None):
            raise ValueError("ação 'ramp' requer brightness e duration_s")
        if t == "delay" and self.seconds is None:
            raise ValueError("ação 'delay' requer seconds")


class AutomationIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    trigger: TimeTrigger | OnceTrigger = Field(discriminator="type")
    actions: list[Action] = Field(min_length=1, max_length=30)
    paused_until: float | None = None

    def validate_actions(self) -> None:
        for a in self.actions:
            a.check()


# ---------------------------------------------------------------------- cálculo de horários
def get_tz(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "America/Sao_Paulo")
    except (ZoneInfoNotFoundError, ValueError):
        log.warning("Fuso horário inválido '%s'; usando America/Sao_Paulo", name)
        return ZoneInfo("America/Sao_Paulo")


def next_fire(trigger: dict[str, Any], after: datetime) -> datetime | None:
    """Próximo horário de disparo estritamente após ``after`` (datetime com fuso)."""
    tz = after.tzinfo
    if trigger.get("type") == "time":
        hh, mm = (int(x) for x in trigger["time"].split(":"))
        days = trigger.get("days") or list(range(7))
        base = after.date()
        for offset in range(0, 8):
            day = base + timedelta(days=offset)
            candidate = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
            if candidate > after and candidate.weekday() in days:
                return candidate
        return None
    if trigger.get("type") == "once":
        at = datetime.fromisoformat(trigger["at"])
        if at.tzinfo is None:
            at = at.replace(tzinfo=tz)
        return at if at > after else None
    return None


class AutomationEngine:
    def __init__(self, hub: Hub):
        self.hub = hub
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._running: dict[int, asyncio.Task] = {}
        self.next_runs: dict[int, float] = {}

    @property
    def tz(self) -> ZoneInfo:
        return get_tz(self.hub.settings.get("timezone"))

    def now(self) -> datetime:
        return datetime.now(self.tz)

    async def start(self) -> None:
        self._task = asyncio.create_task(self._loop(), name="automations")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        for t in list(self._running.values()):
            t.cancel()

    def reload(self) -> None:
        self._wake.set()

    def _compute(self) -> None:
        now = self.now()
        self.next_runs = {}
        for a in self.hub.db.list_automations():
            if not a["enabled"]:
                continue
            if a.get("paused_until") and a["paused_until"] > time.time():
                # pausada: calcula o próximo horário após o fim da pausa
                ref = datetime.fromtimestamp(a["paused_until"], self.tz)
            else:
                ref = now - timedelta(seconds=1)
            nxt = next_fire(a["trigger"], max(ref, now - timedelta(seconds=1)))
            if nxt is not None:
                self.next_runs[a["id"]] = nxt.timestamp()

    def describe(self, automation: dict[str, Any]) -> dict[str, Any]:
        out = dict(automation)
        out["next_run"] = self.next_runs.get(automation["id"])
        out["running"] = automation["id"] in self._running
        return out

    async def _loop(self) -> None:
        self._compute()
        while True:
            now = time.time()
            due = [aid for aid, ts in self.next_runs.items() if ts <= now]
            for aid in due:
                ts = self.next_runs.pop(aid)
                automation = self.hub.db.get_automation(aid)
                if automation is None or not automation["enabled"]:
                    continue
                if now - ts > GRACE_SECONDS:
                    log.info("Automação '%s' perdida (atraso de %.0fs) — ignorada", automation["name"], now - ts)
                    continue
                self.trigger(automation)
            self._compute_after_run(due)
            delay = 30.0
            if self.next_runs:
                delay = max(0.2, min(delay, min(self.next_runs.values()) - time.time()))
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=delay)
                self._compute()

    def _compute_after_run(self, due: list[int]) -> None:
        if due:
            # recalcula a partir do instante atual (+1 s) para evitar disparos duplicados
            now = self.now() + timedelta(seconds=1)
            for a in self.hub.db.list_automations():
                if a["id"] in due and a["enabled"]:
                    nxt = next_fire(a["trigger"], now)
                    if nxt is not None:
                        self.next_runs[a["id"]] = nxt.timestamp()

    def trigger(self, automation: dict[str, Any]) -> asyncio.Task:
        aid = automation["id"]
        previous = self._running.pop(aid, None)
        if previous is not None:
            previous.cancel()
        task = asyncio.create_task(self._execute(automation), name=f"automation-{aid}")
        self._running[aid] = task
        return task

    async def _execute(self, automation: dict[str, Any]) -> dict[str, Any]:
        aid = automation["id"]
        log.info("Executando automação '%s'", automation["name"])
        started = time.time()
        summary: dict[str, Any] = {"ok": True, "steps": []}
        try:
            for raw in automation["actions"]:
                action = Action(**raw)
                res = await self.run_action(action)
                summary["steps"].append({"type": action.type, "ok": res.get("ok", True),
                                         "failed": res.get("failed", 0)})
                if not res.get("ok", True):
                    summary["ok"] = False
        except asyncio.CancelledError:
            summary["ok"] = False
            summary["cancelled"] = True
        except Exception as exc:  # noqa: BLE001
            log.exception("Erro na automação '%s'", automation["name"])
            summary["ok"] = False
            summary["error"] = str(exc)
        finally:
            self._running.pop(aid, None)
        fields: dict[str, Any] = {"last_run": started, "last_result": summary}
        if automation["trigger"].get("type") == "once":
            fields["enabled"] = False
        self.hub.db.set_automation_fields(aid, **fields)
        self.hub.events.publish("automation_run", {"id": aid, "name": automation["name"], **summary})
        self.reload()
        return summary

    async def run_action(self, action: Action) -> dict[str, Any]:
        hub = self.hub
        if action.type == "delay":
            await asyncio.sleep(action.seconds or 0)
            return {"ok": True}
        if action.type == "scene":
            scene = hub.db.get_scene(action.scene_id or 0)
            if scene is None:
                return {"ok": False, "error": "cena não encontrada"}
            return await hub.apply_scene(scene)
        assert action.target is not None
        devices = hub.resolve(action.target)
        if action.type == "power":
            return await hub.command_many(devices, LightCommand(power=action.on, transition_ms=action.transition_ms))
        if action.type == "state":
            assert action.state is not None
            return await hub.command_many(devices, action.state)
        if action.type == "effect":
            return await hub.effect_many(devices, EffectCommand(effect=action.effect or "stop",
                                                                duration_s=action.duration_s,
                                                                brightness=action.brightness))
        if action.type == "ramp":
            results = await asyncio.gather(*(hub.ramp(d, action.brightness or 1, action.duration_s or 60)
                                             for d in devices))
            failed = sum(1 for r in results if not r["ok"])
            return {"ok": failed == 0, "failed": failed, "results": results}
        return {"ok": False, "error": "ação desconhecida"}
