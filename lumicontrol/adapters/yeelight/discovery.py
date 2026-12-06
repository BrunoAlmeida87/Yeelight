"""Descoberta de dispositivos Yeelight (busca ativa e escuta passiva de anúncios)."""

from __future__ import annotations

import asyncio
import logging
import socket
import struct
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from .protocol import DISCOVERY_PORT, MULTICAST_ADDR, SEARCH_MESSAGE, DiscoveryInfo, parse_discovery

log = logging.getLogger("lumicontrol.yeelight.discovery")


@dataclass
class SearchReport:
    """Resultado detalhado de uma busca (usado também pelo diagnóstico)."""

    devices: dict[str, DiscoveryInfo] = field(default_factory=dict)
    sent: list[dict] = field(default_factory=list)  # {"source": ip, "target": addr, "ok": bool, "error": str}
    responses: int = 0
    first_response_ms: float | None = None
    duration_ms: float = 0.0


class _Collector(asyncio.DatagramProtocol):
    def __init__(self, on_message: Callable[[bytes, tuple], None]):
        self.on_message = on_message

    def datagram_received(self, data: bytes, addr: tuple) -> None:
        self.on_message(data, addr)

    def error_received(self, exc: Exception) -> None:  # pragma: no cover - depende do SO
        log.debug("erro UDP: %s", exc)


def _make_search_socket(source_ip: str | None) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    if source_ip:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(source_ip))
    sock.bind((source_ip or "0.0.0.0", 0))
    sock.setblocking(False)
    return sock


async def search(
    source_ips: Iterable[str] | None = None,
    *,
    timeout: float = 3.0,
    unicast_targets: Iterable[tuple[str, int]] = (),
    multicast: bool = True,
    repeats: int = 2,
) -> SearchReport:
    """Envia M-SEARCH e coleta respostas por ``timeout`` segundos.

    ``source_ips``: IPs locais das interfaces a usar (None = interface padrão).
    ``unicast_targets``: endereços (ip, porta) para busca direta — usado no
    cadastro manual por IP e pelo simulador.
    """
    loop = asyncio.get_running_loop()
    report = SearchReport()
    start = time.monotonic()
    transports: list[asyncio.DatagramTransport] = []

    def on_message(data: bytes, addr: tuple) -> None:
        info = parse_discovery(data, fallback_host=addr[0])
        if info is None:
            return
        report.responses += 1
        if report.first_response_ms is None:
            report.first_response_ms = (time.monotonic() - start) * 1000
        report.devices[info.id] = info

    sources = list(source_ips) if source_ips else [None]
    targets: list[tuple[str, int]] = []
    if multicast:
        targets.append((MULTICAST_ADDR, DISCOVERY_PORT))
    targets.extend(unicast_targets)

    for src in sources:
        try:
            sock = _make_search_socket(src)
            transport, _ = await loop.create_datagram_endpoint(lambda: _Collector(on_message), sock=sock)
            transports.append(transport)
        except OSError as exc:
            report.sent.append({"source": src or "padrão", "target": "-", "ok": False, "error": str(exc)})
            continue
        for target in targets:
            # Envios com destino unicast saem apenas uma vez por busca
            if target[0] != MULTICAST_ADDR and transports.index(transport) > 0:
                continue
            try:
                transport.sendto(SEARCH_MESSAGE, target)
                report.sent.append({"source": src or "padrão", "target": f"{target[0]}:{target[1]}", "ok": True,
                                    "error": ""})
            except OSError as exc:
                report.sent.append({"source": src or "padrão", "target": f"{target[0]}:{target[1]}", "ok": False,
                                    "error": str(exc)})
    try:
        # Repete o envio (UDP pode perder pacotes) e aguarda respostas
        for i in range(max(1, repeats)):
            await asyncio.sleep(timeout / max(1, repeats))
            if i < repeats - 1:
                for transport in transports:
                    for target in targets:
                        try:
                            transport.sendto(SEARCH_MESSAGE, target)
                        except OSError:
                            pass
    finally:
        for transport in transports:
            transport.close()
    report.duration_ms = (time.monotonic() - start) * 1000
    return report


class AdvertisementListener:
    """Escuta anúncios NOTIFY enviados pelos dispositivos ao grupo multicast."""

    def __init__(self, callback: Callable[[DiscoveryInfo], None], interface_ips: Iterable[str] = ()):
        self.callback = callback
        self.interface_ips = list(interface_ips)
        self.transport: asyncio.DatagramTransport | None = None
        self.error: str | None = None
        self.received = 0

    async def start(self) -> bool:
        loop = asyncio.get_running_loop()
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.bind(("", DISCOVERY_PORT))
            joined = 0
            for ip in self.interface_ips or ["0.0.0.0"]:
                mreq = struct.pack("4s4s", socket.inet_aton(MULTICAST_ADDR), socket.inet_aton(ip))
                try:
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
                    joined += 1
                except OSError as exc:
                    log.debug("não foi possível entrar no grupo multicast em %s: %s", ip, exc)
            if joined == 0:
                raise OSError("nenhuma interface aceitou o grupo multicast")
            sock.setblocking(False)

            def on_message(data: bytes, addr: tuple) -> None:
                info = parse_discovery(data, fallback_host=addr[0])
                if info is not None:
                    self.received += 1
                    self.callback(info)

            self.transport, _ = await loop.create_datagram_endpoint(lambda: _Collector(on_message), sock=sock)
            self.error = None
            log.info("Escutando anúncios Yeelight em UDP %d", DISCOVERY_PORT)
            return True
        except OSError as exc:
            self.error = str(exc)
            log.warning("Escuta passiva de anúncios indisponível: %s", exc)
            return False

    def stop(self) -> None:
        if self.transport is not None:
            self.transport.close()
            self.transport = None
