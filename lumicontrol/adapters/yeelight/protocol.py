"""Yeelight LAN Control (Inter-Operation Spec) — mensagens e utilidades puras.

Este módulo não faz E/S: apenas monta e interpreta mensagens do protocolo, o que
facilita os testes. Referência: "Yeelight WiFi Light Inter-Operation Specification".

Resumo do protocolo:
- Descoberta: M-SEARCH (estilo SSDP) via UDP multicast 239.255.255.250:1982; a
  lâmpada responde em unicast com cabeçalhos (id, model, fw_ver, support, ...).
  Lâmpadas também anunciam espontaneamente (NOTIFY) ao entrar na rede.
- Controle: TCP (normalmente porta 55443, informada em ``Location``), mensagens
  JSON terminadas em ``\\r\\n``: ``{"id": 1, "method": "set_power", "params": [...]}``.
- Respostas: ``{"id": 1, "result": ["ok"]}`` ou ``{"id": 1, "error": {...}}``.
- Notificações: ``{"method": "props", "params": {"power": "on"}}``.
- O protocolo NÃO é autenticado nem criptografado.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

MULTICAST_ADDR = "239.255.255.250"
DISCOVERY_PORT = 1982
DEFAULT_CONTROL_PORT = 55443

SEARCH_MESSAGE = (
    "M-SEARCH * HTTP/1.1\r\n"
    f"HOST: {MULTICAST_ADDR}:{DISCOVERY_PORT}\r\n"
    'MAN: "ssdp:discover"\r\n'
    "ST: wifi_bulb\r\n"
).encode("ascii")

# Cabeçalho não oficial usado SOMENTE pelo simulador do LumiControl para que um
# dispositivo simulado nunca seja confundido com um dispositivo real.
SIMULATED_HEADER = "x-lumicontrol-simulated"

# Propriedades consultadas via get_prop
STATE_PROPS = [
    "power",
    "bright",
    "ct",
    "rgb",
    "hue",
    "sat",
    "color_mode",
    "flowing",
    "delayoff",
    "name",
    "music_on",
]

# color_mode no protocolo
COLOR_MODE_RGB = 1
COLOR_MODE_CT = 2
COLOR_MODE_HSV = 3
COLOR_MODE_NAMES = {COLOR_MODE_RGB: "rgb", COLOR_MODE_CT: "ct", COLOR_MODE_HSV: "hsv"}

# Modo opcional do set_power (4º parâmetro)
POWER_MODE_NORMAL = 0
POWER_MODE_CT = 1
POWER_MODE_RGB = 2
POWER_MODE_HSV = 3
POWER_MODE_CF = 4
POWER_MODE_NIGHT = 5

# Ações do start_cf ao terminar o fluxo
CF_ACTION_RECOVER = 0
CF_ACTION_STAY = 1
CF_ACTION_OFF = 2

# Modos de um passo de fluxo de cor
FLOW_MODE_COLOR = 1
FLOW_MODE_CT = 2
FLOW_MODE_SLEEP = 7

MIN_SMOOTH_MS = 30
MIN_FLOW_STEP_MS = 50

# Faixas de temperatura de cor por modelo (Kelvin). Baseado nas especificações
# públicas dos modelos; valores desconhecidos caem no padrão.
MODEL_CT_RANGES: dict[str, tuple[int, int]] = {
    "mono": (2700, 2700),
    "mono1": (2700, 2700),
    "mono5": (2700, 2700),
    "monob": (2700, 2700),
    "color": (1700, 6500),
    "color1": (1700, 6500),
    "color2": (2700, 6500),
    "color4": (1700, 6500),
    "color6": (1700, 6500),
    "colora": (1700, 6500),
    "colorb": (1700, 6500),
    "colorc": (2700, 6500),
    "stripe": (1700, 6500),
    "strip1": (1700, 6500),
    "strip2": (2700, 6500),
    "strip6": (2700, 6500),
    "bslamp": (1700, 6500),
    "bslamp1": (1700, 6500),
    "bslamp2": (1700, 6500),
    "bslamp3": (1700, 6500),
    "ceiling": (2700, 6500),
    "ceiling1": (2700, 6500),
    "ceiling2": (2700, 6500),
    "ceiling3": (2700, 6000),
    "ceiling4": (2700, 6500),
    "ceiling10": (2700, 6500),
    "ceiling13": (2700, 6500),
    "ceiling15": (2700, 6500),
    "ceiling20": (2700, 6500),
    "ceila": (2700, 6500),
    "ct_bulb": (2700, 6500),
    "ct2": (2700, 6500),
    "lamp": (2600, 5000),
    "lamp1": (2700, 5000),
    "lamp15": (2700, 6500),
    "desklamp": (2700, 6500),
}
DEFAULT_CT_RANGE = (1700, 6500)

# Métodos do protocolo -> capacidade lógica do LumiControl
METHOD_CAPABILITIES: dict[str, str] = {
    "set_power": "power",
    "toggle": "toggle",
    "set_bright": "brightness",
    "set_ct_abx": "color_temp",
    "set_rgb": "rgb",
    "set_hsv": "hsv",
    "start_cf": "flow",
    "stop_cf": "flow",
    "set_scene": "scene",
    "set_default": "default",
    "set_name": "name",
    "get_prop": "query",
    "cron_add": "timer",
    "cron_del": "timer",
    "set_music": "music",
    "set_adjust": "adjust",
}


class ProtocolError(Exception):
    """Erro devolvido pelo dispositivo ou mensagem inválida."""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


@dataclass
class DiscoveryInfo:
    """Informações anunciadas pelo dispositivo na descoberta."""

    id: str
    host: str
    port: int
    model: str = "unknown"
    fw_ver: str = ""
    support: list[str] = field(default_factory=list)
    name: str = ""
    props: dict[str, str] = field(default_factory=dict)
    simulated: bool = False

    @property
    def capabilities(self) -> list[str]:
        return capabilities_from_support(self.support)


VALID_ID = re.compile(r"^(0x)?[0-9a-fA-F]{1,32}$")


def normalize_id(raw: str) -> str:
    """Normaliza o identificador hexadecimal (ex.: ``0x000000000015243f``)."""
    raw = raw.strip().lower()
    if not raw.startswith("0x"):
        raw = "0x" + raw
    return raw


def parse_headers(data: bytes | str) -> tuple[str, dict[str, str]]:
    """Interpreta uma mensagem SSDP-like, devolvendo (linha inicial, cabeçalhos)."""
    if isinstance(data, bytes):
        data = data.decode("utf-8", errors="replace")
    lines = data.replace("\r\n", "\n").split("\n")
    start = lines[0].strip() if lines else ""
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        headers[key.strip().lower()] = value.strip()
    return start, headers


def parse_location(location: str) -> tuple[str, int]:
    """``yeelight://192.168.1.10:55443`` -> ("192.168.1.10", 55443)."""
    loc = location.strip()
    if "://" in loc:
        loc = loc.split("://", 1)[1]
    loc = loc.split("/", 1)[0]
    host, sep, port = loc.rpartition(":")
    if not sep:
        return loc, DEFAULT_CONTROL_PORT
    try:
        return host, int(port)
    except ValueError:
        return host, DEFAULT_CONTROL_PORT


