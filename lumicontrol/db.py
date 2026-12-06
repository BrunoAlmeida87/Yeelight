"""Banco de dados local (SQLite) com migrações versionadas e backup automático."""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

log = logging.getLogger("lumicontrol.db")

MIGRATIONS: list[str] = [
    # v1 — esquema inicial
    """
    CREATE TABLE settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    CREATE TABLE rooms (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        icon TEXT NOT NULL DEFAULT 'room',
        position INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE devices (
        id TEXT PRIMARY KEY,
        adapter TEXT NOT NULL,
        native_id TEXT NOT NULL,
        name TEXT NOT NULL,
        model TEXT NOT NULL DEFAULT 'unknown',
        firmware TEXT NOT NULL DEFAULT '',
        host TEXT NOT NULL DEFAULT '',
        port INTEGER NOT NULL DEFAULT 0,
        support TEXT NOT NULL DEFAULT '[]',
        capabilities TEXT NOT NULL DEFAULT '[]',
        ct_min INTEGER NOT NULL DEFAULT 1700,
        ct_max INTEGER NOT NULL DEFAULT 6500,
        device_name TEXT NOT NULL DEFAULT '',
        simulated INTEGER NOT NULL DEFAULT 0,
        manual INTEGER NOT NULL DEFAULT 0,
        room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
        favorite INTEGER NOT NULL DEFAULT 0,
        position INTEGER NOT NULL DEFAULT 0,
        last_state TEXT NOT NULL DEFAULT '{}',
        last_seen REAL,
        created_at REAL NOT NULL
    );
    CREATE TABLE groups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        icon TEXT NOT NULL DEFAULT 'group',
        position INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE group_members (
        group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
        device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE ON UPDATE CASCADE,
        PRIMARY KEY (group_id, device_id)
    );
    CREATE TABLE scenes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        icon TEXT NOT NULL DEFAULT 'scene',
        color TEXT NOT NULL DEFAULT '#ffb547',
        builtin INTEGER NOT NULL DEFAULT 0,
        position INTEGER NOT NULL DEFAULT 0,
        target TEXT NOT NULL DEFAULT '{"type": "all"}',
        default_state TEXT,
        device_states TEXT NOT NULL DEFAULT '{}',
        transition_ms INTEGER NOT NULL DEFAULT 800,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE TABLE automations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        trigger TEXT NOT NULL,
        actions TEXT NOT NULL,
        paused_until REAL,
        last_run REAL,
        last_result TEXT,
        created_at REAL NOT NULL
    );
    CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY,
        created_at REAL NOT NULL,
        expires_at REAL NOT NULL,
        last_used REAL NOT NULL,
        client TEXT NOT NULL DEFAULT ''
    );
    """,
]

SCHEMA_VERSION = len(MIGRATIONS)


