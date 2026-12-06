"""Automações, banco de dados, segurança e atualização."""

import asyncio
import json
import zipfile
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from lumicontrol import updater
from lumicontrol.config import Config, Settings, load_config, write_server_options
from lumicontrol.core.automations import AutomationEngine, next_fire
from lumicontrol.db import SCHEMA_VERSION, Database
from lumicontrol.security import hash_password, host_allowed, validate_new_password, verify_password

from .conftest import device_for, wait_for

TZ = ZoneInfo("America/Sao_Paulo")


def test_next_fire_weekdays():
    sat = datetime(2026, 12, 5, 10, 0, tzinfo=TZ)  # sábado
    nxt = next_fire({"type": "time", "time": "07:00", "days": [0, 1, 2, 3, 4]}, sat)
    assert nxt == datetime(2026, 12, 7, 7, 0, tzinfo=TZ)  # segunda
    nxt = next_fire({"type": "time", "time": "11:00", "days": list(range(7))}, sat)
    assert nxt == datetime(2026, 12, 5, 11, 0, tzinfo=TZ)
    assert next_fire({"type": "once", "at": "2026-12-05T09:00:00"}, sat) is None
    assert next_fire({"type": "once", "at": "2026-12-05T12:00:00"}, sat) == datetime(2026, 12, 5, 12, tzinfo=TZ)
    assert next_fire({"type": "once", "at": "2026-12-05T15:00:00Z"}, sat).hour == 15


async def test_automation_engine_runs_timer_and_disables(env):
    hub, _, sim = env
    engine = AutomationEngine(hub)
    at = datetime.now(engine.tz).replace(microsecond=0)
    aid = hub.db.save_automation(None, {
        "name": "Teste", "enabled": True, "trigger": {"type": "once", "at": (at.isoformat())},
        "actions": [{"type": "power", "target": {"type": "all"}, "on": True, "transition_ms": 0},
                    {"type": "delay", "seconds": 1},
                    {"type": "state", "target": {"type": "devices", "ids": [device_for(hub, sim.bulbs[0]).id]},
                     "state": {"brightness": 12, "transition_ms": 0}}]})
    # dispara manualmente (equivalente ao horário chegar)
    task = engine.trigger(hub.db.get_automation(aid))
    summary = await asyncio.wait_for(task, 10)
    assert summary["ok"], summary
    assert all(b.state["power"] == "on" for b in sim.bulbs)
    assert sim.bulbs[0].state["bright"] == 12
    a = hub.db.get_automation(aid)
    assert a["enabled"] is False and a["last_result"]["ok"]


async def test_automation_engine_scheduling_loop(env):
    hub, _, sim = env
    engine = AutomationEngine(hub)
    soon = datetime.now(engine.tz).timestamp() + 1.2
    hub.db.save_automation(None, {
        "name": "Em breve", "enabled": True,
        "trigger": {"type": "once", "at": datetime.fromtimestamp(soon, engine.tz).isoformat()},
        "actions": [{"type": "power", "target": {"type": "all"}, "on": True}]})
    await engine.start()
    try:
        await wait_for(lambda: all(b.state["power"] == "on" for b in sim.bulbs), timeout=6)
    finally:
        await engine.stop()


def test_database_migration_and_backup(tmp_path):
    db = Database(tmp_path / "a.db")
    assert db.version == SCHEMA_VERSION
    Settings(db).set("theme", "dark")
    path = db.backup("teste")
    db.close()
    assert path.exists()
    db2 = Database(path)
    assert Settings(db2).get("theme") == "dark"
    db2.close()


def test_passwords_and_hosts():
    h = hash_password("uma senha boa")
    assert verify_password("uma senha boa", h) and not verify_password("outra", h)
    assert not verify_password("x", "lixo")
    assert validate_new_password("curta") and validate_new_password("12345678")
    assert validate_new_password("Lampada-da-sala-9") is None
    assert host_allowed("192.168.0.10:8765", []) and host_allowed("localhost:8765", [])
    assert host_allowed("[::1]:8765", [])
    assert not host_allowed("attacker.com", []) and host_allowed("casa.lan", ["casa.lan"])


