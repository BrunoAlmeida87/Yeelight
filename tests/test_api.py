"""API REST, WebSocket, segurança e persistência (aplicação completa em modo simulação)."""

import time

import pytest
from fastapi.testclient import TestClient

from lumicontrol.app import create_app
from lumicontrol.config import Config


def make_config(tmp_path, **kw):
    cfg = Config(data_dir=tmp_path / "data", config_path=tmp_path / "config.toml", check_updates=False)
    cfg.simulation = {"enabled": True, "devices": 3, "seed": 3}
    cfg.yeelight = {"search_timeout": 0.4}
    for k, v in kw.items():
        setattr(cfg, k, v)
    return cfg


def wait_devices(client, n=3, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        devs = client.get("/api/devices").json()
        if len(devs) >= n and all(d["status"] == "online" for d in devs):
            return devs
        time.sleep(0.1)
    raise AssertionError("dispositivos simulados não ficaram online")


@pytest.fixture
def client(tmp_path):
    app = create_app(make_config(tmp_path))
    with TestClient(app) as c:
        wait_devices(c)
        yield c


def test_bootstrap_and_builtin_scenes(client):
    b = client.get("/api/bootstrap").json()
    assert b["simulation"] is True
    assert {s["name"] for s in b["scenes"]} >= {"Cinema", "Relaxamento", "Leitura", "Trabalho", "Iluminação noturna",
                                                "Festa", "Boa noite", "Bom dia"}
    assert all(d["simulated"] for d in b["devices"])
    assert b["summary"]["online"] == 3
    assert "remote_password_hash" not in b["settings"]


def test_device_commands_and_validation(client):
    dev = client.get("/api/devices").json()[0]
    r = client.post(f"/api/devices/{dev['id']}/command", json={"power": True, "brightness": 64, "transition_ms": 0})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["state"]["brightness"] == 64
    assert client.post(f"/api/devices/{dev['id']}/command", json={"brightness": 0}).status_code == 422
    assert client.post(f"/api/devices/{dev['id']}/command", json={"rgb": "#zzzzzz"}).status_code == 422
    assert client.post(f"/api/devices/{dev['id']}/command", json={}).status_code == 400
    assert client.post("/api/devices/nao-existe/command", json={"power": True}).status_code == 404
    r = client.post("/api/command", json={"target": {"type": "all"}, "command": {"power": False}})
    assert r.json()["ok"] and r.json()["succeeded"] == 3


def test_rooms_groups_scenes_crud_and_persistence(tmp_path):
    cfg = make_config(tmp_path)
    with TestClient(create_app(cfg)) as c:
        devs = wait_devices(c)
        room = c.post("/api/rooms", json={"name": "Sala", "icon": "sofa"}).json()["id"]
        c.post("/api/rooms", json={"name": "Quarto", "icon": "bed"})
        assert c.patch(f"/api/devices/{devs[0]['id']}", json={"room_id": room, "favorite": True,
                                                              "name": "Luz da sala"}).status_code == 200
        gid = c.post("/api/groups", json={"name": "Térreo", "device_ids": [d["id"] for d in devs[:2]]}).json()["id"]
        r = c.post("/api/command", json={"target": {"type": "group", "id": gid}, "command": {"power": True}})
        assert r.json()["succeeded"] == 2
        r = c.post("/api/command", json={"target": {"type": "room", "id": room}, "command": {"power": False}})
        assert r.json()["succeeded"] == 1
        sid = c.post("/api/scenes", json={"name": "Jantar", "default_state": {"power": True, "brightness": 30,
                                                                              "color_temp": 2700},
                                          "target": {"type": "room", "id": room}}).json()["id"]
        assert c.post(f"/api/scenes/{sid}/apply").json()["ok"]
        dup = c.post(f"/api/scenes/{sid}/duplicate").json()["id"]
        assert c.delete(f"/api/scenes/{dup}").status_code == 200
        cap = c.post("/api/scenes/capture", json={"name": "Agora"}).json()
        assert cap["devices"] == 3
        aid = c.post("/api/automations", json={
            "name": "Despertar", "trigger": {"type": "time", "time": "06:30", "days": [0, 1, 2, 3, 4]},
            "actions": [{"type": "effect", "target": {"type": "all"}, "effect": "sunrise", "duration_s": 600}]}).json()["id"]
        autos = c.get("/api/automations").json()
        assert autos[0]["next_run"] is not None
        assert c.post(f"/api/automations/{aid}/pause", json={"hours": 2}).json()["paused_until"]
        c.patch("/api/settings", json={"timezone": "America/Manaus", "favorite_colors": ["#123456"]})
    # reinicia a aplicação com o mesmo banco: tudo deve continuar lá
    with TestClient(create_app(cfg)) as c:
        devs = wait_devices(c)
        assert len(devs) == 3  # sem duplicidade
        b = c.get("/api/bootstrap").json()
        assert [r["name"] for r in b["rooms"]] == ["Sala", "Quarto"]
        sala = next(d for d in b["devices"] if d["name"] == "Luz da sala")
        assert sala["favorite"] and sala["room_id"] == b["rooms"][0]["id"]
        assert b["groups"][0]["name"] == "Térreo" and len(b["groups"][0]["device_ids"]) == 2
        assert any(s["name"] == "Jantar" for s in b["scenes"]) and any(s["name"] == "Agora" for s in b["scenes"])
        assert b["automations"][0]["name"] == "Despertar" and b["automations"][0]["paused_until"]
        assert b["settings"]["timezone"] == "America/Manaus"
        assert b["settings"]["favorite_colors"] == ["#123456"]


def test_invalid_payloads(client):
    assert client.post("/api/automations", json={"name": "x", "trigger": {"type": "time", "time": "25:00"},
                                                  "actions": [{"type": "delay", "seconds": 5}]}).status_code == 422
    assert client.post("/api/automations", json={"name": "x", "trigger": {"type": "time", "time": "07:00"},
                                                  "actions": [{"type": "power"}]}).status_code == 422
    assert client.post("/api/scenes", json={"name": "x", "default_state": {"effect": "inexistente"}}).status_code == 422
    assert client.post("/api/devices/manual", json={"host": "8.8.8.8"}).status_code == 422
    assert client.patch("/api/settings", json={"timezone": "Marte/Base"}).status_code == 422


def test_host_and_origin_protection(client):
    assert client.get("/api/summary", headers={"Host": "evil.example.com"}).status_code == 400
    r = client.post("/api/discover", headers={"Origin": "http://evil.example.com"})
    assert r.status_code == 403
    r = client.post("/api/command", headers={"Origin": "http://testserver"},
                    json={"target": {"type": "all"}, "command": {"power": True}})
    assert r.status_code == 200
    h = client.get("/api/summary").headers
    assert h["x-frame-options"] == "DENY" and "default-src 'self'" in h["content-security-policy"]


def test_remote_clients_need_password(tmp_path):
    app = create_app(make_config(tmp_path, host="0.0.0.0"))
    with TestClient(app) as local:
        wait_devices(local)
        remote = TestClient(app, client=("192.168.0.77", 5555))
        assert remote.get("/api/devices").status_code == 401
        assert remote.get("/").status_code == 200  # página de login é pública
        st = remote.get("/api/auth/status").json()
        assert st["authenticated"] is False and st["password_set"] is False
        assert remote.post("/api/auth/login", json={"password": "qualquer"}).status_code == 403
        # somente o computador local pode definir a primeira senha / liberar a rede
        assert remote.post("/api/auth/password", json={"new": "senha-forte-123"}).status_code in (401, 403)
        assert local.post("/api/auth/password", json={"new": "123"}).status_code == 400
        assert local.post("/api/auth/password", json={"new": "senha-forte-123"}).status_code == 200
        assert remote.post("/api/system/lan", json={"enabled": True}).status_code == 401
        assert remote.post("/api/auth/login", json={"password": "errada"}).status_code == 401
        r = remote.post("/api/auth/login", json={"password": "senha-forte-123"})
        assert r.status_code == 200 and "lumi_session" in r.cookies
        assert remote.get("/api/devices").status_code == 200
        assert remote.post("/api/system/shutdown").status_code == 403  # ações de sistema só localmente
        with remote.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "hello"
        remote.post("/api/auth/logout")
        remote.cookies.clear()
        assert remote.get("/api/devices").status_code == 401
        # bloqueio após várias tentativas
        attacker = TestClient(app, client=("192.168.0.99", 5555))
        codes = [attacker.post("/api/auth/login", json={"password": f"x{i}"}).status_code for i in range(6)]
        assert codes[-1] == 429


def test_websocket_receives_state_events(client):
    dev = client.get("/api/devices").json()[0]
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "hello"
        client.post(f"/api/devices/{dev['id']}/command", json={"power": True, "brightness": 21})
        seen = []
        for _ in range(20):
            ev = ws.receive_json()
            seen.append(ev["type"])
            if ev["type"] == "device_state" and ev["data"]["state"].get("brightness") == 21:
                assert "summary" in ev
                break
        else:
            raise AssertionError(f"evento não recebido: {seen}")


def test_diagnostics_and_logs(client):
    r = client.get("/api/diagnostics").json()
    ids = {c["id"] for c in r["checks"]}
    assert {"interfaces", "udp", "tcp", "simulation"} <= ids
    assert all(d["tcp"]["ok"] for d in r["devices"])
    assert isinstance(client.get("/api/logs").json(), list)
    exp = client.get("/api/logs/export")
    assert exp.status_code == 200 and "attachment" in exp.headers["content-disposition"]


def test_static_ui_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "LumiControl" in r.text
    assert client.get("/manifest.webmanifest").status_code == 200
    assert client.get("/api/openapi.json").status_code == 200
