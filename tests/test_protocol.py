import json

import pytest

from lumicontrol.adapters.yeelight import protocol as p
from lumicontrol.adapters.yeelight.adapter import build_calls, flow_to_params
from lumicontrol.core.effects import EFFECTS, build_flow
from lumicontrol.core.models import CommandError, Device, LightCommand

RESPONSE = (
    "HTTP/1.1 200 OK\r\nCache-Control: max-age=3600\r\nDate: \r\nExt: \r\n"
    "Location: yeelight://192.168.1.239:55443\r\nServer: POSIX UPnP/1.0 YGLC/1\r\n"
    "id: 0x000000000015243f\r\nmodel: color\r\nfw_ver: 18\r\n"
    "support: get_prop set_default set_power toggle set_bright start_cf stop_cf set_scene cron_add cron_get "
    "cron_del set_ct_abx set_rgb\r\npower: on\r\nbright: 100\r\ncolor_mode: 2\r\nct: 4000\r\nrgb: 16711680\r\n"
    "hue: 100\r\nsat: 35\r\nname: my_bulb\r\n"
)


def test_parse_discovery_response():
    info = p.parse_discovery(RESPONSE.encode())
    assert info is not None
    assert info.id == "0x000000000015243f"
    assert (info.host, info.port) == ("192.168.1.239", 55443)
    assert info.model == "color" and info.fw_ver == "18" and info.name == "my_bulb"
    assert "set_rgb" in info.support
    assert {"power", "brightness", "color_temp", "rgb", "flow", "scene"} <= set(info.capabilities)
    assert "hsv" not in info.capabilities
    assert info.simulated is False
    assert info.props["bright"] == "100"


def test_parse_notify_and_reject_others():
    notify = RESPONSE.replace("HTTP/1.1 200 OK", "NOTIFY * HTTP/1.1")
    assert p.parse_discovery(notify) is not None
    assert p.parse_discovery("HTTP/1.1 200 OK\r\nLocation: http://x\r\nid: 1\r\n") is None
    assert p.parse_discovery("M-SEARCH * HTTP/1.1\r\n") is None
    assert p.parse_discovery(b"\xff\xfe garbage") is None


def test_search_message_format():
    msg = p.SEARCH_MESSAGE.decode()
    assert msg.startswith("M-SEARCH * HTTP/1.1\r\n")
    assert "HOST: 239.255.255.250:1982\r\n" in msg
    assert 'MAN: "ssdp:discover"' in msg
    assert "ST: wifi_bulb" in msg


def test_encode_decode():
    raw = p.encode_command(7, "set_power", ["on", "smooth", 500])
    assert raw.endswith(b"\r\n")
    assert json.loads(raw) == {"id": 7, "method": "set_power", "params": ["on", "smooth", 500]}
    assert p.decode_message(b'{"id":1,"result":["ok"]}\r\n')["result"] == ["ok"]
    with pytest.raises(p.ProtocolError):
        p.decode_message(b"not json")


def test_props_to_state():
    st = p.props_to_state({"power": "on", "bright": "55", "ct": "2700", "rgb": "16711680", "color_mode": "1",
                           "hue": "", "flowing": "0", "name": "x"})
    assert st == {"power": True, "brightness": 55, "color_temp": 2700, "rgb": "#ff0000", "color_mode": "rgb",
                  "flowing": False, "device_name": "x"}


def test_effect_params_and_colors():
    assert p.effect_params(0) == ("sudden", 30)
    assert p.effect_params(500) == ("smooth", 500)
    assert p.rgb_to_int(255, 0, 0) == 0xFF0000
    assert p.hex_to_rgb("#00ff80") == (0, 255, 128)
    assert p.ct_range_for_model("mono") == (2700, 2700)
    assert p.ct_range_for_model("ceiling22") == (2700, 6500)
    assert p.ct_range_for_model("desconhecido") == p.DEFAULT_CT_RANGE


def test_flow_encoding():
    steps = [p.FlowStep(1000, p.FLOW_MODE_CT, 2700, 100), p.FlowStep(10, p.FLOW_MODE_SLEEP, 0, -1)]
    assert p.encode_flow(steps) == "1000,2,2700,100,50,7,0,-1"


