import asyncio
import os

import pytest

os.environ.setdefault("LUMICONTROL_NO_UPDATE_CHECK", "1")

from lumicontrol.adapters.yeelight.adapter import YeelightAdapter  # noqa: E402
from lumicontrol.config import Settings  # noqa: E402
from lumicontrol.core.hub import Hub  # noqa: E402
from lumicontrol.db import Database  # noqa: E402
from lumicontrol.simulator import bulb as simbulb  # noqa: E402
from lumicontrol.simulator.bulb import SimulatorHub  # noqa: E402


async def wait_for(cond, timeout=5.0, interval=0.02):
    """Aguarda até que ``cond()`` seja verdadeiro."""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        if cond():
            return True
        await asyncio.sleep(interval)
    raise AssertionError("condição não satisfeita a tempo")


@pytest.fixture
async def sim():
    simbulb.SIM_SPEED = 50.0  # acelera fluxos de cor nos testes
    hub = SimulatorHub(count=4, seed=1)
    await hub.start()
    yield hub
    await hub.stop()
    simbulb.SIM_SPEED = 1.0


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "test.db", tmp_path / "backups")
    yield database
    database.close()


@pytest.fixture
async def env(sim, db):
    settings = Settings(db)
    hub = Hub(db, settings)
    adapter = YeelightAdapter(hub, {
        "multicast": False, "listen_advertisements": False, "unicast_targets": [sim.discovery_target],
        "poll_interval": 30, "discovery_interval": 3600, "timeout": 2.0, "search_timeout": 0.4,
    })
    hub.register_adapter(adapter)
    await hub.start()
    await wait_for(lambda: len(hub.devices) == 4 and all(d.online for d in hub.devices.values()))
    yield hub, adapter, sim
    await hub.stop()


def device_for(hub, bulb):
    return hub.devices[f"yeelight:{bulb.id}"]
