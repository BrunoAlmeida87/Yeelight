"""Configuração de inicialização (config.toml) e configurações de execução (banco)."""

from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import __version__


def install_dir() -> Path:
    """Pasta de instalação (onde ficam config.toml e data/)."""
    env = os.environ.get("LUMICONTROL_HOME")
    if env:
        return Path(env).resolve()
    if getattr(sys, "frozen", False):  # executável PyInstaller
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


@dataclass
class Config:
    host: str = "127.0.0.1"
    port: int = 8765
    data_dir: Path = field(default_factory=lambda: install_dir() / "data")
    log_level: str = "INFO"
    open_browser: bool = True
    tls_certfile: str = ""
    tls_keyfile: str = ""
    allowed_hosts: list[str] = field(default_factory=list)
    yeelight: dict[str, Any] = field(default_factory=dict)
    simulation: dict[str, Any] = field(default_factory=dict)
    update_repo: str = "BrunoAlmeida87/Yeelight"
    check_updates: bool = True
    config_path: Path | None = None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "lumicontrol.db"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def control_token_path(self) -> Path:
        return self.data_dir / "control.token"

    @property
    def pid_path(self) -> Path:
        return self.data_dir / "lumicontrol.pid"

    @property
    def lan_enabled(self) -> bool:
        return self.host not in ("127.0.0.1", "localhost", "::1")

    @property
    def simulation_enabled(self) -> bool:
        return bool(self.simulation.get("enabled", False))

    @property
    def scheme(self) -> str:
        return "https" if self.tls_certfile and self.tls_keyfile else "http"

    @property
    def version(self) -> str:
        return __version__


def load_config(path: Path | str | None = None, **overrides: Any) -> Config:
    base = install_dir()
    cfg_path = Path(path) if path else Path(os.environ.get("LUMICONTROL_CONFIG", base / "config.toml"))
    raw: dict[str, Any] = {}
    if cfg_path.exists():
        with open(cfg_path, "rb") as fh:
            raw = tomllib.load(fh)
    server = raw.get("server", {})
    cfg = Config(config_path=cfg_path)
    cfg.host = str(server.get("host", cfg.host))
    cfg.port = int(server.get("port", cfg.port))
    cfg.open_browser = bool(server.get("open_browser", cfg.open_browser))
    cfg.log_level = str(server.get("log_level", cfg.log_level)).upper()
    cfg.allowed_hosts = [str(h).lower() for h in server.get("allowed_hosts", [])]
    tls = raw.get("tls", {})
    cfg.tls_certfile = str(tls.get("certfile", ""))
    cfg.tls_keyfile = str(tls.get("keyfile", ""))
    data_dir = raw.get("paths", {}).get("data_dir")
    if data_dir:
        p = Path(data_dir)
        cfg.data_dir = p if p.is_absolute() else (base / p)
    cfg.yeelight = dict(raw.get("yeelight", {}))
    cfg.simulation = dict(raw.get("simulation", {}))
    upd = raw.get("updates", {})
    cfg.update_repo = str(upd.get("repository", cfg.update_repo))
    cfg.check_updates = bool(upd.get("check_on_start", cfg.check_updates))
    if os.environ.get("LUMICONTROL_SIMULATION") == "1":
        cfg.simulation["enabled"] = True
    for key, value in overrides.items():
        if value is not None:
            setattr(cfg, key, value)
    cfg.data_dir = Path(cfg.data_dir)
    return cfg


def write_server_options(cfg: Config, *, host: str | None = None, port: int | None = None) -> None:
    """Atualiza a seção [server] do config.toml preservando o restante do arquivo."""
    path = cfg.config_path or (install_dir() / "config.toml")
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    values = {}
    if host is not None:
        values["host"] = f'"{host}"'
    if port is not None:
        values["port"] = str(int(port))
    out: list[str] = []
    in_server = False
    seen_server = False
    written: set[str] = set()

    def flush() -> None:
        for k, v in values.items():
            if k not in written:
                out.append(f"{k} = {v}")
                written.add(k)

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_server:
                flush()
            in_server = stripped == "[server]"
            seen_server = seen_server or in_server
            out.append(line)
            continue
        if in_server:
            key = stripped.split("=", 1)[0].strip() if "=" in stripped and not stripped.startswith("#") else None
            if key in values:
                out.append(f"{key} = {values[key]}")
                written.add(key)
                continue
        out.append(line)
    if in_server:
        flush()
    if not seen_server:
        out += ["", "[server]"]
        flush()
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


DEFAULT_SETTINGS: dict[str, Any] = {
    "timezone": "America/Sao_Paulo",
    "network_interface": "auto",
    "default_transition_ms": 400,
    "theme": "auto",
    "favorite_colors": ["#ff4d4d", "#ff9f1c", "#ffd60a", "#2ec4b6", "#3a86ff", "#8338ec", "#ff5dc8", "#ffffff"],
    "language": "pt-BR",
    "remote_password_hash": "",
    "autostart": False,
    "setup_done": False,
    "dismissed_update": "",
}


class Settings:
    """Configurações editáveis pela interface, persistidas no banco."""

    def __init__(self, db):
        self.db = db
        self._cache = dict(DEFAULT_SETTINGS)
        self._cache.update(db.get_settings())

    def get(self, key: str, default: Any = None) -> Any:
        return self._cache.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._cache[key] = value
        self.db.set_setting(key, value)

    def public(self) -> dict[str, Any]:
        data = {k: v for k, v in self._cache.items() if k != "remote_password_hash"}
        data["password_set"] = bool(self._cache.get("remote_password_hash"))
        return data