def _dev(support, power=False, **kw):
    caps = p.capabilities_from_support(support)
    return Device(id="yeelight:x", adapter="yeelight", native_id="x", name="x", support=support, capabilities=caps,
                  ct_min=1700, ct_max=6500, state={"power": power, "brightness": 50}, **kw)


FULL = ["get_prop", "set_power", "toggle", "set_bright", "set_ct_abx", "set_rgb", "set_hsv", "set_scene", "start_cf",
        "stop_cf", "set_default", "set_name"]


def test_build_calls_turn_on_with_color_uses_set_scene():
    calls = build_calls(_dev(FULL), LightCommand(power=True, color_temp=3000, brightness=40, transition_ms=300))
    assert calls == [("set_scene", ["ct", 3000, 40])]


def test_build_calls_smooth_turn_on_uses_set_power_mode():
    calls = build_calls(_dev(FULL), LightCommand(power=True, rgb="#ff0000", transition_ms=2000))
    assert calls[0] == ("set_power", ["on", "smooth", 2000, p.POWER_MODE_RGB])
    assert calls[1] == ("set_rgb", [0xFF0000, "smooth", 2000])


def test_build_calls_when_on():
    dev = _dev(FULL, power=True)
    assert build_calls(dev, LightCommand(brightness=10, transition_ms=0)) == [("set_bright", [10, "sudden", 30])]
    assert build_calls(dev, LightCommand(power=False, transition_ms=500)) == [("set_power", ["off", "smooth", 500])]
    assert build_calls(dev, LightCommand(toggle=True)) == [("toggle", [])]
    # temperatura limitada à faixa do modelo
    dev.ct_max = 5000
    assert build_calls(dev, LightCommand(color_temp=6500, transition_ms=0))[0][1][0] == 5000


def test_build_calls_unsupported():
    mono = _dev(["get_prop", "set_power", "toggle", "set_bright"], power=True)
    with pytest.raises(CommandError) as exc:
        build_calls(mono, LightCommand(rgb="#00ff00"))
    assert exc.value.kind == "unsupported"


def test_light_command_validation():
    with pytest.raises(ValueError):
        LightCommand(rgb="#ff0000", color_temp=3000)
    with pytest.raises(ValueError):
        LightCommand(hue=10)
    with pytest.raises(ValueError):
        LightCommand(brightness=0)
    with pytest.raises(ValueError):
        LightCommand(rgb="red")
    assert LightCommand(rgb="FF0000").rgb == "#ff0000"


@pytest.mark.parametrize("effect", list(EFFECTS))
def test_all_effects_build_valid_flows(effect):
    for support in (FULL, ["get_prop", "set_power", "set_bright", "set_ct_abx", "start_cf", "stop_cf"]):
        dev = _dev(support, power=True)
        flow = build_flow(dev, effect, duration_s=1200)
        params = flow_to_params(dev, flow)
        values = [int(x) for x in params[2].split(",")]
        assert len(values) % 4 == 0 and values
        for i in range(0, len(values), 4):
            duration, mode, _value, bright = values[i:i + 4]
            assert duration >= 50 and mode in (1, 2, 7) and (bright == -1 or 1 <= bright <= 100)


def test_parse_discovery_rejects_malformed_and_bounds_fields():
    from lumicontrol.adapters.yeelight import protocol as p

    bad = "HTTP/1.1 200 OK\r\nLocation: yeelight://192.0.2.5:55443\r\nid: <script>\r\n\r\n"
    assert p.parse_discovery(bad) is None
    long_name = "A" * 500
    ok = (f"HTTP/1.1 200 OK\r\nLocation: yeelight://192.0.2.5:55443\r\nid: 0x00000000abcdef12\r\n"
          f"model: {'m' * 100}\r\nname: {long_name}\r\nsupport: get_prop {'x' * 100} set_power\r\n\r\n")
    info = p.parse_discovery(ok)
    assert info is not None
    assert len(info.name) == 60 and len(info.model) == 40
    assert info.support == ["get_prop", "set_power"]
