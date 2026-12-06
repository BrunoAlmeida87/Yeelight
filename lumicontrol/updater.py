"""Atualização a partir das releases do GitHub, com backup e recuperação.

Fluxo:
1. ``check()`` consulta a release mais recente (somente quando há internet).
2. ``apply()`` — mediante autorização do usuário — cria um backup completo
   (código, config.toml e banco de dados), baixa o pacote da release, substitui
   os arquivos do programa preservando ``data/``, ``config.toml`` e ``.venv`` e
   reinstala as dependências.
3. ``rollback()`` restaura o último backup caso a atualização apresente problemas.

A comunicação com as lâmpadas não depende do GitHub.
"""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from . import __version__
from .config import install_dir

log = logging.getLogger("lumicontrol.updater")

PRESERVE = {"data", "config.toml", ".venv", "venv", ".git"}
APP_ITEMS = ["lumicontrol", "scripts", "requirements.txt", "requirements-tray.txt", "requirements-dev.txt",
             "pyproject.toml", "README.md", "CHANGELOG.md", "config.example.toml", "instalar.bat", "iniciar.bat",
             "parar.bat", "atualizar.bat", "docs", "LICENSE"]
USER_AGENT = f"LumiControl-updater/{__version__}"


def parse_version(v: str) -> tuple[int, ...]:
    v = v.strip().lstrip("vV").split("-")[0].split("+")[0]
    parts = []
    for x in v.split("."):
        try:
            parts.append(int(x))
        except ValueError:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def _get_json(url: str, timeout: float = 8.0) -> Any:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URL fixa do GitHub
        return json.loads(resp.read().decode("utf-8"))


def check(repo: str, timeout: float = 8.0) -> dict[str, Any]:
    result: dict[str, Any] = {"current": __version__, "repository": repo, "checked_at": time.time()}
    try:
        data = _get_json(f"https://api.github.com/repos/{repo}/releases/latest", timeout)
    except urllib.error.HTTPError as exc:
        result.update(ok=False, error="Nenhuma release publicada." if exc.code == 404 else f"HTTP {exc.code}")
        return result
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        result.update(ok=False, error=f"Sem acesso ao GitHub ({getattr(exc, 'reason', exc)}).")
        return result
    latest = str(data.get("tag_name", "")).lstrip("vV")
    asset = next((a for a in data.get("assets", []) if a.get("name", "").startswith("LumiControl-")
                  and a.get("name", "").endswith(".zip") and "windows-exe" not in a.get("name", "")), None)
    result.update(
        ok=True,
        latest=latest,
        newer=parse_version(latest) > parse_version(__version__),
        name=data.get("name") or latest,
        notes=(data.get("body") or "")[:4000],
        published_at=data.get("published_at"),
        url=data.get("html_url"),
        download_url=asset.get("browser_download_url") if asset else data.get("zipball_url"),
    )
    return result


def _backup_root(base: Path) -> Path:
    return base / "data" / "backups"


def create_backup(base: Path | None = None, reason: str = "pre-update") -> Path:
    """Backup completo: código do programa + config.toml + cópia consistente do banco."""
    base = base or install_dir()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = _backup_root(base) / f"update-{stamp}-v{__version__}"
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest / "app.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        for item in APP_ITEMS:
            path = base / item
            if path.is_file():
                zf.write(path, item)
            elif path.is_dir():
                for f in path.rglob("*"):
                    if f.is_file() and "__pycache__" not in f.parts:
                        zf.write(f, f.relative_to(base).as_posix())
    cfg = base / "config.toml"
    if cfg.exists():
        shutil.copy2(cfg, dest / "config.toml")
    db = base / "data" / "lumicontrol.db"
    if db.exists():
        src = sqlite3.connect(db)
        dst = sqlite3.connect(dest / "lumicontrol.db")
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
    (dest / "info.json").write_text(json.dumps({"version": __version__, "created_at": time.time(),
                                                "reason": reason}), encoding="utf-8")
    log.info("Backup criado em %s", dest)
    return dest


