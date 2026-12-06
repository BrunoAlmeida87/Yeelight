"""Rotas REST da API local do LumiControl."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, field_validator

from .. import __version__, updater, winutil
from ..config import write_server_options
from ..core.automations import AutomationIn
from ..core.effects import EFFECTS
from ..core.models import CommandError, EffectCommand, LightCommand, Target
from ..diagnostics import LAN_CONTROL_HELP, run_diagnostics
from ..logsetup import memory_handler
from ..netinfo import is_private_host, list_interfaces
from ..security import (
    SESSION_COOKIE,
    SESSION_TTL,
    hash_password,
    new_token,
    token_hash,
    validate_new_password,
    verify_password,
)

router = APIRouter(prefix="/api")

ICON_NAMES = {"room", "sofa", "bed", "desk", "kitchen", "balcony", "bath", "garage", "garden", "kids", "dining",
              "stairs", "group", "scene", "film", "leaf", "book", "briefcase", "moon", "sparkles", "sun", "heart",
              "star", "home", "tv", "music", "coffee", "lamp"}


def S(request: Request):  # noqa: N802 - atalho
    return request.app.state.lumi


def auth_info(request: Request) -> dict:
    return request.scope.get("state", {}).get("auth", {"local": False, "authenticated": False})


def require_local(request: Request) -> None:
    if not auth_info(request).get("local"):
        raise HTTPException(403, "Disponível somente no computador onde o LumiControl está instalado.")


# ====================================================================== saúde e autenticação
@router.get("/health")
async def health() -> dict:
    return {"ok": True, "version": __version__}


@router.get("/auth/status")
async def auth_status(request: Request) -> dict:
    st = S(request)
    info = auth_info(request)
    return {"authenticated": info["authenticated"], "local": info["local"],
            "password_set": bool(st.settings.get("remote_password_hash")), "lan_enabled": st.config.lan_enabled,
            "version": __version__}


class LoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)


@router.post("/auth/login")
async def login(request: Request, response: Response, body: LoginIn) -> dict:
    st = S(request)
    client = (request.client.host if request.client else "?")
    wait = st.login_limiter.blocked_for(client)
    if wait > 0:
        raise HTTPException(429, f"Muitas tentativas. Tente novamente em {int(wait) + 1} s.")
    stored = st.settings.get("remote_password_hash")
    if not stored:
        raise HTTPException(403, "Defina uma senha no computador do servidor (Configurações → Acesso).")
    ok = await asyncio.to_thread(verify_password, body.password, stored)
    if not ok:
        st.login_limiter.fail(client)
        await asyncio.sleep(0.5)
        raise HTTPException(401, "Senha incorreta.")
    st.login_limiter.reset(client)
    token = new_token()
    st.db.purge_sessions()
    st.db.add_session(token_hash(token), time.time() + SESSION_TTL, request.headers.get("user-agent", ""))
    response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_TTL, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https", path="/")
    return {"ok": True}


@router.post("/auth/logout")
async def logout(request: Request, response: Response) -> dict:
    th = auth_info(request).get("token_hash")
    if th:
        S(request).db.delete_session(th)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


class PasswordIn(BaseModel):
    current: str | None = None
    new: str = Field(min_length=1, max_length=200)


@router.post("/auth/password")
async def set_password(request: Request, body: PasswordIn) -> dict:
    st = S(request)
    info = auth_info(request)
    stored = st.settings.get("remote_password_hash")
    if not info["local"]:
        if not stored or not body.current or not await asyncio.to_thread(verify_password, body.current, stored):
            raise HTTPException(403, "Senha atual incorreta.")
    problem = validate_new_password(body.new)
    if problem:
        raise HTTPException(400, problem)
    st.settings.set("remote_password_hash", await asyncio.to_thread(hash_password, body.new))
    st.db.delete_all_sessions()  # encerra sessões antigas
    return {"ok": True}


@router.post("/auth/revoke-all")
async def revoke_all(request: Request) -> dict:
    S(request).db.delete_all_sessions()
    return {"ok": True}


# ====================================================================== visão geral
@router.get("/bootstrap")
async def bootstrap(request: Request) -> dict:
    st = S(request)
    hub = st.hub
    return {
        "version": __version__,
        "settings": st.settings.public(),
        "devices": [d.to_dict() for d in hub.devices.values()],
        "rooms": st.db.list_rooms(),
        "groups": st.db.list_groups(),
        "scenes": st.db.list_scenes(),
        "automations": [st.automations.describe(a) for a in st.db.list_automations()],
        "summary": hub.summary(),
        "effects": [e.__dict__ for e in EFFECTS.values()],
        "simulation": st.config.simulation_enabled,
        "urls": st.urls(),
        "auth": {**auth_info(request), "token_hash": None},
        "update": st.update_info if st.update_info and st.update_info.get("newer") else None,
        "server_time": datetime.now(st.automations.tz).isoformat(),
    }


@router.get("/summary")
async def summary(request: Request) -> dict:
    return S(request).hub.summary()


# ====================================================================== dispositivos
def _device(request: Request, device_id: str):
    try:
        return S(request).hub.get(device_id)
    except KeyError as exc:
        raise HTTPException(404, "Dispositivo não encontrado.") from exc


@router.get("/devices")
async def list_devices(request: Request) -> list[dict]:
    return [d.to_dict() for d in S(request).hub.devices.values()]


@router.get("/devices/{device_id}")
async def get_device(request: Request, device_id: str) -> dict:
    return _device(request, device_id).to_dict()


class DevicePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    room_id: int | None = None
    clear_room: bool = False
    favorite: bool | None = None
    sync_name: bool = False


@router.patch("/devices/{device_id}")
async def update_device(request: Request, device_id: str, body: DevicePatch) -> dict:
    st = S(request)
    dev = _device(request, device_id)
    warning = None
    if body.name is not None:
        dev.name = body.name.strip()
        if body.sync_name and dev.has("name") and dev.online:
            try:
                await st.hub.adapter_for(dev).set_name(dev, dev.name)
            except CommandError as exc:
                warning = f"Nome salvo no LumiControl, mas não na lâmpada: {exc}"
    if body.clear_room:
        dev.room_id = None
    elif body.room_id is not None:
        if not any(r["id"] == body.room_id for r in st.db.list_rooms()):
            raise HTTPException(400, "Ambiente inexistente.")
        dev.room_id = body.room_id
    if body.favorite is not None:
        dev.favorite = body.favorite
    st.hub.save(dev)
    return {**dev.to_dict(), "warning": warning}


@router.delete("/devices/{device_id}")
async def delete_device(request: Request, device_id: str) -> dict:
    _device(request, device_id)
    await S(request).hub.remove_device(device_id)
    return {"ok": True}


class OrderIn(BaseModel):
    ids: list[Any] = Field(max_length=1000)


@router.post("/devices/reorder")
async def reorder_devices(request: Request, body: OrderIn) -> dict:
    hub = S(request).hub
    for pos, did in enumerate(body.ids):
        dev = hub.devices.get(str(did))
        if dev:
            dev.position = pos
            hub.save(dev)
    return {"ok": True}


@router.post("/devices/{device_id}/command")
async def device_command(request: Request, device_id: str, body: LightCommand) -> dict:
    dev = _device(request, device_id)
    if body.is_empty():
        raise HTTPException(400, "Comando vazio.")
    return await S(request).hub.command(dev, body)


@router.post("/devices/{device_id}/effect")
async def device_effect(request: Request, device_id: str, body: EffectCommand) -> dict:
    dev = _device(request, device_id)
    if body.effect not in EFFECTS and body.effect != "stop":
        raise HTTPException(400, "Efeito desconhecido.")
    return await S(request).hub.effect(dev, body)


@router.post("/devices/{device_id}/refresh")
async def device_refresh(request: Request, device_id: str) -> dict:
    dev = _device(request, device_id)
    try:
        await S(request).hub.adapter_for(dev).refresh(dev)
    except CommandError as exc:
        return {"ok": False, "error": str(exc), "device": dev.to_dict()}
    return {"ok": True, "device": dev.to_dict()}


@router.post("/devices/{device_id}/default")
async def device_default(request: Request, device_id: str) -> dict:
    dev = _device(request, device_id)
    try:
        await S(request).hub.adapter_for(dev).set_default(dev)
    except (CommandError, NotImplementedError) as exc:
        return {"ok": False, "error": str(exc) or "não suportado"}
    return {"ok": True}


@router.post("/devices/{device_id}/reconnect")
async def device_reconnect(request: Request, device_id: str) -> dict:
    dev = _device(request, device_id)
    await S(request).hub.adapter_for(dev).connect(dev)
    return {"ok": True}


@router.post("/devices/{device_id}/diagnose")
async def device_diagnose(request: Request, device_id: str) -> dict:
    dev = _device(request, device_id)
    return await S(request).hub.adapter_for(dev).diagnose(dev)


@router.post("/discover")
async def discover(request: Request) -> dict:
    return await S(request).hub.discover(timeout=3.0)


class ManualIn(BaseModel):
    host: str = Field(min_length=7, max_length=45)
    port: int | None = Field(default=None, ge=1, le=65535)

    @field_validator("host")
    @classmethod
    def _host(cls, v: str) -> str:
        v = v.strip()
        if not is_private_host(v):
            raise ValueError("informe um IP da rede local (ex.: 192.168.0.50)")
        return v


@router.post("/devices/manual")
async def add_manual(request: Request, body: ManualIn) -> dict:
    hub = S(request).hub
    try:
        dev = await hub.adapters["yeelight"].add_manual(body.host, body.port)
    except CommandError as exc:
        raise HTTPException(404, str(exc)) from exc
    return dev.to_dict()


# ====================================================================== comandos coletivos
class TargetCommandIn(BaseModel):
    target: Target
    command: LightCommand


@router.post("/command")
async def target_command(request: Request, body: TargetCommandIn) -> dict:
    if body.command.is_empty():
        raise HTTPException(400, "Comando vazio.")
    return await S(request).hub.command_target(body.target, body.command)


class TargetEffectIn(BaseModel):
    target: Target
    effect: EffectCommand


@router.post("/effect")
async def target_effect(request: Request, body: TargetEffectIn) -> dict:
    if body.effect.effect not in EFFECTS and body.effect.effect != "stop":
        raise HTTPException(400, "Efeito desconhecido.")
    hub = S(request).hub
    return await hub.effect_many(hub.resolve(body.target), body.effect)


@router.get("/effects")
async def effects() -> list[dict]:
    return [e.__dict__ for e in EFFECTS.values()]


# ====================================================================== ambientes e grupos
class RoomIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    icon: str = "room"

    @field_validator("icon")
    @classmethod
    def _icon(cls, v: str) -> str:
        return v if v in ICON_NAMES else "room"


@router.get("/rooms")
async def list_rooms(request: Request) -> list[dict]:
    return S(request).db.list_rooms()


def _broadcast(request: Request, kind: str) -> None:
    st = S(request)
    data = {"rooms": st.db.list_rooms, "groups": st.db.list_groups, "scenes": st.db.list_scenes}
    if kind == "automations":
        st.events.publish("automations", [st.automations.describe(a) for a in st.db.list_automations()])
    else:
        st.events.publish(kind, data[kind]())


@router.post("/rooms")
async def create_room(request: Request, body: RoomIn) -> dict:
    rid = S(request).db.create_room(body.name.strip(), body.icon)
    _broadcast(request, "rooms")
    return {"id": rid}


@router.put("/rooms/{room_id}")
async def update_room(request: Request, room_id: int, body: RoomIn) -> dict:
    if not S(request).db.update_room(room_id, body.name.strip(), body.icon):
        raise HTTPException(404, "Ambiente não encontrado.")
    _broadcast(request, "rooms")
    return {"ok": True}


@router.delete("/rooms/{room_id}")
async def delete_room(request: Request, room_id: int) -> dict:
    st = S(request)
    if not st.db.delete_room(room_id):
        raise HTTPException(404, "Ambiente não encontrado.")
    for dev in st.hub.devices.values():
        if dev.room_id == room_id:
            dev.room_id = None
            st.hub.save(dev)
    _broadcast(request, "rooms")
    return {"ok": True}


@router.post("/rooms/reorder")
async def reorder_rooms(request: Request, body: OrderIn) -> dict:
    S(request).db.reorder("rooms", [int(i) for i in body.ids])
    _broadcast(request, "rooms")
    return {"ok": True}


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    icon: str = "group"
    device_ids: list[str] = Field(default_factory=list, max_length=500)


@router.get("/groups")
async def list_groups(request: Request) -> list[dict]:
    return S(request).db.list_groups()


@router.post("/groups")
async def create_group(request: Request, body: GroupIn) -> dict:
    gid = S(request).db.save_group(None, body.name.strip(), body.icon, body.device_ids)
    _broadcast(request, "groups")
    return {"id": gid}


@router.put("/groups/{group_id}")
async def update_group(request: Request, group_id: int, body: GroupIn) -> dict:
    try:
        S(request).db.save_group(group_id, body.name.strip(), body.icon, body.device_ids)
    except KeyError as exc:
        raise HTTPException(404, "Grupo não encontrado.") from exc
    _broadcast(request, "groups")
    return {"ok": True}


@router.delete("/groups/{group_id}")
async def delete_group(request: Request, group_id: int) -> dict:
    if not S(request).db.delete_group(group_id):
        raise HTTPException(404, "Grupo não encontrado.")
    _broadcast(request, "groups")
    return {"ok": True}


@router.post("/groups/reorder")
async def reorder_groups(request: Request, body: OrderIn) -> dict:
    S(request).db.reorder("groups", [int(i) for i in body.ids])
    _broadcast(request, "groups")
    return {"ok": True}


# ====================================================================== cenas
class SceneEntry(BaseModel):
    power: bool | None = None
    brightness: int | None = Field(default=None, ge=1, le=100)
    color_temp: int | None = Field(default=None, ge=1000, le=10000)
    rgb: str | None = None
    hue: int | None = Field(default=None, ge=0, le=359)
    saturation: int | None = Field(default=None, ge=0, le=100)
    transition_ms: int | None = Field(default=None, ge=0, le=600_000)
    effect: str | None = None
    duration_s: int | None = Field(default=None, ge=1, le=4 * 3600)

    @field_validator("effect")
    @classmethod
    def _effect(cls, v: str | None) -> str | None:
        if v is not None and v not in EFFECTS:
            raise ValueError("efeito desconhecido")
        return v

    def clean(self) -> dict:
        data = {k: v for k, v in self.model_dump().items() if v is not None}
        if not self.effect:
            LightCommand(**{k: v for k, v in data.items() if k != "duration_s"})  # valida combinação
        return data


class SceneIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    icon: str = "scene"
    color: str = Field(default="#ffb547", pattern=r"^#[0-9a-fA-F]{6}$")
    target: Target = Field(default_factory=Target)
    default_state: SceneEntry | None = None
    device_states: dict[str, SceneEntry] = Field(default_factory=dict)
    transition_ms: int = Field(default=800, ge=0, le=600_000)

    def to_db(self) -> dict:
        icon = self.icon if self.icon in ICON_NAMES else "scene"
        return {"name": self.name.strip(), "icon": icon, "color": self.color, "target": self.target.model_dump(),
                "default_state": self.default_state.clean() if self.default_state else None,
                "device_states": {k: v.clean() for k, v in self.device_states.items()},
                "transition_ms": self.transition_ms}


def _scene(request: Request, scene_id: int) -> dict:
    scene = S(request).db.get_scene(scene_id)
    if scene is None:
        raise HTTPException(404, "Cena não encontrada.")
    return scene


@router.get("/scenes")
async def list_scenes(request: Request) -> list[dict]:
    return S(request).db.list_scenes()


@router.post("/scenes")
async def create_scene(request: Request, body: SceneIn) -> dict:
    try:
        data = body.to_db()
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not data["default_state"] and not data["device_states"]:
        raise HTTPException(400, "A cena precisa de um estado padrão ou de estados por dispositivo.")
    sid = S(request).db.save_scene(None, data)
    _broadcast(request, "scenes")
    return {"id": sid}


@router.put("/scenes/{scene_id}")
async def update_scene(request: Request, scene_id: int, body: SceneIn) -> dict:
    _scene(request, scene_id)
    try:
        data = body.to_db()
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    S(request).db.save_scene(scene_id, data)
    _broadcast(request, "scenes")
    return {"ok": True}


@router.delete("/scenes/{scene_id}")
async def delete_scene(request: Request, scene_id: int) -> dict:
    _scene(request, scene_id)
    S(request).db.delete_scene(scene_id)
    _broadcast(request, "scenes")
    return {"ok": True}


@router.post("/scenes/{scene_id}/duplicate")
async def duplicate_scene(request: Request, scene_id: int) -> dict:
    scene = _scene(request, scene_id)
    scene["name"] = f"{scene['name']} (cópia)"[:40]
    scene["builtin"] = False
    sid = S(request).db.save_scene(None, scene)
    _broadcast(request, "scenes")
    return {"id": sid}


@router.post("/scenes/{scene_id}/apply")
async def apply_scene(request: Request, scene_id: int) -> dict:
    return await S(request).hub.apply_scene(_scene(request, scene_id))


@router.post("/scenes/reorder")
async def reorder_scenes(request: Request, body: OrderIn) -> dict:
    S(request).db.reorder("scenes", [int(i) for i in body.ids])
    _broadcast(request, "scenes")
    return {"ok": True}


class CaptureIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    icon: str = "star"
    color: str = Field(default="#ffb547", pattern=r"^#[0-9a-fA-F]{6}$")
    target: Target = Field(default_factory=Target)
    transition_ms: int = Field(default=800, ge=0, le=600_000)
    scene_id: int | None = None  # se informado, sobrescreve a cena existente


@router.post("/scenes/capture")
async def capture_scene(request: Request, body: CaptureIn) -> dict:
    """Salva o estado atual dos dispositivos como uma cena."""
    st = S(request)
    devices = st.hub.resolve(body.target)
    devices = [d for d in devices if d.state]
    if not devices:
        raise HTTPException(400, "Nenhum dispositivo com estado conhecido.")
    snap = st.hub.snapshot(devices)
    data = {"name": body.name.strip(), "icon": body.icon if body.icon in ICON_NAMES else "star",
            "color": body.color, "target": {"type": "devices", "ids": list(snap)}, "default_state": None,
            "device_states": snap, "transition_ms": body.transition_ms}
    if body.scene_id is not None:
        _scene(request, body.scene_id)
        st.db.save_scene(body.scene_id, data)
        sid = body.scene_id
    else:
        sid = st.db.save_scene(None, data)
    _broadcast(request, "scenes")
    return {"id": sid, "devices": len(snap)}


# ====================================================================== automações
def _automation(request: Request, automation_id: int) -> dict:
    a = S(request).db.get_automation(automation_id)
    if a is None:
        raise HTTPException(404, "Automação não encontrada.")
    return a


def _check_automation(body: AutomationIn) -> dict:
    try:
        body.validate_actions()
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return body.model_dump(mode="json", exclude_none=False)


@router.get("/automations")
async def list_automations(request: Request) -> list[dict]:
    st = S(request)
    return [st.automations.describe(a) for a in st.db.list_automations()]


@router.post("/automations")
async def create_automation(request: Request, body: AutomationIn) -> dict:
    st = S(request)
    aid = st.db.save_automation(None, _check_automation(body))
    st.automations.reload()
    await asyncio.sleep(0.05)
    _broadcast(request, "automations")
    return {"id": aid}


@router.put("/automations/{automation_id}")
async def update_automation(request: Request, automation_id: int, body: AutomationIn) -> dict:
    st = S(request)
    _automation(request, automation_id)
    st.db.save_automation(automation_id, _check_automation(body))
    st.automations.reload()
    await asyncio.sleep(0.05)
    _broadcast(request, "automations")
    return {"ok": True}


@router.delete("/automations/{automation_id}")
async def delete_automation(request: Request, automation_id: int) -> dict:
    st = S(request)
    _automation(request, automation_id)
    st.db.delete_automation(automation_id)
    st.automations.reload()
    _broadcast(request, "automations")
    return {"ok": True}


class EnabledIn(BaseModel):
    enabled: bool


@router.post("/automations/{automation_id}/enabled")
async def set_automation_enabled(request: Request, automation_id: int, body: EnabledIn) -> dict:
    st = S(request)
    _automation(request, automation_id)
    st.db.set_automation_fields(automation_id, enabled=body.enabled, paused_until=None)
    st.automations.reload()
    await asyncio.sleep(0.05)
    _broadcast(request, "automations")
    return {"ok": True}


class PauseIn(BaseModel):
    hours: float | None = Field(default=None, ge=0, le=24 * 30)


@router.post("/automations/{automation_id}/pause")
async def pause_automation(request: Request, automation_id: int, body: PauseIn) -> dict:
    """Desativa temporariamente (``hours``); ``hours=null`` retoma imediatamente."""
    st = S(request)
    _automation(request, automation_id)
    until = time.time() + body.hours * 3600 if body.hours else None
    st.db.set_automation_fields(automation_id, paused_until=until)
    st.automations.reload()
    await asyncio.sleep(0.05)
    _broadcast(request, "automations")
    return {"ok": True, "paused_until": until}


@router.post("/automations/{automation_id}/run")
async def run_automation(request: Request, automation_id: int) -> dict:
    st = S(request)
    st.automations.trigger(_automation(request, automation_id))
    return {"ok": True, "started": True}


# ====================================================================== configurações
class SettingsPatch(BaseModel):
    timezone: str | None = Field(default=None, max_length=60)
    network_interface: str | None = Field(default=None, max_length=45)
    default_transition_ms: int | None = Field(default=None, ge=0, le=10_000)
    theme: str | None = Field(default=None, pattern=r"^(auto|light|dark)$")
    favorite_colors: list[str] | None = Field(default=None, max_length=24)

    @field_validator("favorite_colors")
    @classmethod
    def _colors(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        import re

        for c in v:
            if not re.match(r"^#[0-9a-fA-F]{6}$", c):
                raise ValueError(f"cor inválida: {c}")
        return [c.lower() for c in v]

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str | None) -> str | None:
        if v is None:
            return v
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("fuso horário inválido") from exc
        return v


@router.get("/settings")
async def get_settings(request: Request) -> dict:
    return S(request).settings.public()


@router.patch("/settings")
async def patch_settings(request: Request, body: SettingsPatch) -> dict:
    st = S(request)
    for key, value in body.model_dump(exclude_none=True).items():
        if key == "network_interface" and value != "auto" and not any(i.ip == value for i in list_interfaces()):
            raise HTTPException(400, "Interface de rede inexistente.")
        st.settings.set(key, value)
    if body.timezone:
        st.automations.reload()
    st.events.publish("settings", st.settings.public())
    return st.settings.public()


@router.get("/network")
async def network(request: Request) -> dict:
    st = S(request)
    yeelight = st.hub.adapters.get("yeelight")
    return {"interfaces": [i.to_dict() for i in list_interfaces()], "selected": st.settings.get("network_interface"),
            "urls": st.urls(), "yeelight": yeelight.status() if yeelight else None}


# ====================================================================== diagnóstico e logs
@router.get("/diagnostics")
async def diagnostics(request: Request) -> dict:
    st = S(request)
    return await run_diagnostics(st.hub, st.config)


@router.get("/diagnostics/help")
async def diagnostics_help() -> dict:
    return {"lan_control": LAN_CONTROL_HELP}


@router.get("/logs")
async def logs(request: Request, after: int = 0, level: str | None = None, limit: int = 500) -> list[dict]:
    return memory_handler.tail(limit=max(1, min(limit, 2000)), level=level, after=after)


@router.get("/logs/export", response_class=PlainTextResponse)
async def export_logs(request: Request) -> PlainTextResponse:
    lines = [f"# LumiControl {__version__} — logs exportados em {datetime.now().isoformat(timespec='seconds')}",
             "# ATENÇÃO: contém endereços IP da sua rede local. Não publique este arquivo.", ""]
    for r in memory_handler.tail(limit=2000):
        ts = datetime.fromtimestamp(r["ts"]).strftime("%Y-%m-%d %H:%M:%S")
        lines.append(f"{ts} {r['level']:<7} {r['logger']}: {r['message']}")
    name = f"lumicontrol-logs-{datetime.now():%Y%m%d-%H%M%S}.txt"
    return PlainTextResponse("\n".join(lines) + "\n",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ====================================================================== sistema
@router.get("/system")
async def system(request: Request) -> dict:
    st = S(request)
    return {
        "version": __version__,
        "uptime_s": round(time.time() - st.hub.started_at),
        "urls": st.urls(),
        "bind_host": st.config.host,
        "port": st.config.port,
        "lan_enabled": st.config.lan_enabled,
        "https": st.config.scheme == "https",
        "simulation": st.config.simulation_enabled,
        "autostart": winutil.is_autostart_enabled(),
        "autostart_available": winutil.IS_WINDOWS,
        "sessions": st.db.count_sessions(),
        "ws_clients": st.events.subscriber_count,
        "data_dir": str(st.config.data_dir) if auth_info(request).get("local") else None,
        "update": st.update_info,
        "repository": st.config.update_repo,
    }


class LanIn(BaseModel):
    enabled: bool
    port: int | None = Field(default=None, ge=1024, le=65535)


@router.post("/system/lan")
async def set_lan(request: Request, body: LanIn) -> dict:
    require_local(request)
    st = S(request)
    if body.enabled and not st.settings.get("remote_password_hash"):
        raise HTTPException(400, "Defina uma senha de acesso antes de liberar o acesso pela rede local.")
    write_server_options(st.config, host="0.0.0.0" if body.enabled else "127.0.0.1", port=body.port)
    return {"ok": True, "restart_required": True}


@router.post("/system/autostart")
async def set_autostart(request: Request, body: EnabledIn) -> dict:
    require_local(request)
    result = winutil.set_autostart(body.enabled)
    if result.get("ok"):
        S(request).settings.set("autostart", body.enabled)
    return result


@router.post("/system/restart")
async def restart(request: Request) -> dict:
    require_local(request)
    st = S(request)
    asyncio.get_running_loop().call_later(0.5, st.request_exit, 3)
    return {"ok": True, "managed": st.server is not None}


@router.post("/system/shutdown")
async def shutdown(request: Request) -> dict:
    require_local(request)
    st = S(request)
    asyncio.get_running_loop().call_later(0.5, st.request_exit, 0)
    return {"ok": True}


@router.get("/system/update/check")
async def update_check(request: Request) -> dict:
    st = S(request)
    info = await asyncio.to_thread(updater.check, st.config.update_repo)
    st.update_info = info
    return info


@router.post("/system/update/apply")
async def update_apply(request: Request) -> dict:
    require_local(request)
    st = S(request)
    st.hub.flush()
    result = await asyncio.to_thread(updater.apply, st.config.update_repo)
    if result.get("ok"):
        asyncio.get_running_loop().call_later(1.0, st.request_exit, 3)
    return result


@router.get("/system/backups")
async def backups(request: Request) -> dict:
    st = S(request)
    db_backups = sorted((p.name for p in st.config.backups_dir.glob("lumicontrol-*.db")), reverse=True) \
        if st.config.backups_dir.exists() else []
    return {"database": db_backups, "updates": updater.list_backups()}


@router.post("/system/backup")
async def create_backup(request: Request) -> dict:
    st = S(request)
    st.hub.flush()
    path = await asyncio.to_thread(st.db.backup, "manual")
    return {"ok": True, "file": path.name}


class RollbackIn(BaseModel):
    name: str | None = Field(default=None, max_length=120, pattern=r"^update-[\w.\-]+$")


@router.post("/system/rollback")
async def rollback(request: Request, body: RollbackIn) -> dict:
    require_local(request)
    st = S(request)
    result = await asyncio.to_thread(updater.rollback, body.name)
    if result.get("ok"):
        asyncio.get_running_loop().call_later(1.0, st.request_exit, 3)
    return result
