"""Power actions for lights that only support on and off."""

import pytest

from custom_components.scene_studio.dynamic_scenes import DynamicScene

from .test_custom_presets import setup, userdata  # noqa: F401 (fixture and helper)
from .test_target_exclude import PRESET, auto_enable_custom_integrations  # noqa: F401 (fixture and constant)

PLUG_ON = "light.plug_on"
PLUG_OFF = "light.plug_off"
UNCHANGED = "light.unchanged"
EXCLUDED = "light.excluded"
OUTSIDE = "light.outside"
LAMP = "light.lamp"
TARGETS = {"entity_id": [PLUG_ON, PLUG_OFF, UNCHANGED, EXCLUDED, LAMP]}
POWER = {PLUG_ON: "on", PLUG_OFF: "off", EXCLUDED: "on", OUTSIDE: "off", LAMP: "off"}


@pytest.fixture
async def calls(hass, monkeypatch, userdata):
    seen = []

    async def turn_on(call):
        seen.append((call.service, dict(call.data)))

    hass.services.async_register("light", "turn_on", turn_on)
    hass.services.async_register("light", "turn_off", turn_on)
    for entity_id in (PLUG_ON, UNCHANGED, EXCLUDED):
        hass.states.async_set(entity_id, "off", {"supported_color_modes": ["onoff"]})
    for entity_id in (PLUG_OFF, OUTSIDE):
        hass.states.async_set(entity_id, "on", {"supported_color_modes": ["onoff"], "color_mode": "onoff"})
    # A color lamp may report its current color mode as onoff while running an effect.
    hass.states.async_set(LAMP, "on", {"supported_color_modes": ["xy"], "color_mode": "onoff"})
    await setup(hass, monkeypatch)
    return seen


async def test_resolve_targets_identifies_power_only_lights(hass, calls, hass_ws_client):
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "scene_studio/resolve_targets", "targets": TARGETS})
    lights = (await client.receive_json())["result"]["lights"]
    assert {light["entity_id"] for light in lights if light["power_only"]} == {PLUG_ON, PLUG_OFF, UNCHANGED, EXCLUDED}


async def test_saved_scene_power_actions_and_legacy_default(hass, calls):
    # Previously saved zero brightness still switches a plug off.
    await hass.services.async_call("scene_studio", "apply_preset", {
        "preset_id": PRESET, "targets": TARGETS, "light_brightness": {PLUG_OFF: 0},
    }, blocking=True)
    await hass.async_block_till_done()
    assert [(service, data["entity_id"]) for service, data in calls] == [
        ("turn_off", [PLUG_OFF]), ("turn_on", LAMP),
    ]
    calls.clear()

    result = await hass.services.async_call("scene_studio", "save_scene", {
        "name": "Evening", "preset_id": PRESET, "targets": TARGETS, "exclude": [EXCLUDED],
        "light_power": POWER,
    }, blocking=True, return_response=True)
    assert result["scene"]["light_power"] == POWER
    await hass.services.async_call("scene", "turn_on", {"entity_id": "scene.evening"}, blocking=True)
    await hass.async_block_till_done()

    assert calls[:2] == [("turn_on", {"entity_id": [PLUG_ON]}), ("turn_off", {"entity_id": [PLUG_OFF]})]
    assert len(calls) == 3 and calls[2][1]["entity_id"] == LAMP and "xy_color" in calls[2][1]


async def test_dynamic_scene_switches_plugs_at_start(hass, calls, monkeypatch):
    # Inspect the lights passed to the color loop without starting its timer.
    monkeypatch.setattr(DynamicScene, "start_loop", lambda self: None)
    result = await hass.services.async_call("scene_studio", "start_dynamic_scene", {
        "preset_id": PRESET, "targets": {**TARGETS, "exclude": {"entity_id": [EXCLUDED]}},
        "light_power": POWER,
    }, blocking=True, return_response=True)
    await hass.async_block_till_done()

    assert calls == [("turn_on", {"entity_id": [PLUG_ON]}), ("turn_off", {"entity_id": [PLUG_OFF]})]
    assert PLUG_ON not in result["parameters"]["light_entity_ids"]
    assert PLUG_OFF not in result["parameters"]["light_entity_ids"]
