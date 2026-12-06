"""Registro de adaptadores disponíveis.

Novos fabricantes/protocolos (Philips Hue, Tuya, MQTT, Matter, Home Assistant,
BroadLink, Samsung Smart TV, displays E-ink...) devem ser adicionados aqui.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .yeelight.adapter import YeelightAdapter

if TYPE_CHECKING:
    from ..core.adapter import DeviceAdapter
    from ..core.hub import Hub

ADAPTERS: dict[str, type[DeviceAdapter]] = {
    YeelightAdapter.name: YeelightAdapter,
}


def create_adapters(hub: Hub, options: dict[str, dict[str, Any]]) -> list[DeviceAdapter]:
    adapters = []
    for name, cls in ADAPTERS.items():
        opts = options.get(name, {})
        if opts.get("enabled", True):
            adapters.append(cls(hub, opts))
    return adapters