def list_backups(base: Path | None = None) -> list[dict[str, Any]]:
    base = base or install_dir()
    out = []
    for d in sorted(_backup_root(base).glob("update-*"), reverse=True):
        info = {}
        if (d / "info.json").exists():
            info = json.loads((d / "info.json").read_text(encoding="utf-8"))
        out.append({"name": d.name, "version": info.get("version"), "created_at": info.get("created_at"),
                    "has_db": (d / "lumicontrol.db").exists()})
    return out


def _safe_extract(zf: zipfile.ZipFile, dest: Path) -> None:
    dest = dest.resolve()
    for member in zf.infolist():
        target = (dest / member.filename).resolve()
        if target != dest and not target.is_relative_to(dest):
            raise ValueError(f"caminho inválido no pacote: {member.filename}")
    zf.extractall(dest)


def _find_root(extracted: Path) -> Path:
    if (extracted / "lumicontrol").is_dir():
        return extracted
    for child in extracted.iterdir():
        if child.is_dir() and (child / "lumicontrol").is_dir():
            return child
    raise ValueError("pacote de atualização não contém a pasta 'lumicontrol'")


def install_from_zip(zip_path: Path, base: Path | None = None, pip: bool = True) -> None:
    base = base or install_dir()
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(zip_path) as zf:
            _safe_extract(zf, Path(tmp))
        root = _find_root(Path(tmp))
        old_pkg = base / "lumicontrol"
        if old_pkg.exists():
            shutil.rmtree(old_pkg)
        for item in root.iterdir():
            if item.name in PRESERVE:
                continue
            target = base / item.name
            if item.is_dir():
                shutil.copytree(item, target, dirs_exist_ok=True)
            else:
                shutil.copy2(item, target)
    if pip and (base / "requirements.txt").exists():
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(base / "requirements.txt")],
                       check=False)


def apply(repo: str, base: Path | None = None) -> dict[str, Any]:
    base = base or install_dir()
    if getattr(sys, "frozen", False):
        return {"ok": False, "error": "Versão executável: baixe o novo instalador na página de releases."}
    if (base / ".git").exists():
        return {"ok": False, "error": "Instalação via git: use 'atualizar.bat' (git pull)."}
    info = check(repo)
    if not info.get("ok"):
        return {"ok": False, "error": info.get("error")}
    if not info.get("newer"):
        return {"ok": False, "error": "Você já está na versão mais recente."}
    backup = create_backup(base)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = Path(tmp) / "update.zip"
            req = urllib.request.Request(info["download_url"], headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp, open(zip_path, "wb") as fh:  # noqa: S310
                shutil.copyfileobj(resp, fh)
            install_from_zip(zip_path, base)
    except Exception as exc:  # noqa: BLE001
        log.exception("Falha na atualização — restaurando backup")
        rollback(backup.name, base)
        return {"ok": False, "error": f"Falha na atualização (backup restaurado): {exc}"}
    log.info("Atualizado para a versão %s", info["latest"])
    return {"ok": True, "version": info["latest"], "backup": backup.name, "restart_required": True}


def rollback(name: str | None = None, base: Path | None = None, restore_db: bool = True) -> dict[str, Any]:
    base = base or install_dir()
    backups = sorted(_backup_root(base).glob("update-*"), reverse=True)
    if name:
        backups = [b for b in backups if b.name == name]
    if not backups:
        return {"ok": False, "error": "Nenhum backup encontrado."}
    backup = backups[0]
    install_from_zip(backup / "app.zip", base, pip=True)
    if (backup / "config.toml").exists():
        shutil.copy2(backup / "config.toml", base / "config.toml")
    if restore_db and (backup / "lumicontrol.db").exists():
        db = base / "data" / "lumicontrol.db"
        for suffix in ("-wal", "-shm"):
            Path(str(db) + suffix).unlink(missing_ok=True)
        shutil.copy2(backup / "lumicontrol.db", db)
    log.info("Backup %s restaurado", backup.name)
    return {"ok": True, "restored": backup.name, "restart_required": True}
