"""Interface de adaptadores por protocolo/fabricante.

Para integrar um novo fabricante (Hue, Tuya, MQTT, Matter...), crie uma classe
que herde de :class:`DeviceAdapter`, implemente os métodos abstratos e registre-a
em ``lumicontrol.adapters.registry``. O núcleo (Hub, cenas, automações, API e
interface) trabalha apenas com :class:`~lumicontrol.core.models.Device` e
:class:`~lumicontrol.core.models.LightCommand`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from .effects import Flow
from .models import Device, LightCommand

if TYPE_CHECKING:
    from .hub import Hub


class DeviceAdapter(ABC):
    #: identificador curto, usado como prefixo do id dos dispositivos
    name: str = "base"
    #: nome legível
    title: str = "Base"

    def __init__(self, hub: Hub, options: dict[str, Any] | None = None):
        self.hub = hub
        self.options = options or {}

    async def start(self) -> None:  # pragma: no cover - opcional
        """Inicia tarefas de fundo (descoberta passiva, conexões...)."""

    async def stop(self) -> None:  # pragma: no cover - opcional
        """Encerra conexões e tarefas."""

    @abstractmethod
    async def discover(self, timeout: float = 3.0) -> dict[str, Any]:
        """Busca dispositivos; deve chamar ``hub.upsert_device`` para cada um."""

    @abstractmethod
    async def add_manual(self, host: str, port: int | None = None) -> Device:
        """Cadastra um dispositivo pelo endereço."""

    @abstractmethod
    async def apply(self, device: Device, command: LightCommand) -> None:
        """Executa o comando e só retorna após a confirmação do dispositivo."""

    @abstractmethod
    async def run_flow(self, device: Device, flow: Flow) -> None:
        """Executa uma sequência de passos no dispositivo."""

    @abstractmethod
    async def stop_flow(self, device: Device) -> None: ...

    @abstractmethod
    async def refresh(self, device: Device) -> None:
        """Consulta o estado atual do dispositivo."""

    async def set_name(self, device: Device, name: str) -> None:
        raise NotImplementedError

    async def set_default(self, device: Device) -> None:
        raise NotImplementedError

    async def connect(self, device: Device) -> None:
        """Garante (re)conexão do dispositivo."""

    async def forget(self, device: Device) -> None:
        """Libera recursos ao remover o dispositivo."""

    async def diagnose(self, device: Device) -> dict[str, Any]:
        return {}

    def status(self) -> dict[str, Any]:
        return {}
