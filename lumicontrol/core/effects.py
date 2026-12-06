"""Efeitos de iluminação genéricos (sequências de passos).

Cada efeito é descrito como uma lista de passos ``FlowStep`` independentes de
fabricante. O adaptador converte para o protocolo do dispositivo (no Yeelight,
``start_cf``), o que executa a animação no próprio dispositivo sem consumir a
cota de comandos. Dispositivos sem suporte a fluxos recebem uma versão
simplificada executada pelo servidor (ver ``hub.Hub._ramp_fallback``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .models import Device

StepKind = Literal["rgb", "ct", "sleep"]
EndAction = Literal["recover", "stay", "off"]

MAX_STEP_MS = 5 * 60 * 1000  # passos longos são divididos


@dataclass
class Step:
    duration_ms: int
    kind: StepKind
    value: int  # rgb (inteiro) ou Kelvin
    brightness: int  # 1..100 ou -1 (manter)


@dataclass
class Flow:
    steps: list[Step]
    loops: int  # 0 = infinito
    end: EndAction


@dataclass
class EffectInfo:
    id: str
    name: str
    description: str
    needs_color: bool = False
    timed: bool = False  # aceita duração em segundos
    default_duration_s: int | None = None


EFFECTS: dict[str, EffectInfo] = {
    e.id: e
    for e in [
        EffectInfo("candle", "Vela", "Cintilação quente e suave"),
        EffectInfo("breathe", "Respirar", "Intensidade sobe e desce lentamente"),
        EffectInfo("party", "Festa", "Cores vivas alternando rapidamente", needs_color=True),
        EffectInfo("rainbow", "Arco-íris", "Ciclo lento por todas as cores", needs_color=True),
        EffectInfo("romance", "Romance", "Tons de vermelho e rosa", needs_color=True),
        EffectInfo("ocean", "Oceano", "Azuis e verdes suaves", needs_color=True),
        EffectInfo("alert", "Alerta", "Pisca 3 vezes e volta ao estado anterior"),
        EffectInfo("sunrise", "Nascer do sol", "Acende gradualmente, do âmbar ao branco", timed=True,
                   default_duration_s=900),
        EffectInfo("sunset", "Pôr do sol", "Esmaece gradualmente até apagar", timed=True, default_duration_s=900),
        EffectInfo("fade_off", "Desligamento gradual", "Reduz a intensidade e desliga", timed=True,
                   default_duration_s=600),
    ]
}


def rgb_int(hex_color: str) -> int:
    c = hex_color.lstrip("#")
    return int(c, 16)


def _split(duration_ms: int, kind: StepKind, value: int, start_b: int, end_b: int) -> list[Step]:
    """Divide uma transição longa em passos de até MAX_STEP_MS, interpolando o brilho."""
    n = max(1, -(-duration_ms // MAX_STEP_MS))
    steps = []
    for i in range(1, n + 1):
        b = round(start_b + (end_b - start_b) * i / n)
        steps.append(Step(duration_ms // n, kind, value, max(1, min(100, b))))
    return steps


def build_flow(device: Device, effect: str, *, duration_s: int | None = None, brightness: int | None = None,
               color: str | None = None, loops: int | None = None) -> Flow:
    if effect not in EFFECTS:
        raise ValueError(f"efeito desconhecido: {effect}")
    info = EFFECTS[effect]
    has_rgb = device.has("rgb")
    has_ct = device.has("color_temp")
    warm = max(device.ct_min, 2700) if has_ct else device.ct_min
    warmest = device.ct_min
    coolest = device.ct_max
    current_b = int(device.state.get("brightness") or 50)
    b = brightness or 100
    dur_ms = (duration_s or info.default_duration_s or 600) * 1000

    if effect == "candle":
        seq = [(800, 50), (500, 30), (700, 45), (400, 25), (900, 40), (600, 35)]
        return Flow([Step(d, "ct", warmest if has_ct else warm, int(x * b / 100) or 1) for d, x in seq],
                    loops if loops is not None else 0, "recover")
    if effect == "breathe":
        if has_rgb and color:
            val, kind = rgb_int(color), "rgb"
        else:
            val, kind = (device.state.get("color_temp") or warm), "ct"
        return Flow([Step(2000, kind, val, b), Step(2000, kind, val, max(1, b // 10))],
                    loops if loops is not None else 0, "recover")
    if effect == "alert":
        val, kind = (0xFF0000, "rgb") if has_rgb else (coolest, "ct")
        return Flow([Step(250, kind, val, 100), Step(250, kind, val, 1)], loops or 3, "recover")
    if effect in ("party", "rainbow", "romance", "ocean"):
        palettes = {
            "party": ([0xFF0040, 0x00FFAA, 0x7A00FF, 0xFFD000, 0x00A2FF, 0xFF5E00], 600),
            "rainbow": ([0xFF0000, 0xFF8000, 0xFFFF00, 0x00FF00, 0x00FFFF, 0x0000FF, 0x8000FF], 4000),
            "romance": ([0xFF0033, 0xC2185B, 0xFF4F81, 0x8E24AA], 5000),
            "ocean": ([0x0066FF, 0x00B3B3, 0x0044AA, 0x00CC88], 5000),
        }
        colors, step_ms = palettes[effect]
        if not has_rgb:  # degrada para variação de branco
            return Flow([Step(step_ms, "ct", coolest, b), Step(step_ms, "ct", warmest, max(1, b // 2))],
                        loops if loops is not None else 0, "recover")
        return Flow([Step(step_ms, "rgb", c, b) for c in colors], loops if loops is not None else 0, "recover")
    if effect == "sunrise":
        target_b = brightness or 100
        steps: list[Step] = []
        if has_rgb:
            steps.append(Step(50, "rgb", 0xFF2A00, 1))
            steps += _split(int(dur_ms * 0.3), "rgb", 0xFF7A1A, 1, max(1, target_b // 5))
            steps += _split(int(dur_ms * 0.3), "ct", warmest, max(1, target_b // 5), max(1, target_b // 2))
        else:
            steps.append(Step(50, "ct", warmest, 1))
            steps += _split(int(dur_ms * 0.6), "ct", warmest, 1, max(1, target_b // 2))
        steps += _split(int(dur_ms * 0.4), "ct", min(coolest, 4500) if has_ct else warm, max(1, target_b // 2),
                        target_b)
        return Flow(steps, 1, "stay")
    if effect == "sunset":
        steps = []
        if has_rgb:
            steps += _split(int(dur_ms * 0.4), "ct", warmest, current_b, max(1, current_b // 2))
            steps += _split(int(dur_ms * 0.6), "rgb", 0xFF4500, max(1, current_b // 2), 1)
        else:
            steps += _split(dur_ms, "ct", warmest, current_b, 1)
        return Flow(steps, 1, "off")
    if effect == "fade_off":
        if device.state.get("color_mode") == "rgb" and has_rgb and device.state.get("rgb"):
            kind, val = "rgb", rgb_int(device.state["rgb"])
        else:
            kind, val = "ct", int(device.state.get("color_temp") or warm)
        return Flow(_split(dur_ms, kind, val, current_b, 1), 1, "off")
    raise ValueError(f"efeito desconhecido: {effect}")  # pragma: no cover