def _j(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _l(value: str | None, default: Any = None) -> Any:
    if value is None:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


class Database:
    """Acesso sincronizado ao SQLite (operações curtas; seguro entre threads)."""

    def __init__(self, path: Path | str, backup_dir: Path | str | None = None):
        self.path = Path(path)
        self.backup_dir = Path(backup_dir) if backup_dir else self.path.parent / "backups"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA synchronous = NORMAL")
        self.migrate()

    # ------------------------------------------------------------------ infra
    def close(self) -> None:
        with self._lock:
            self.conn.close()

    @property
    def version(self) -> int:
        return int(self.conn.execute("PRAGMA user_version").fetchone()[0])

    def backup(self, reason: str = "manual") -> Path:
        """Cria uma cópia consistente do banco (API de backup do SQLite)."""
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = self.backup_dir / f"lumicontrol-{stamp}-{reason}.db"
        with self._lock:
            target = sqlite3.connect(dest)
            try:
                self.conn.backup(target)
            finally:
                target.close()
        log.info("Backup do banco criado: %s", dest.name)
        self._prune_backups()
        return dest

    def _prune_backups(self, keep: int = 15) -> None:
        files = sorted(self.backup_dir.glob("lumicontrol-*.db"))
        for old in files[:-keep]:
            old.unlink(missing_ok=True)

    def migrate(self) -> None:
        current = self.version
        if current > SCHEMA_VERSION:
            raise RuntimeError(
                f"O banco de dados (v{current}) é de uma versão mais nova do LumiControl (suporta v{SCHEMA_VERSION})."
            )
        if current == SCHEMA_VERSION:
            return
        if current > 0:
            self.backup(f"pre-migracao-v{current}")
        with self._lock:
            for version in range(current, SCHEMA_VERSION):
                log.info("Aplicando migração do banco v%d -> v%d", version, version + 1)
                self.conn.executescript("BEGIN;" + MIGRATIONS[version] + f"; PRAGMA user_version = {version + 1}; COMMIT;")

    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self._lock:
            return self.conn.execute(sql, params)

    def query(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, params).fetchall()

    # ------------------------------------------------------------------ settings
    def get_settings(self) -> dict[str, Any]:
        return {r["key"]: _l(r["value"]) for r in self.query("SELECT key, value FROM settings")}

    def set_setting(self, key: str, value: Any) -> None:
        self.execute("INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, _j(value)))

    # ------------------------------------------------------------------ devices
    def load_devices(self) -> list[dict[str, Any]]:
        rows = self.query("SELECT * FROM devices ORDER BY position, name")
        out = []
        for r in rows:
            d = dict(r)
            d["support"] = _l(d["support"], [])
            d["capabilities"] = _l(d["capabilities"], [])
            d["last_state"] = _l(d["last_state"], {})
            d["simulated"] = bool(d["simulated"])
            d["manual"] = bool(d["manual"])
            d["favorite"] = bool(d["favorite"])
            out.append(d)
        return out

    def save_device(self, dev: Any) -> None:
        self.execute(
            """INSERT INTO devices(id, adapter, native_id, name, model, firmware, host, port, support, capabilities,
                   ct_min, ct_max, device_name, simulated, manual, room_id, favorite, position, last_state,
                   last_seen, created_at)
               VALUES(:id, :adapter, :native_id, :name, :model, :firmware, :host, :port, :support, :capabilities,
                   :ct_min, :ct_max, :device_name, :simulated, :manual, :room_id, :favorite, :position, :last_state,
                   :last_seen, :created_at)
               ON CONFLICT(id) DO UPDATE SET adapter=excluded.adapter, native_id=excluded.native_id,
                   name=excluded.name, model=excluded.model, firmware=excluded.firmware, host=excluded.host,
                   port=excluded.port, support=excluded.support, capabilities=excluded.capabilities,
                   ct_min=excluded.ct_min, ct_max=excluded.ct_max, device_name=excluded.device_name,
                   simulated=excluded.simulated, manual=excluded.manual, room_id=excluded.room_id,
                   favorite=excluded.favorite, position=excluded.position, last_state=excluded.last_state,
                   last_seen=excluded.last_seen""",
            {
                "id": dev.id, "adapter": dev.adapter, "native_id": dev.native_id, "name": dev.name,
                "model": dev.model, "firmware": dev.firmware, "host": dev.host, "port": dev.port,
                "support": _j(dev.support), "capabilities": _j(dev.capabilities), "ct_min": dev.ct_min,
                "ct_max": dev.ct_max, "device_name": dev.device_name, "simulated": int(dev.simulated),
                "manual": int(dev.manual), "room_id": dev.room_id, "favorite": int(dev.favorite),
                "position": dev.position, "last_state": _j(dev.state), "last_seen": dev.last_seen,
                "created_at": dev.created_at,
            },
        )

    def save_device_state(self, device_id: str, state: dict, last_seen: float | None) -> None:
        self.execute("UPDATE devices SET last_state=?, last_seen=? WHERE id=?", (_j(state), last_seen, device_id))

    def delete_device(self, device_id: str) -> None:
        self.execute("DELETE FROM devices WHERE id=?", (device_id,))

    def rename_device_id(self, old_id: str, new_id: str) -> None:
        with self._lock:
            self.conn.execute("UPDATE devices SET id=? WHERE id=?", (new_id, old_id))
            for row in self.conn.execute("SELECT id, device_states, target FROM scenes").fetchall():
                states = _l(row["device_states"], {})
                target = _l(row["target"], {})
                changed = False
                if old_id in states:
                    states[new_id] = states.pop(old_id)
                    changed = True
                if old_id in target.get("ids", []):
                    target["ids"] = [new_id if i == old_id else i for i in target["ids"]]
                    changed = True
                if changed:
                    self.conn.execute("UPDATE scenes SET device_states=?, target=? WHERE id=?",
                                      (_j(states), _j(target), row["id"]))

    # ------------------------------------------------------------------ rooms
    def list_rooms(self) -> list[dict]:
        return [dict(r) for r in self.query("SELECT * FROM rooms ORDER BY position, id")]

    def create_room(self, name: str, icon: str) -> int:
        pos = self.query("SELECT COALESCE(MAX(position), -1) + 1 AS p FROM rooms")[0]["p"]
        return int(self.execute("INSERT INTO rooms(name, icon, position) VALUES(?, ?, ?)", (name, icon, pos)).lastrowid)

    def update_room(self, room_id: int, name: str | None, icon: str | None) -> bool:
        cur = self.execute("UPDATE rooms SET name=COALESCE(?, name), icon=COALESCE(?, icon) WHERE id=?",
                           (name, icon, room_id))
        return cur.rowcount > 0

    def delete_room(self, room_id: int) -> bool:
        return self.execute("DELETE FROM rooms WHERE id=?", (room_id,)).rowcount > 0

    def reorder(self, table: str, ids: list[int]) -> None:
        assert table in ("rooms", "groups", "scenes")
        with self._lock:
            for pos, item_id in enumerate(ids):
                self.conn.execute(f"UPDATE {table} SET position=? WHERE id=?", (pos, item_id))

    # ------------------------------------------------------------------ groups
    def list_groups(self) -> list[dict]:
        groups = [dict(r) for r in self.query("SELECT * FROM groups ORDER BY position, id")]
        members = self.query("SELECT group_id, device_id FROM group_members")
        for g in groups:
            g["device_ids"] = [m["device_id"] for m in members if m["group_id"] == g["id"]]
        return groups

    def save_group(self, group_id: int | None, name: str, icon: str, device_ids: list[str]) -> int:
        with self._lock:
            if group_id is None:
                pos = self.conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM groups").fetchone()[0]
                group_id = int(self.conn.execute("INSERT INTO groups(name, icon, position) VALUES(?, ?, ?)",
                                                 (name, icon, pos)).lastrowid)
            else:
                if self.conn.execute("UPDATE groups SET name=?, icon=? WHERE id=?",
                                     (name, icon, group_id)).rowcount == 0:
                    raise KeyError(group_id)
            self.conn.execute("DELETE FROM group_members WHERE group_id=?", (group_id,))
            existing = {r[0] for r in self.conn.execute("SELECT id FROM devices").fetchall()}
            for did in dict.fromkeys(device_ids):
                if did in existing:
                    self.conn.execute("INSERT INTO group_members(group_id, device_id) VALUES(?, ?)", (group_id, did))
        return group_id

    def delete_group(self, group_id: int) -> bool:
        return self.execute("DELETE FROM groups WHERE id=?", (group_id,)).rowcount > 0

    # ------------------------------------------------------------------ scenes
    def _scene(self, r: sqlite3.Row) -> dict:
        d = dict(r)
        d["builtin"] = bool(d["builtin"])
        d["target"] = _l(d["target"], {"type": "all"})
        d["default_state"] = _l(d["default_state"])
        d["device_states"] = _l(d["device_states"], {})
        return d

    def list_scenes(self) -> list[dict]:
        return [self._scene(r) for r in self.query("SELECT * FROM scenes ORDER BY position, id")]

    def get_scene(self, scene_id: int) -> dict | None:
        rows = self.query("SELECT * FROM scenes WHERE id=?", (scene_id,))
        return self._scene(rows[0]) if rows else None

    def save_scene(self, scene_id: int | None, data: dict) -> int:
        now = time.time()
        params = {
            "name": data["name"], "icon": data.get("icon", "scene"), "color": data.get("color", "#ffb547"),
            "target": _j(data.get("target") or {"type": "all"}),
            "default_state": _j(data["default_state"]) if data.get("default_state") else None,
            "device_states": _j(data.get("device_states") or {}),
            "transition_ms": int(data.get("transition_ms", 800)), "now": now,
            "builtin": int(bool(data.get("builtin", False))),
        }
        with self._lock:
            if scene_id is None:
                params["pos"] = self.conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM scenes").fetchone()[0]
                cur = self.conn.execute(
                    """INSERT INTO scenes(name, icon, color, builtin, position, target, default_state, device_states,
                           transition_ms, created_at, updated_at)
                       VALUES(:name, :icon, :color, :builtin, :pos, :target, :default_state, :device_states,
                           :transition_ms, :now, :now)""", params)
                return int(cur.lastrowid)
            params["id"] = scene_id
            cur = self.conn.execute(
                """UPDATE scenes SET name=:name, icon=:icon, color=:color, target=:target,
                       default_state=:default_state, device_states=:device_states, transition_ms=:transition_ms,
                       updated_at=:now WHERE id=:id""", params)
            if cur.rowcount == 0:
                raise KeyError(scene_id)
            return scene_id

    def delete_scene(self, scene_id: int) -> bool:
        return self.execute("DELETE FROM scenes WHERE id=?", (scene_id,)).rowcount > 0

    # ------------------------------------------------------------------ automations
    def _automation(self, r: sqlite3.Row) -> dict:
        d = dict(r)
        d["enabled"] = bool(d["enabled"])
        d["trigger"] = _l(d["trigger"], {})
        d["actions"] = _l(d["actions"], [])
        d["last_result"] = _l(d["last_result"])
        return d

    def list_automations(self) -> list[dict]:
        return [self._automation(r) for r in self.query("SELECT * FROM automations ORDER BY id")]

    def get_automation(self, automation_id: int) -> dict | None:
        rows = self.query("SELECT * FROM automations WHERE id=?", (automation_id,))
        return self._automation(rows[0]) if rows else None

    def save_automation(self, automation_id: int | None, data: dict) -> int:
        params = {"name": data["name"], "enabled": int(bool(data.get("enabled", True))),
                  "trigger": _j(data["trigger"]), "actions": _j(data["actions"]),
                  "paused_until": data.get("paused_until"), "now": time.time()}
        if automation_id is None:
            return int(self.execute(
                """INSERT INTO automations(name, enabled, trigger, actions, paused_until, created_at)
                   VALUES(:name, :enabled, :trigger, :actions, :paused_until, :now)""", params).lastrowid)
        params["id"] = automation_id
        cur = self.execute("""UPDATE automations SET name=:name, enabled=:enabled, trigger=:trigger,
                              actions=:actions, paused_until=:paused_until WHERE id=:id""", params)
        if cur.rowcount == 0:
            raise KeyError(automation_id)
        return automation_id

    def set_automation_fields(self, automation_id: int, **fields: Any) -> None:
        allowed = {"enabled", "paused_until", "last_run", "last_result"}
        sets, values = [], []
        for key, value in fields.items():
            assert key in allowed
            sets.append(f"{key}=?")
            values.append(_j(value) if key == "last_result" else (int(value) if key == "enabled" else value))
        values.append(automation_id)
        self.execute(f"UPDATE automations SET {', '.join(sets)} WHERE id=?", tuple(values))

    def delete_automation(self, automation_id: int) -> bool:
        return self.execute("DELETE FROM automations WHERE id=?", (automation_id,)).rowcount > 0

    # ------------------------------------------------------------------ sessions
    def add_session(self, token_hash: str, expires_at: float, client: str) -> None:
        now = time.time()
        self.execute("INSERT INTO sessions(token_hash, created_at, expires_at, last_used, client) VALUES(?,?,?,?,?)",
                     (token_hash, now, expires_at, now, client[:200]))

    def get_session(self, token_hash: str) -> dict | None:
        rows = self.query("SELECT * FROM sessions WHERE token_hash=?", (token_hash,))
        return dict(rows[0]) if rows else None

    def touch_session(self, token_hash: str) -> None:
        self.execute("UPDATE sessions SET last_used=? WHERE token_hash=?", (time.time(), token_hash))

    def delete_session(self, token_hash: str) -> None:
        self.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

    def delete_all_sessions(self) -> None:
        self.execute("DELETE FROM sessions")

    def purge_sessions(self) -> None:
        self.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))

    def count_sessions(self) -> int:
        return int(self.query("SELECT COUNT(*) AS n FROM sessions WHERE expires_at >= ?", (time.time(),))[0]["n"])


def copy_file(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
