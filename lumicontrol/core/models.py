"""Modelos independentes de fabricante usados pelo núcleo e pela API."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

HEX_COLOR = re.compile(r"^#?[0-9a-fA-F]{6}$")

# Estados de conexão
STATUS_ONLINE = "online"
STATUS_OFFLINE = "offline"
STATUS_CONNECTING = "connecting"


class LightCommand(BaseModel):
    """Comando de iluminação genérico. Campos ausentes não são alterados."""

    power: bool | None = None
    toggle: bool = False
    brightness: int | None = Field(default=None, ge=1, le=100)
    color_temp: int | None = Field(default=None, ge=1000, le=10000)
    rgb: str | None = None
    hue: int | None = Field(default=None, ge=0, le=359)
    saturation: int | None = Field(default=None, ge=0, le=100)
    transition_ms: int | None = Field(default=None, ge=0, le=600_000)

    @field_validator("rgb")
    @classmethod
    def _check_rgb(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not HEX_COLOR.match(v):
            raise ValueError("rgb deve estar no formato #rrggbb")
        return "#" + v.lstrip("#").lower()

    @model_validator(mode="after")
    def _check_exclusive(self) -> LightCommand:
        modes = sum(x is not None for x in (self.color_temp, self.rgb)) + (
            1 if (self.hue is not None or self.saturation is not None) else 0
        )
        if modes > 1:
            raise ValueError("use apenas um entre color_temp, rgb ou hue/saturation")
        if (self.hue is None) != (self.saturation is None):
            raise ValueError("hue e saturation devem ser enviados juntos")
        return self

    def is_empty(self) -> bool:
        return not self.toggle and all(
            getattr(self, f) is None for f in ("power", "brightness", "color_temp", "rgb", "hue", "saturation")
        )

    def sets_color(self) -> bool:
        return self.color_temp is not None or self.rgb is not None or self.hue is not None

    def coalesce_key(self) -> str:
        """Comandos com a mesma chave podem ser substituídos pelo mais recente."""
        parts = [k for k in ("power", "brightness", "color_temp", "rgb", "hue") if getattr(self, k) is not None]
        if self.toggle:
            return ""  # toggle nunca é agrupado
        return "+".join(parts)


class EffectCommand(BaseModel):
    effect: str = Field(min_length=1, max_length=40)
    duration_s: int | None = Field(default=None, ge=1, le=4 * 3600)
    brightness: int | None = Field(default=None, ge=1, le=100)
    color: str | None = None
    loops: int | None = Field(default=None, ge=0, le=1000)

    @field_validator("color")
    @classmethod
    def _check_color(cls, v: str | None) -> str | None:
        if v is not None and not HEX_COLOR.match(v):
            raise ValueError("cor deve estar no formato #rrggbb")
        return v


class Target(BaseModel):
    """Alvo de um comando coletivo."""

    type: Literal["all", "room", "group", "devices", "favorites"] = "all"
    id: int | None = None
    ids: list[str] = Field(default_factory=list, max_length=500)


@dataclass
class Device:
    id: str
    adapter: str
    native_id: str
    name: str
    model: str = "unknown"
    firmware: str = ""
    host: str = ""
    port: int = 0
    support: list[str] = field(default_factory=list)
    capabilities: list[str] = field(default_factory=list)
    ct_min: int = 1700
    ct_max: int = 6500
    device_name: str = ""
    simulated: bool = False
    manual: bool = False
    room_id: int | None = None
    favorite: bool = False
    position: int = 0
    status: str = STATUS_OFFLINE
    state: dict[str, Any] = field(default_factory=dict)
    last_seen: float | None = None
    last_error: str | None = None
    latency_ms: float | None = None
    pending: int = 0
    effect: str | None = None
    created_at: float = field(default_factory=time.time)

    @property
    def online(self) -> bool:
        return self.status == STATUS_ONLINE

    def has(self, capability: str) -> bool:
        return capability in self.capabilities

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "adapter": self.adapter,
            "native_id": self.native_id,
            "name": self.name,
            "model": self.model,
            "firmware": self.firmware,
            "host": self.host,
            "port": self.port,
            "support": self.support,
            "capabilities": self.capabilities,
            "ct_min": self.ct_min,
            "ct_max": self.ct_max,
            "device_name": self.device_name,
            "simulated": self.simulated,
            "manual": self.manual,
            "room_id": self.room_id,
            "favorite": self.favorite,
            "position": self.position,
            "status": self.status,
            "state": self.state,
            "last_seen": self.last_seen,
            "last_error": self.last_error,
            "latency_ms": round(self.latency_ms, 1) if self.latency_ms is not None else None,
            "pending": self.pending,
            "effect": self.effect,
        }


class CommandError(Exception):
    """Falha ao executar um comando em um dispositivo."""

    def __init__(self, message: str, kind: str = "error"):
        super().__init__(message)
        self.kind = kind  # error | timeout | offline | unsupported