def parse_discovery(data: bytes | str, fallback_host: str | None = None) -> DiscoveryInfo | None:
    """Converte uma resposta de busca ou anúncio NOTIFY em :class:`DiscoveryInfo`.

    Retorna ``None`` se a mensagem não for de um dispositivo Yeelight.
    """
    start, headers = parse_headers(data)
    start_upper = start.upper()
    if not (start_upper.startswith("HTTP/1.1 200") or start_upper.startswith("NOTIFY")):
        return None
    location = headers.get("location", "")
    if not location.lower().startswith("yeelight://"):
        return None
    if "id" not in headers or not VALID_ID.match(headers["id"].strip()):
        return None  # identificador ausente ou malformado (mensagem não confiável)
    host, port = parse_location(location)
    if not host and fallback_host:
        host = fallback_host
    known = {"location", "id", "model", "fw_ver", "support", "name", "cache-control", "date", "ext",
             "server", "host", "nts", SIMULATED_HEADER}
    props = {k: v for k, v in headers.items() if k not in known}
    # O protocolo não é autenticado: limita tamanhos de campos vindos da rede
    support = [s for s in headers.get("support", "").split() if s and len(s) <= 32][:64]
    return DiscoveryInfo(
        id=normalize_id(headers["id"]),
        host=host,
        port=port,
        model=(headers.get("model", "") or "unknown")[:40],
        fw_ver=headers.get("fw_ver", "")[:20],
        support=support,
        name=decode_name(headers.get("name", ""))[:60],
        props=props,
        simulated=headers.get(SIMULATED_HEADER, "") == "1",
    )


def decode_name(name: str) -> str:
    """Alguns firmwares enviam o nome em base64; mantemos o texto se não for o caso."""
    return name.strip()


def capabilities_from_support(support: list[str]) -> list[str]:
    caps = {METHOD_CAPABILITIES[m] for m in support if m in METHOD_CAPABILITIES}
    if "power" in caps or "toggle" in caps:
        caps.add("power")
    return sorted(caps)


