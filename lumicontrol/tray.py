"""Aplicativo de bandeja do Windows (também funciona em Linux/macOS com pystray).

Permite iniciar, parar e reiniciar o servidor, abrir a interface, ver o endereço
para o celular e consultar os dispositivos conectados. Requer ``pystray`` e
``Pillow`` (``pip install -r requirements-tray.txt``).
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from . import APP_NAME, __version__
from .config import load_config
from .security import CONTROL_HEADER

EXIT_RESTART = 3
WEB = Path(__file__).resolve().parent / "web"


class TrayApp:
    def __init__(self, open_browser: bool = True):
        import pystray  # noqa: F401 - valida a dependência cedo

        self.cfg = load_config()
        self.proc: subprocess.Popen | None = None
        self.wanted = True  # o servidor deve estar rodando?
        self.status_text = "Iniciando…"
        self.urls: dict = {"local": f"{self.cfg.scheme}://localhost:{self.cfg.port}", "lan": []}
        self.summary: dict | None = None
        self.icon = None
        self._lock = threading.Lock()
        self.open_browser = open_browser and self.cfg.open_browser

    # ------------------------------------------------------------------ servidor
    def _command(self) -> list[str]:
        if getattr(sys, "frozen", False):
            return [sys.executable, "run", "--no-browser"]
        exe = sys.executable
        if exe.lower().endswith("pythonw.exe"):
            exe = exe[:-5] + ".exe" if Path(exe[:-5] + ".exe").exists() else exe
        return [exe, "-m", "lumicontrol", "run", "--no-browser"]

    def start_server(self) -> None:
        with self._lock:
            if self.proc and self.proc.poll() is None:
                return
            self.wanted = True
            flags = 0x08000000 if sys.platform.startswith("win") else 0  # CREATE_NO_WINDOW
            self.proc = subprocess.Popen(self._command(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         stdin=subprocess.DEVNULL, creationflags=flags,
                                         cwd=str(Path(__file__).resolve().parent.parent))
            self.status_text = "Iniciando…"
        self.refresh_menu()

    def stop_server(self) -> None:
        with self._lock:
            self.wanted = False
            proc = self.proc
        if proc and proc.poll() is None:
            try:
                self._api("POST", "/api/system/shutdown", {})
                proc.wait(timeout=8)
            except Exception:  # noqa: BLE001
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        self.status_text = "Servidor parado"
        self.summary = None
        self.refresh_menu()

    def restart_server(self) -> None:
        self.stop_server()
        time.sleep(0.5)
        self.start_server()

    def _api(self, method: str, path: str, body: dict | None = None) -> dict:
        token_path = self.cfg.control_token_path
        token = token_path.read_text(encoding="utf-8").strip() if token_path.exists() else ""
        req = urllib.request.Request(f"{self.cfg.scheme}://127.0.0.1:{self.cfg.port}{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={CONTROL_HEADER: token, "Content-Type": "application/json"})
        ctx = None
        if self.cfg.scheme == "https":
            import ssl

            ctx = ssl._create_unverified_context()  # noqa: S323 - somente loopback
        with urllib.request.urlopen(req, timeout=3, context=ctx) as resp:  # noqa: S310
            return json.loads(resp.read().decode())

    def _monitor(self) -> None:
        while True:
            proc = self.proc
            if proc is not None and proc.poll() is not None:
                code = proc.returncode
                self.proc = None
                if code == EXIT_RESTART or (self.wanted and code not in (0,)):
                    time.sleep(1 if code == EXIT_RESTART else 5)
                    if self.wanted or code == EXIT_RESTART:
                        self.start_server()
                        continue
                else:
                    self.wanted = False
                    self.status_text = "Servidor parado"
                    self.summary = None
                    self.refresh_menu()
            if self.proc is not None:
                try:
                    info = self._api("GET", "/api/system")
                    self.urls = info["urls"]
                    self.summary = self._api("GET", "/api/summary")
                    self.status_text = f"Em execução — v{info['version']}"
                except Exception:  # noqa: BLE001
                    self.status_text = "Iniciando…"
                self.refresh_menu()
            time.sleep(5)

    # ------------------------------------------------------------------ menu
    def open_ui(self, *_):
        webbrowser.open(self.urls.get("local") or f"http://localhost:{self.cfg.port}")

    def show_mobile(self, *_):
        lan = self.urls.get("lan") or []
        if lan:
            msg = "No celular (mesma rede Wi-Fi), acesse:\n" + "\n".join(lan)
        else:
            msg = "Acesso pela rede local desativado. Ative em Configurações → Acesso pela rede local."
        self._notify(msg)

    def show_devices(self, *_):
        s = self.summary
        if not s:
            self._notify("Servidor não está em execução.")
            return
        self._notify(f"{s['online']} de {s['total']} dispositivos online, {s['on']} ligados, {s['offline']} offline.")

    def _notify(self, msg: str) -> None:
        try:
            self.icon.notify(msg, APP_NAME)
        except Exception:  # noqa: BLE001
            print(msg)

    def toggle_autostart(self, *_):
        from .winutil import is_autostart_enabled, set_autostart

        res = set_autostart(not is_autostart_enabled())
        if not res.get("ok"):
            self._notify(res.get("error", "Falha"))
        self.refresh_menu()

    def quit(self, *_):
        self.stop_server()
        self.icon.stop()

    def _menu(self):
        import pystray
        from pystray import MenuItem as Item

        from .winutil import IS_WINDOWS, is_autostart_enabled

        running = self.proc is not None and self.proc.poll() is None
        s = self.summary
        devices = f"Dispositivos: {s['online']}/{s['total']} online, {s['on']} ligados" if s else "Dispositivos: —"
        return pystray.Menu(
            Item(f"{APP_NAME} {__version__}", None, enabled=False),
            Item(self.status_text, None, enabled=False),
            pystray.Menu.SEPARATOR,
            Item("Abrir LumiControl", self.open_ui, default=True, enabled=running),
            Item("Endereço para o celular", self.show_mobile, enabled=running),
            Item(devices, self.show_devices, enabled=running),
            pystray.Menu.SEPARATOR,
            Item("Iniciar servidor", lambda *_: self.start_server(), enabled=not running),
            Item("Parar servidor", lambda *_: threading.Thread(target=self.stop_server).start(), enabled=running),
            Item("Reiniciar servidor", lambda *_: threading.Thread(target=self.restart_server).start(),
                 enabled=running),
            pystray.Menu.SEPARATOR,
            Item("Iniciar com o Windows", self.toggle_autostart, checked=lambda _: is_autostart_enabled(),
                 enabled=IS_WINDOWS),
            Item("Sair", self.quit),
        )

    def refresh_menu(self) -> None:
        if self.icon is not None:
            self.icon.menu = self._menu()
            try:
                self.icon.update_menu()
            except Exception:  # noqa: BLE001
                pass

    def run(self) -> None:
        import pystray
        from PIL import Image

        image = Image.open(WEB / "assets" / "icon-192.png")
        self.icon = pystray.Icon("LumiControl", image, APP_NAME, menu=self._menu())
        self.start_server()
        threading.Thread(target=self._monitor, daemon=True).start()
        if self.open_browser:
            threading.Timer(3.0, self.open_ui).start()
        self.icon.run()


def main(open_browser: bool = True) -> int:
    try:
        TrayApp(open_browser=open_browser).run()
    except ImportError:
        print("O aplicativo de bandeja requer: pip install -r requirements-tray.txt")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
