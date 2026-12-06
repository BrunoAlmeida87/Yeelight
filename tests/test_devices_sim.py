"""Comunicação real (TCP/UDP) com lâmpadas simuladas que implementam o protocolo Yeelight."""

import asyncio

from lumicontrol.adapters.yeelight.connection import RateLimiter, YeelightConnection
from lumicontrol.adapters.yeelight.discovery import search
from lumicontrol.core.models import EffectCommand, LightCommand, Target

from .conftest import device_for, wait_for


async def test_discovery_unicast(sim):
    report = await search(None, timeout=0.6, unicast_targets=[sim.discovery_target], multicast=False)
    assert len(report.devices) == 4
    info = report.devices[sim.bulbs[0].id]
    assert info.simulated and info.port == sim.bulbs[0].port and info.model == "color"


async def test_devices_registered_without_duplicates(env):
    hub, adapter, sim = env
    await adapter.discover(timeout=0.5)
    await adapter.discover(timeout=0.5)
    assert len(hub.devices) == 4
    assert all(d.simulated for d in hub.devices.values())
    mono = device_for(hub, sim.bulbs[3])
    assert "color_temp" not in mono.capabilities and "rgb" not in mono.capabilities


async def test_individual_commands_confirmed(env):
    hub, _, sim = env
    bulb = sim.bulbs[0]
    dev = device_for(hub, bulb)
    r = await hub.command(dev, LightCommand(power=True, brightness=42, color_temp=3100, transition_ms=0))
    assert r["ok"], r
    assert bulb.state["power"] == "on" and bulb.state["bright"] == 42 and bulb.state["ct"] == 3100
    assert dev.state["power"] is True and dev.state["brightness"] == 42 and dev.state["color_mode"] == "ct"
    r = await hub.command(dev, LightCommand(rgb="#00ff00", transition_ms=200))
    assert r["ok"] and bulb.state["rgb"] == 0x00FF00 and dev.state["rgb"] == "#00ff00"
    r = await hub.command(dev, LightCommand(hue=200, saturation=80))
    assert r["ok"] and bulb.state["hue"] == 200 and dev.state["color_mode"] == "hsv"
    r = await hub.command(dev, LightCommand(toggle=True))
    assert r["ok"] and bulb.state["power"] == "off"


async def test_unsupported_and_device_errors(env):
    hub, _, sim = env
    mono = device_for(hub, sim.bulbs[3])
    r = await hub.command(mono, LightCommand(rgb="#ff0000"))
    assert not r["ok"] and r["kind"] == "unsupported"
    color = device_for(hub, sim.bulbs[0])
    await hub.command(color, LightCommand(power=True))
    sim.bulbs[0].fail_next = "set_bright"
    r = await hub.command(color, LightCommand(brightness=10))
    assert not r["ok"] and "recusou" in r["error"]
    assert color.state["brightness"] != 10  # nunca apresentado como confirmado


async def test_collective_commands_with_partial_failure(env):
    hub, _, sim = env
    await sim.bulbs[1].stop()  # uma lâmpada fica offline
    await wait_for(lambda: not device_for(hub, sim.bulbs[1]).online)
    result = await hub.command_target(Target(type="all"), LightCommand(power=True, rgb="#0000ff", transition_ms=0))
    assert result["failed"] == 1 and result["succeeded"] == 3
    failed = [r for r in result["results"] if not r["ok"]][0]
    assert failed["id"] == device_for(hub, sim.bulbs[1]).id and failed["kind"] == "offline"
    # dispositivos sem RGB recebem um comando adaptado (liga em vez de falhar)
    assert sim.bulbs[3].state["power"] == "on"
    assert sim.bulbs[0].state["rgb"] == 0x0000FF


async def test_external_changes_are_synchronized(env):
    """Alteração feita por outro aplicativo (outra conexão TCP) chega via notificação 'props'."""
    hub, _, sim = env
    bulb = sim.bulbs[2]
    dev = device_for(hub, bulb)
    other = YeelightConnection(bulb.host, bulb.port, rate_limiter=RateLimiter(100))
    await other.connect()
    try:
        await other.send("set_power", ["on", "sudden", 30])
        await other.send("set_bright", [17, "sudden", 30])
        await wait_for(lambda: dev.state.get("power") is True and dev.state.get("brightness") == 17)
    finally:
        await other.close()


async def test_offline_detection_and_reconnection(env):
    hub, adapter, sim = env
    bulb = sim.bulbs[0]
    dev = device_for(hub, bulb)
    port = bulb.port
    await bulb.stop()
    await wait_for(lambda: dev.status == "offline")
    r = await hub.command(dev, LightCommand(power=True))
    assert not r["ok"] and r["kind"] == "offline"
    bulb.port = port
    await bulb.start()
    adapter.handlers[dev.id].poke()
    await wait_for(lambda: dev.online, timeout=8)
    assert (await hub.command(dev, LightCommand(power=True)))["ok"]


async def test_ip_or_port_change_is_followed(env):
    """Mudança de endereço (ex.: DHCP) é detectada pela descoberta e o id permanece o mesmo."""
    hub, adapter, sim = env
    bulb = sim.bulbs[2]
    dev = device_for(hub, bulb)
    await bulb.stop()
    bulb.port = 0  # novo endereço
    await bulb.start()
    await adapter.discover(timeout=0.5)
    assert dev.port == bulb.port
    await wait_for(lambda: dev.online, timeout=8)
    assert (await hub.command(dev, LightCommand(power=True)))["ok"]
    assert len(hub.devices) == 4