def test_config_load_and_write(tmp_path):
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text('# comentário\n[server]\nport = 9000\n\n[simulation]\nenabled = true\n', encoding="utf-8")
    cfg = load_config(cfg_path)
    assert cfg.port == 9000 and cfg.simulation_enabled and not cfg.lan_enabled
    write_server_options(cfg, host="0.0.0.0")
    text = cfg_path.read_text(encoding="utf-8")
    assert "# comentário" in text and "[simulation]" in text
    cfg2 = load_config(cfg_path)
    assert cfg2.host == "0.0.0.0" and cfg2.port == 9000 and cfg2.lan_enabled


def test_version_compare():
    assert updater.parse_version("v1.2.10") > updater.parse_version("1.2.9")
    assert updater.parse_version("1.0") == (1, 0, 0)


def _fake_release(tmp_path, version):
    z = tmp_path / f"rel-{version}.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr(f"LumiControl-{version}/lumicontrol/__init__.py", f'__version__ = "{version}"\n')
        zf.writestr(f"LumiControl-{version}/README.md", f"versão {version}\n")
        zf.writestr(f"LumiControl-{version}/config.toml", "NAO DEVE SOBRESCREVER\n")
        zf.writestr(f"LumiControl-{version}/data/lumicontrol.db", "NAO DEVE SOBRESCREVER")
    return z


def test_update_install_preserves_data_and_rollback(tmp_path):
    base = tmp_path / "install"
    (base / "lumicontrol").mkdir(parents=True)
    (base / "lumicontrol" / "__init__.py").write_text('__version__ = "1.0.0"\n')
    (base / "README.md").write_text("antigo")
    (base / "config.toml").write_text("[server]\nport = 1234\n")
    (base / "data").mkdir()
    db = Database(base / "data" / "lumicontrol.db")
    Settings(db).set("theme", "light")
    db.close()
    backup = updater.create_backup(base)
    assert (backup / "app.zip").exists() and (backup / "lumicontrol.db").exists()
    updater.install_from_zip(_fake_release(tmp_path, "9.9.9"), base, pip=False)
    assert '9.9.9' in (base / "lumicontrol" / "__init__.py").read_text()
    assert (base / "config.toml").read_text() == "[server]\nport = 1234\n"
    db = Database(base / "data" / "lumicontrol.db")
    assert Settings(db).get("theme") == "light"
    db.close()
    res = updater.rollback(backup.name, base)
    assert res["ok"]
    assert '1.0.0' in (base / "lumicontrol" / "__init__.py").read_text()
    assert (base / "README.md").read_text() == "antigo"
    assert updater.list_backups(base)[0]["name"] == backup.name


def test_update_rejects_zip_slip(tmp_path):
    z = tmp_path / "evil.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("../../escape.txt", "x")
    with pytest.raises(ValueError):
        updater.install_from_zip(z, tmp_path / "base", pip=False)


def test_update_check_offline(monkeypatch):
    import urllib.error

    def boom(*a, **k):
        raise urllib.error.URLError("sem rede")

    monkeypatch.setattr(updater.urllib.request, "urlopen", boom)
    info = updater.check("dono/repo")
    assert info["ok"] is False and "GitHub" in info["error"]


def test_update_check_parses_release(monkeypatch):
    payload = {"tag_name": "v9.0.0", "html_url": "https://github.com/x/y/releases/v9.0.0", "body": "notas",
               "assets": [{"name": "LumiControl-9.0.0.zip", "browser_download_url": "https://example/zip"}],
               "zipball_url": "https://example/zipball"}
    monkeypatch.setattr(updater, "_get_json", lambda url, timeout=8.0: payload)
    info = updater.check("x/y")
    assert info["newer"] and info["latest"] == "9.0.0" and info["download_url"] == "https://example/zip"


def test_settings_public_hides_password(db):
    s = Settings(db)
    s.set("remote_password_hash", hash_password("abcdefgh1"))
    pub = s.public()
    assert "remote_password_hash" not in pub and pub["password_set"] is True
    assert json.dumps(pub)
    assert isinstance(Config().port, int)
