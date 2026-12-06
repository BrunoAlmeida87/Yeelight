"""Criação da aplicação FastAPI (backend + interface web na mesma aplicação)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import __version__
from .adapters.registry import create_adapters
from .config import Config, Settings, load_config
from .core.automations import AutomationEngine
from .core.events import EventBus
from .core.hub import Hub
from .db import Database
from .netinfo import lan_ips
from .security import LoginLimiter, SecurityMiddleware
from .simulator.bulb import SimulatorHub

log = logging.getLogger("lumicontrol")
WEB_DIR = Path(__file__).resolve().parent / "web"

BUILTIN_SCENES: list[dict[str, Any]] = [
    {"name": "Cinema", "icon": "film", "color": "#4b3bd6", "transition_ms": 1500,
     "default_state": {"power": True, "brightness": 12, "rgb": "#3b2a9e"}},
    {"name": "Relaxamento", "icon": "leaf", "color": "#ff9a3c", "transition_ms": 1500,
     "default_state": {"power": True, "brightness": 40, "color_temp": 2700}},
    {"name": "Leitura", "icon": "book", "color": "#ffe2b0", "transition_ms": 800,
     "default_state": {"power": True, "brightness": 85, "color_temp": 4000}},
    {"name": "Trabalho", "icon": "briefcase", "color": "#d8ecff", "transition_ms": 800,
     "default_state": {"power": True, "brightness": 100, "color_temp": 5000}},
    {"name": "Iluminação noturna", "icon": "moon", "color": "#ff7a1a", "transition_ms": 2000,
     "default_state": {"power": True, "brightness": 3, "rgb": "#ff6a00"}},
    {"name": "Festa", "icon": "sparkles", "color": "#ff2fb3", "transition_ms": 400,
     "default_state": {"effect": "party", "brightness": 100}},
    {"name": "Boa noite", "icon": "bed", "color": "#5a5f8c", "transition_ms": 3000,
     "default_state": {"effect": "fade_off", "duration_s": 120}},
    {"name": "Bom dia", "icon": "sun", "color": "#ffd166", "transition_ms": 4000,
     "default_state": {"power": True, "brightness": 100, "color_temp": 4500}},
]


class AppState:
    """Objetos compartilhados da aplicação (acessíveis em ``request.app.state.lumi``)."""

    def __init__(self, config: Config):
        self.config = config
        config.data_dir.mkdir(parents=True, exist_ok=True)
        self.db = Database(config.db_path, config.backups_dir)
        self.settings = Settings(self.db)
        self.events = EventBus()
        self.hub = Hub(self.db, self.settings, self.events)
        self.automations = AutomationEngine(self.hub)
        self.simulator: SimulatorHub | None = None
        self.login_limiter = LoginLimiter()
        self.control_token = self._load_control_token()
        self.exit_code = 0
        self.server: Any = None  # uvicorn.Server, quando executado via run()
        self.update_info: dict[str, Any] | None = None

    def _load_control_token(self) -> str:
        path = self.config.control_token_path
        if path.exists():
            token = path.read_text(encoding="utf-8").strip()
            if token:
                return token
        token = secrets.token_urlsafe(32)
        path.write_text(token, encoding="utf-8")
        with contextlib.suppress(OSError):
            os.chmod(path, 0o600)
        return token

    def urls(self) -> dict[str, Any]:
        scheme = self.config.scheme
        port = self.config.port
        local = f"{scheme}://localhost:{port}"
        lan = [f"{scheme}://{ip}:{port}" for ip in lan_ips()] if self.config.lan_enabled else []
        return {"local": local, "lan": lan, "lan_enabled": self.config.lan_enabled}

    def seed(self) -> None:
        if not self.settings.get("scenes_seeded"):
            for scene in BUILTIN_SCENES:
                self.db.save_scene(None, {**scene, "builtin": True, "target": {"type": "all"}})
            self.settings.set("scenes_seeded", True)

    def request_exit(self, code: int) -> None:
        self.exit_code = code
        if self.server is not None:
            self.server.should_exit = True


@asynccontextmanager
async def lifespan(app: FastAPI):
    state: AppState = app.state.lumi
    cfg = state.config
    state.seed()
    yeelight_opts = dict(cfg.yeelight)
    if cfg.simulation_enabled:
        state.simulator = SimulatorHub(count=int(cfg.simulation.get("devices", 4)),
                                       seed=int(cfg.simulation.get("seed", 7)))
        await state.simulator.start()
        yeelight_opts["unicast_targets"] = [state.simulator.discovery_target]
        yeelight_opts.setdefault("search_timeout", 1.0)
        if cfg.simulation.get("only", True):
            # somente dispositivos simulados (não envia multicast para a rede real)
            yeelight_opts["multicast"] = False
        log.warning("MODO DE SIMULAÇÃO ATIVO — %d dispositivos simulados", len(state.simulator.bulbs))
    for adapter in create_adapters(state.hub, {"yeelight": yeelight_opts}):
        state.hub.register_adapter(adapter)
    await state.hub.start()
    await state.automations.start()
    update_task = None
    if cfg.check_updates and not os.environ.get("LUMICONTROL_NO_UPDATE_CHECK"):
        update_task = asyncio.create_task(_check_updates_later(state))
    log.info("LumiControl %s pronto", __version__)
    try:
        yield
    finally:
        if update_task:
            update_task.cancel()
        await state.automations.stop()
        await state.hub.stop()
        if state.simulator:
            await state.simulator.stop()
        state.db.close()
        log.info("LumiControl encerrado")


async def _check_updates_later(state: AppState) -> None:
    from . import updater

    await asyncio.sleep(20)
    try:
        info = await asyncio.to_thread(updater.check, state.config.update_repo)
        state.update_info = info
        if info.get("newer"):
            log.info("Nova versão disponível: %s", info.get("latest"))
            state.events.publish("update_available", info)
    except Exception:  # noqa: BLE001
        log.debug("Verificação de atualização falhou", exc_info=True)


def create_app(config: Config | None = None) -> FastAPI:
    config = config or load_config()
    app = FastAPI(
        title="LumiControl API",
        version=__version__,
        description="API local do LumiControl para controle de iluminação Yeelight via LAN Control.",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    state = AppState(config)
    app.state.lumi = state

    from .api.routes import router
    from .api.ws import ws_router

    app.include_router(router)
    app.include_router(ws_router)
    app.add_middleware(SecurityMiddleware, state=state)
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app
