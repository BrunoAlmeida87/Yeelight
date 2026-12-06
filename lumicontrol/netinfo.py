"""Informações sobre as interfaces de rede locais."""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import asdict, dataclass

try:  # ifaddr é leve e puro Python; fallback garante funcionamento mínimo
    import ifaddr
except ImportError:  # pragma: no cover
    ifaddr = None


@dataclass
class Interface:
    name: str
    description: str
    ip: str
    prefix: int
    network: str
    private: bool
    loopback: bool
    link_local: bool

    @property
    def usable(self) -> bool:
        return not self.loopback and not self.link_local

    def to_dict(self) -> dict:
        d = asdict(self)
        d["usable"] = self.usable
        return d


def list_interfaces() -> list[Interface]:
    result: list[Interface] = []
    if ifaddr is not None:
        for adapter in ifaddr.get_adapters():
            for ip in adapter.ips:
                if not isinstance(ip.ip, str):  # IPv6 vem como tupla
                    continue
                try:
                    iface = ipaddress.IPv4Interface(f"{ip.ip}/{ip.network_prefix}")
                except ValueError:
                    continue
                result.append(
                    Interface(
                        name=str(adapter.nice_name or adapter.name),
                        description=str(adapter.name),
                        ip=str(iface.ip),
                        prefix=iface.network.prefixlen,
                        network=str(iface.network),
                        private=iface.ip.is_private,
                        loopback=iface.ip.is_loopback,
                        link_local=iface.ip.is_link_local,
                    )
                )
    if not result:
        ip = guess_primary_ip()
        if ip:
            addr = ipaddress.IPv4Address(ip)
            result.append(Interface("default", "default", ip, 24, str(ipaddress.IPv4Network(f"{ip}/24", strict=False)),
                                    addr.is_private, addr.is_loopback, addr.is_link_local))
    return result


def guess_primary_ip() -> str | None:
    """IP usado para a rota padrão (não envia pacotes: UDP connect é local)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def lan_ips() -> list[str]:
    """IPs IPv4 utilizáveis para acesso pela rede local, com o principal primeiro."""
    ips = [i.ip for i in list_interfaces() if i.usable and i.private]
    primary = guess_primary_ip()
    if primary in ips:
        ips.remove(primary)
        ips.insert(0, primary)
    return list(dict.fromkeys(ips))


def same_subnet(ip: str, interfaces: list[Interface] | None = None) -> Interface | None:
    try:
        addr = ipaddress.IPv4Address(ip)
    except ValueError:
        return None
    for iface in interfaces if interfaces is not None else list_interfaces():
        if iface.usable and addr in ipaddress.IPv4Network(iface.network):
            return iface
    return None


def is_private_host(host: str) -> bool:
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return addr.is_private or addr.is_loopback or addr.is_link_local
