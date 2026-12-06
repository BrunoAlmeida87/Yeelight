"""Ferramentas de diagnóstico de rede e dos dispositivos."""

from __future__ import annotations

import asyncio
import platform
import socket
import sys
import time
from typing import Any

from . import __version__
from .adapters.yeelight.discovery import search
from .core.hub import Hub
from .netinfo import guess_primary_ip, list_interfaces, same_subnet

MAIN_METHODS = ["set_power", "toggle", "set_bright", "set_ct_abx", "set_rgb", "set_hsv", "start_cf", "stop_cf",
                "set_scene", "set_default", "set_name", "get_prop"]

LAN_CONTROL_HELP = [
    "Abra o aplicativo oficial Yeelight (ou Yeelight Pro / Mi Home, conforme o modelo).",
    "Toque na lâmpada → ícone de configurações (⚙) → 'Controle LAN' (LAN Control) → ative a opção.",
    "Repita para cada lâmpada. Algumas lâmpadas precisam ser desligadas e religadas após ativar.",
    "Nem todos os modelos Yeelight suportam o protocolo local (ex.: alguns modelos Bluetooth Mesh, "
    "linhas Yeelight Pro/Matter e alguns modelos recentes). Consulte a página do modelo.",
    "O computador e as lâmpadas devem estar na mesma rede (mesma faixa de IP/sub-rede). Redes de convidados "
    "e o 'isolamento de clientes Wi-Fi' (AP isolation) impedem a comunicação.",
    "No Windows, permita o Python/LumiControl no Firewall para redes 'Privadas' e defina sua rede Wi-Fi/Ethernet "
    "como 'Privada' (Configurações → Rede e Internet → Propriedades).",
    "Lâmpadas Yeelight usam Wi-Fi 2,4 GHz; roteadores com separação de bandas (2,4/5 GHz) podem isolar os "
    "clientes entre si.",
]


async def tcp_probe(host: str, port: int, timeout: float = 2.0) -> dict[str, Any]:
    t0 = time.monotonic()
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
        writer.close()
        try:
            await asyncio.wait_for(writer.wait_closed(), timeout=1)
        except Exception:  # noqa: BLE001
            pass
        return {"ok": True, "ms": round((time.monotonic() - t0) * 1000, 1)}
    except TimeoutError:
        return {"ok": False, "error": "tempo esgotado"}
    except OSError as exc:
        return {"ok": False, "error": exc.strerror or str(exc)}


def udp_bind_test() -> dict[str, Any]:
    result: dict[str, Any] = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.bind(("0.0.0.0", 0))
        result["ephemeral_bind"] = True
    except OSError as exc:
        result["ephemeral_bind"] = False
        result["error"] = str(exc)
    finally:
        s.close()
    return result