def ct_range_for_model(model: str) -> tuple[int, int]:
    model = (model or "").lower()
    if model in MODEL_CT_RANGES:
        return MODEL_CT_RANGES[model]
    # tenta prefixos (ex.: "ceiling22" -> "ceiling")
    for prefix in ("ceiling", "color", "strip", "bslamp", "mono", "lamp", "desklamp", "ct"):
        if model.startswith(prefix):
            for key in (prefix, prefix + "1"):
                if key in MODEL_CT_RANGES:
                    return MODEL_CT_RANGES[key]
    return DEFAULT_CT_RANGE


def encode_command(request_id: int, method: str, params: list[Any] | None = None) -> bytes:
    msg = {"id": request_id, "method": method, "params": params if params is not None else []}
    return (json.dumps(msg, separators=(",", ":")) + "\r\n").encode("utf-8")


def decode_message(line: bytes | str) -> dict[str, Any]:
    if isinstance(line, bytes):
        line = line.decode("utf-8", errors="replace")
    line = line.strip()
    if not line:
        raise ProtocolError("mensagem vazia")
    try:
        msg = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"JSON inválido: {exc}") from exc
    if not isinstance(msg, dict):
        raise ProtocolError("mensagem não é um objeto JSON")
    return msg


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def effect_params(duration_ms: int | None) -> tuple[str, int]:
    """Converte duração em (effect, duration) válidos para o protocolo."""
    if not duration_ms or duration_ms < MIN_SMOOTH_MS:
        return "sudden", MIN_SMOOTH_MS
    return "smooth", int(duration_ms)


def rgb_to_int(r: int, g: int, b: int) -> int:
    return (int(clamp(r, 0, 255)) << 16) | (int(clamp(g, 0, 255)) << 8) | int(clamp(b, 0, 255))


def int_to_rgb(value: int) -> tuple[int, int, int]:
    value = int(value) & 0xFFFFFF
    return (value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    c = color.strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        raise ValueError(f"cor inválida: {color!r}")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{int(r):02x}{int(g):02x}{int(b):02x}"


def _int(value: Any, default: int | None = None) -> int | None:
    try:
        if value in ("", None):
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def props_to_state(props: dict[str, Any]) -> dict[str, Any]:
    """Converte propriedades do protocolo (strings) em estado normalizado.

    Só inclui chaves presentes em ``props``; valores vazios (não suportados)
    são ignorados.
    """
    state: dict[str, Any] = {}
    if props.get("power") in ("on", "off"):
        state["power"] = props["power"] == "on"
    if (v := _int(props.get("bright"))) is not None:
        state["brightness"] = int(clamp(v, 1, 100))
    if (v := _int(props.get("ct"))) is not None and v > 0:
        state["color_temp"] = v
    if (v := _int(props.get("rgb"))) is not None:
        state["rgb"] = rgb_to_hex(*int_to_rgb(v))
    if (v := _int(props.get("hue"))) is not None:
        state["hue"] = int(clamp(v, 0, 359))
    if (v := _int(props.get("sat"))) is not None:
        state["saturation"] = int(clamp(v, 0, 100))
    if (v := _int(props.get("color_mode"))) is not None and v in COLOR_MODE_NAMES:
        state["color_mode"] = COLOR_MODE_NAMES[v]
    if (v := _int(props.get("flowing"))) is not None:
        state["flowing"] = v == 1
    if (v := _int(props.get("delayoff"))) is not None:
        state["delay_off_min"] = v
    if (v := _int(props.get("music_on"))) is not None:
        state["music"] = v == 1
    if isinstance(props.get("name"), str) and props.get("name"):
        state["device_name"] = props["name"][:60]
    return state


@dataclass
class FlowStep:
    """Um passo de fluxo de cor (start_cf)."""

    duration_ms: int
    mode: int  # FLOW_MODE_COLOR / FLOW_MODE_CT / FLOW_MODE_SLEEP
    value: int  # rgb int ou Kelvin (ignorado no modo sleep)
    brightness: int  # 1..100, ou -1 para manter

    def encode(self) -> str:
        duration = max(MIN_FLOW_STEP_MS, int(self.duration_ms))
        bright = -1 if self.brightness == -1 else int(clamp(self.brightness, 1, 100))
        value = 0 if self.mode == FLOW_MODE_SLEEP else int(self.value)
        return f"{duration},{self.mode},{value},{bright}"


def encode_flow(steps: list[FlowStep]) -> str:
    if not steps:
        raise ValueError("fluxo vazio")
    return ",".join(step.encode() for step in steps)
