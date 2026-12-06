"""Integração com o Windows: inicialização automática e utilidades de plataforma."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .config import install_dir

IS_WINDOWS = sys.platform.startswith("win")


def startup_folder() -> Path | None:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def startup_script() -> Path | None:
    folder = startup_folder()
    return folder / "LumiControl.vbs" if folder else None


def is_autostart_enabled() -> bool:
    path = startup_script()
    return bool(path and path.exists())


def set_autostart(enabled: bool) -> dict:
    """Cria/remove um atalho silencioso na pasta Inicializar do usuário (sem privilégios de administrador)."""
    if not IS_WINDOWS:
        return {"ok": False, "error": "Inicialização automática disponível apenas no Windows."}
    path = startup_script()
    if path is None:
        return {"ok": False, "error": "Pasta Inicializar não encontrada."}
    if not enabled:
        path.unlink(missing_ok=True)
        return {"ok": True, "enabled": False}
    base = install_dir()
    if getattr(sys, "frozen", False):
        command = f'""{sys.executable}"" --tray'
    else:
        command = f'""{base / "iniciar.bat"}"" /silent'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        'Set sh = CreateObject("WScript.Shell")\r\n'
        f'sh.CurrentDirectory = "{base}"\r\n'
        f'sh.Run "{command}", 0, False\r\n',
        encoding="utf-8",
    )
    return {"ok": True, "enabled": True, "path": str(path)}