async def run_diagnostics(hub: Hub, config, include_devices: bool = True) -> dict[str, Any]:
    started = time.time()
    interfaces = list_interfaces()
    usable = [i for i in interfaces if i.usable]
    yeelight = hub.adapters.get("yeelight")
    simulation = bool(getattr(config, "simulation_enabled", False))
    report: dict[str, Any] = {
        "generated_at": started,
        "version": __version__,
        "system": {
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "hostname": socket.gethostname(),
            "primary_ip": guess_primary_ip(),
            "bind_host": config.host,
            "port": config.port,
            "lan_access": config.lan_enabled,
            "simulation": simulation,
        },
        "interfaces": [i.to_dict() for i in interfaces],
        "checks": [],
        "devices": [],
        "help": LAN_CONTROL_HELP,
    }
    checks: list[dict[str, Any]] = report["checks"]

    def add(id_: str, title: str, status: str, detail: str, hint: str = "") -> None:
        checks.append({"id": id_, "title": title, "status": status, "detail": detail, "hint": hint})

    # Interfaces
    if not usable:
        add("interfaces", "Interfaces de rede", "fail", "Nenhuma interface IPv4 ativa encontrada.",
            "Verifique se o computador está conectado à rede Wi-Fi/Ethernet.")
    else:
        private = [i for i in usable if i.private]
        add("interfaces", "Interfaces de rede", "ok" if private else "warn",
            ", ".join(f"{i.name}: {i.ip}/{i.prefix}" for i in usable),
            "" if private else "Nenhuma interface em faixa de rede privada (ex.: 192.168.x.x).")
        if len(private) > 1:
            add("multi_iface", "Várias interfaces", "info",
                f"{len(private)} interfaces privadas encontradas (VPN, máquinas virtuais, etc.).",
                "Se as lâmpadas não aparecerem, escolha a interface correta em Configurações → Rede.")

    # UDP
    udp = udp_bind_test()
    add("udp", "Comunicação UDP", "ok" if udp.get("ephemeral_bind") else "fail",
        "Socket UDP criado com sucesso." if udp.get("ephemeral_bind") else f"Falha: {udp.get('error')}")

    # Escuta passiva
    if yeelight is not None:
        st = yeelight.status()
        listener = st["listener"]
        if not yeelight.multicast:
            add("listener", "Escuta de anúncios (UDP 1982)", "info",
                "Desativada: modo de simulação exclusivo (a rede real não é consultada).")
        elif listener["active"]:
            add("listener", "Escuta de anúncios (UDP 1982)", "ok",
                f"Ativa. Anúncios recebidos: {listener['received']}.")
        else:
            add("listener", "Escuta de anúncios (UDP 1982)", "warn",
                f"Indisponível: {listener['error'] or 'desconhecido'}.",
                "Outro programa pode estar usando a porta 1982. A busca ativa continua funcionando.")

    # Busca multicast
    if yeelight is not None and yeelight.multicast:
        ips = yeelight.interface_ips()
        report_search = await search(ips, timeout=3.0, multicast=True)
        sent_ok = [s for s in report_search.sent if s["ok"]]
        found = len(report_search.devices)
        if not sent_ok:
            add("multicast", "Descoberta multicast", "fail", "Não foi possível enviar a busca multicast.",
                "; ".join(s["error"] for s in report_search.sent if s["error"]))
        elif found == 0:
            known = [d for d in hub.devices.values() if not d.simulated]
            hint = ("Nenhuma resposta. Verifique se o 'Controle LAN' está ativado no app Yeelight e se o firewall do "
                    "Windows permite o Python em redes Privadas.")
            if known and any(d.online for d in known):
                hint = ("Há dispositivos conectados por TCP, mas a busca não recebeu respostas: provável bloqueio de "
                        "UDP/multicast pelo firewall ou roteador (IGMP snooping/isolamento).")
            add("multicast", "Descoberta multicast", "warn", f"Busca enviada por {len(ips)} interface(s); "
                f"0 respostas em 3 s.", hint)
        else:
            add("multicast", "Descoberta multicast", "ok",
                f"{found} dispositivo(s) responderam (primeira resposta em "
                f"{report_search.first_response_ms:.0f} ms).")

    # Dispositivos
    if include_devices:
        devices = list(hub.devices.values())
        probes = await asyncio.gather(*(tcp_probe(d.host, d.port) for d in devices)) if devices else []
        for dev, probe in zip(devices, probes, strict=True):
            subnet = same_subnet(dev.host, interfaces)
            entry = {
                "id": dev.id, "name": dev.name, "host": dev.host, "port": dev.port, "model": dev.model,
                "firmware": dev.firmware, "status": dev.status, "simulated": dev.simulated,
                "tcp": probe, "same_subnet": bool(subnet) or dev.host.startswith("127."),
                "latency_ms": round(dev.latency_ms, 1) if dev.latency_ms is not None else None,
                "last_error": dev.last_error,
                "capabilities": dev.capabilities,
                "unsupported": sorted(set(MAIN_METHODS) - set(dev.support)) if dev.support else [],
                "issues": [],
            }
            if not entry["same_subnet"]:
                entry["issues"].append("O dispositivo está em outra sub-rede (VLAN, rede de convidados ou outro "
                                       "roteador). Comunicação pode ser bloqueada.")
            if not probe["ok"]:
                entry["issues"].append(f"Sem conexão TCP em {dev.host}:{dev.port} ({probe.get('error')}). "
                                       "Lâmpada desligada da energia, IP alterado, Controle LAN desativado ou "
                                       "isolamento de clientes Wi-Fi.")
            elif dev.status != "online":
                entry["issues"].append("Porta TCP acessível, mas a conexão de controle não está ativa. Pode haver "
                                       "4 conexões simultâneas em uso (limite do dispositivo).")
            if entry["latency_ms"] and entry["latency_ms"] > 500:
                entry["issues"].append("Tempo de resposta elevado: sinal Wi-Fi fraco ou rede congestionada.")
            report["devices"].append(entry)
        offline = [d for d in report["devices"] if not d["tcp"]["ok"]]
        if devices:
            add("tcp", "Comunicação TCP com dispositivos", "ok" if not offline else
                ("fail" if len(offline) == len(devices) else "warn"),
                f"{len(devices) - len(offline)} de {len(devices)} dispositivo(s) acessíveis.",
                "Se nenhum responde mas aparecem na descoberta, verifique isolamento de clientes Wi-Fi." if offline
                else "")
        else:
            add("tcp", "Comunicação TCP com dispositivos", "info", "Nenhum dispositivo cadastrado ainda.",
                "Use 'Buscar dispositivos' ou adicione manualmente pelo IP.")

    if simulation:
        add("simulation", "Modo de simulação", "info",
            "Ativo: dispositivos marcados como SIMULADO não são lâmpadas reais.")
    report["duration_ms"] = round((time.time() - started) * 1000)
    return report
