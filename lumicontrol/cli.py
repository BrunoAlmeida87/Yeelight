"""Linha de comando do LumiControl.

Uso: ``python -m lumicontrol [comando]``

Comandos:
  run (padrão)        inicia o servidor
  stop                encerra o servidor em execução
  status              mostra se o servidor está em execução e os endereços
  urls                mostra os endereços de acesso
  open                abre a interface no navegador
  tray                inicia o aplicativo de bandeja
  set-password        define a senha de acesso pela rede local
  lan on|off          habilita/desabilita o acesso pela rede local (requer reinício)
  autostart on|off    inicia com o Windows
  check-update        consulta a versão mais recente no GitHub
  update              atualiza para a versão mais recente (com backup)
  rollback            restaura o último backup de atualização
  backup              cria backup do banco de dados
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import urllib.error
import urllib.request
import webbrowser

from . import APP_NAME, __version__
from .config import load_config, write_server_options
from .security import CONTROL_HEADER

EXIT_RESTART = 3


def _safe_streams() -> None:
    """Garante que mensagens nunca derrubem o programa por causa da codificação.

    Quando a saída não é um console (servidor iniciado pela bandeja, executável sem janela ou saída
    redirecionada), o Windows usa a codificação regional (cp1252), que não tem caracteres como "→".
    """
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is None:  # executável sem console (LumiControl.exe)
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115
            continue
        try:
            if stream.isatty():
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass


def _banner(cfg, urls: dict) -> None:
    line = "=" * 64
    print(line)
    print(f"  {APP_NAME} {__version__} — controle local de iluminação")
    print(line)
    print(f"  Neste computador:   {urls['local']}")
    if urls["lan"]:
        for u in urls["lan"]:
            print(f"  Celular / rede:     {u}")
    else:
        print("  Acesso pela rede local: DESATIVADO (ative em Configurações → Acesso)")
    if cfg.simulation_enabled:
        print("  *** MODO DE SIMULAÇÃO: dispositivos simulados, não são lâmpadas reais ***")
    print("  As automações funcionam somente enquanto o servidor estiver em execução.")
    print("  Para encerrar: feche esta janela, use parar.bat ou o ícone da bandeja.")
    print(line, flush=True)


def run_server(args: argparse.Namespace) -> int:
    import asyncio

    import uvicorn

    from .app import create_app
    from .logsetup import setup_logging

    cfg = load_config(args.config, host=args.host, port=args.port)
    if args.simulate:
        cfg.simulation["enabled"] = True
    setup_logging(cfg.log_level, cfg.logs_dir)
    app = create_app(cfg)
    state = app.state.lumi
    ssl = {}
    if cfg.tls_certfile and cfg.tls_keyfile:
        ssl = {"ssl_certfile": cfg.tls_certfile, "ssl_keyfile": cfg.tls_keyfile}
    server = uvicorn.Server(uvicorn.Config(app, host=cfg.host, port=cfg.port, log_level="warning",
                                           access_log=False, ws_ping_interval=20, ws_ping_timeout=20,
                                           proxy_headers=False, server_header=False, **ssl))
    state.server = server
    cfg.pid_path.write_text(str(os.getpid()), encoding="utf-8")
    _banner(cfg, state.urls())
    if cfg.open_browser and not args.no_browser:
        import threading

        threading.Timer(1.5, lambda: webbrowser.open(state.urls()["local"])).start()
    try:
        asyncio.run(server.serve())
    except KeyboardInterrupt:
        pass
    finally:
        try:
            if cfg.pid_path.read_text(encoding="utf-8").strip() == str(os.getpid()):
                cfg.pid_path.unlink()
        except OSError:
            pass
    if not server.started and state.exit_code == 0:
        print(f"\nNão foi possível iniciar o servidor na porta {cfg.port}. Ela pode estar em uso por outro "
              f"programa (ou o LumiControl já está em execução).", file=sys.stderr)
        return 1
    return state.exit_code


def _local_request(cfg, method: str, path: str, body: dict | None = None, timeout: float = 5.0) -> dict:
    token = cfg.control_token_path.read_text(encoding="utf-8").strip() if cfg.control_token_path.exists() else ""
    scheme = cfg.scheme
    req = urllib.request.Request(
        f"{scheme}://127.0.0.1:{cfg.port}{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={CONTROL_HEADER: token, "Content-Type": "application/json"},
    )
    ctx = None
    if scheme == "https":
        import ssl

        ctx = ssl._create_unverified_context()  # noqa: S323 - apenas loopback, certificado autoassinado
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:  # noqa: S310
        return json.loads(resp.read().decode())


def cmd_stop(cfg) -> int:
    try:
        _local_request(cfg, "POST", "/api/system/shutdown", {})
        print("LumiControl: encerrando o servidor...")
        return 0
    except (urllib.error.URLError, OSError):
        pass
    if cfg.pid_path.exists():
        pid = cfg.pid_path.read_text(encoding="utf-8").strip()
        if pid.isdigit():
            if sys.platform.startswith("win"):
                os.system(f"taskkill /PID {pid} /T /F >nul 2>&1")  # noqa: S605
            else:
                try:
                    os.kill(int(pid), 15)
                except OSError:
                    pass
            cfg.pid_path.unlink(missing_ok=True)
            print("LumiControl: processo encerrado.")
            return 0
    print("LumiControl não está em execução.")
    return 0


def cmd_status(cfg) -> int:
    try:
        info = _local_request(cfg, "GET", "/api/system")
        summary = _local_request(cfg, "GET", "/api/summary")
    except (urllib.error.URLError, OSError):
        print("LumiControl não está em execução.")
        return 1
    print(f"LumiControl {info['version']} em execução há {info['uptime_s']} s")
    print(f"  Local: {info['urls']['local']}")
    for u in info["urls"]["lan"]:
        print(f"  Rede:  {u}")
    print(f"  Dispositivos: {summary['online']}/{summary['total']} online, {summary['on']} ligados")
    return 0


def main(argv: list[str] | None = None) -> int:
    frozen = getattr(sys, "frozen", False)
    _safe_streams()
    if argv is None:
        argv = sys.argv[1:]
        if frozen and not argv:
            argv = ["--tray"]  # duplo clique no executável abre o aplicativo de bandeja
    parser = argparse.ArgumentParser(prog="lumicontrol", description=f"{APP_NAME} {__version__}")
    parser.add_argument("command", nargs="?", default="run")
    parser.add_argument("value", nargs="?")
    parser.add_argument("--config", help="caminho do config.toml")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--simulate", action="store_true", help="inicia com dispositivos simulados")
    parser.add_argument("--tray", action="store_true", help="inicia o aplicativo de bandeja")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    if args.tray or args.command == "tray":
        from .tray import main as tray_main

        return tray_main(open_browser=not args.no_browser)
    cmd = args.command
    if cmd == "run":
        return run_server(args)
    cfg = load_config(args.config)
    if cmd == "stop":
        return cmd_stop(cfg)
    if cmd == "status":
        return cmd_status(cfg)
    if cmd == "open":
        webbrowser.open(f"{cfg.scheme}://localhost:{cfg.port}")
        return 0
    if cmd == "urls":
        from .netinfo import lan_ips

        print(f"{cfg.scheme}://localhost:{cfg.port}")
        if cfg.lan_enabled:
            for ip in lan_ips():
                print(f"{cfg.scheme}://{ip}:{cfg.port}")
        return 0
    if cmd == "set-password":
        from .config import Settings
        from .db import Database
        from .security import hash_password, validate_new_password

        pw = getpass.getpass("Nova senha de acesso pela rede: ")
        if pw != getpass.getpass("Confirme a senha: "):
            print("As senhas não conferem.")
            return 1
        if problem := validate_new_password(pw):
            print(problem)
            return 1
        cfg.data_dir.mkdir(parents=True, exist_ok=True)
        db = Database(cfg.db_path, cfg.backups_dir)
        Settings(db).set("remote_password_hash", hash_password(pw))
        db.delete_all_sessions()
        db.close()
        print("Senha definida. Sessões anteriores foram encerradas.")
        return 0
    if cmd == "lan":
        if args.value not in ("on", "off"):
            print("Uso: lumicontrol lan on|off")
            return 2
        write_server_options(cfg, host="0.0.0.0" if args.value == "on" else "127.0.0.1")
        print(f"Acesso pela rede local {'ATIVADO' if args.value == 'on' else 'DESATIVADO'}. Reinicie o servidor.")
        if args.value == "on":
            print("Lembre-se de definir uma senha: python -m lumicontrol set-password")
        return 0
    if cmd == "autostart":
        from .winutil import set_autostart

        res = set_autostart(args.value == "on")
        print("OK" if res.get("ok") else res.get("error"))
        return 0 if res.get("ok") else 1
    if cmd in ("check-update", "update", "rollback"):
        from . import updater

        if cmd == "check-update":
            info = updater.check(cfg.update_repo)
            if not info.get("ok"):
                print(info.get("error"))
                return 1
            print(f"Instalada: {info['current']}  Mais recente: {info['latest']}")
            print("Há uma nova versão disponível!" if info["newer"] else "Você está na versão mais recente.")
            return 0
        if cmd == "update":
            res = updater.apply(cfg.update_repo)
        else:
            res = updater.rollback(args.value)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if cmd == "backup":
        from .db import Database

        db = Database(cfg.db_path, cfg.backups_dir)
        print(db.backup("manual"))
        db.close()
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