async def test_manual_add_by_ip(sim, db):
    from lumicontrol.adapters.yeelight.adapter import YeelightAdapter
    from lumicontrol.config import Settings
    from lumicontrol.core.hub import Hub

    hub = Hub(db, Settings(db))
    adapter = YeelightAdapter(hub, {"multicast": False, "listen_advertisements": False, "discovery_interval": 3600})
    hub.register_adapter(adapter)
    await hub.start()
    try:
        bulb = sim.bulbs[0]
        # sem resposta UDP na porta 1982 deste host: usa o fallback TCP + get_prop
        dev = await adapter.add_manual("127.0.0.1", bulb.port)
        assert dev.manual and dev.native_id.startswith("manual-")
        await wait_for(lambda: dev.online)
        assert (await hub.command(dev, LightCommand(power=True, brightness=30)))["ok"]
        assert bulb.state["bright"] == 30
        # quando a descoberta encontra o mesmo endereço, o cadastro é associado ao id oficial
        adapter.unicast_targets = [sim.discovery_target]
        await adapter.discover(timeout=0.5)
        ids = [d.id for d in hub.devices.values() if d.port == bulb.port]
        assert ids == [f"yeelight:{bulb.id}"]
    finally:
        await hub.stop()


async def test_slider_commands_are_coalesced(env):
    hub, _, sim = env
    bulb = sim.bulbs[0]
    bulb.latency = 0.05
    dev = device_for(hub, bulb)
    await hub.command(dev, LightCommand(power=True))
    bulb.commands.clear()
    results = await asyncio.gather(*(hub.command(dev, LightCommand(brightness=b, transition_ms=0))
                                     for b in range(10, 60, 2)))
    assert all(r["ok"] for r in results)
    sent = [c for c in bulb.commands if c[0] == "set_bright"]
    assert len(sent) < 25  # comandos intermediários foram substituídos
    assert bulb.state["bright"] == 58 and dev.state["brightness"] == 58


async def test_effects_and_scenes(env):
    hub, _, sim = env
    color = device_for(hub, sim.bulbs[0])
    r = await hub.effect(color, EffectCommand(effect="party"))
    assert r["ok"] and sim.bulbs[0].state["flowing"] == 1 and color.effect == "party"
    r = await hub.effect(color, EffectCommand(effect="stop"))
    assert r["ok"]
    await wait_for(lambda: color.state.get("flowing") is False)
    mono = device_for(hub, sim.bulbs[3])
    r = await hub.effect(mono, EffectCommand(effect="party"))
    assert not r["ok"] and r["kind"] == "unsupported"
    # cena padrão com efeito: o modelo sem fluxo recebe um estado estático aproximado
    scene = {"name": "Festa", "target": {"type": "all"}, "default_state": {"effect": "party", "brightness": 90},
             "device_states": {}, "transition_ms": 0}
    result = await hub.apply_scene(scene)
    assert result["ok"], result
    assert sim.bulbs[3].state["power"] == "on"


async def test_sunrise_flow_runs_on_device(env):
    hub, _, sim = env
    bulb = sim.bulbs[0]
    dev = device_for(hub, bulb)
    r = await hub.effect(dev, EffectCommand(effect="sunrise", duration_s=60, brightness=90))
    assert r["ok"]
    method, params = [c for c in bulb.commands if c[0] == "start_cf"][-1]
    assert params[1] == 1  # permanece no estado final
    await wait_for(lambda: bulb.state["flowing"] == 0, timeout=6)
    assert bulb.state["bright"] == 90 and bulb.state["power"] == "on"


async def test_snapshot_roundtrip(env):
    hub, _, sim = env
    a, b = device_for(hub, sim.bulbs[0]), device_for(hub, sim.bulbs[1])
    await hub.command(a, LightCommand(power=True, rgb="#ff00aa", brightness=33, transition_ms=0))
    await hub.command(b, LightCommand(power=False))
    snap = hub.snapshot([a, b])
    assert snap[a.id] == {"power": True, "brightness": 33, "rgb": "#ff00aa"}
    assert snap[b.id] == {"power": False}
    await hub.command(a, LightCommand(color_temp=5000, brightness=100, transition_ms=0))
    res = await hub.apply_scene({"name": "x", "target": {"type": "devices", "ids": [a.id, b.id]},
                                 "device_states": snap, "default_state": None, "transition_ms": 0})
    assert res["ok"]
    assert sim.bulbs[0].state["rgb"] == 0xFF00AA and sim.bulbs[0].state["bright"] == 33


async def test_ramp_changes_brightness_progressively(env):
    hub, _, sim = env
    dev = device_for(hub, sim.bulbs[3])  # lâmpada branca simples, sem fluxo
    await hub.command(dev, LightCommand(power=True, brightness=80))
    import lumicontrol.core.hub as hubmod
    orig = hubmod.asyncio.sleep

    async def fast_sleep(t):
        await orig(0)

    hubmod.asyncio.sleep = fast_sleep
    try:
        r = await hub.ramp(dev, 20, 120)
    finally:
        hubmod.asyncio.sleep = orig
    assert r["ok"]
    sent = [c[1][0] for c in sim.bulbs[3].commands if c[0] == "set_bright"]
    assert sent[-1] == 20 and len(sent) >= 3 and sent == sorted(sent, reverse=True)
