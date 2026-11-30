"""Stepping through the saved scenes of a room (3.13, room_cycle.py, service step_room_scene)."""

import pytest
import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er

from custom_components.scene_studio import daytime as dm

from .test_custom_presets import setup, userdata, runtime  # noqa: F401  (fixture and helpers)
from .test_music_scenes import fake_lights

DAYTIME = "d4a1f7c0-6b3e-4e52-8c1d-2f9a7b5e0c63"
LIGHTS = ["light.a", "light.b"]
LEVEL = {}  # brightness of light.a per scene name, measured in room()


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def room(hass, monkeypatch):
    """Area "Living room" with light.a and light.b, scenes Bright, Dimmed, Night motion (skipped)."""
    await setup(hass, monkeypatch)
    area = ar.async_get(hass).async_create("Living room")
    registry = er.async_get(hass)
    for light in ("a", "b", "c"):
        entry = registry.async_get_or_create("light", "hue", light, suggested_object_id=light)
        if light != "c":
            registry.async_update_entity(entry.entity_id, area_id=area.id)
    fake_lights(hass, LIGHTS + ["light.c"])
    import custom_components.scene_studio.file_utils as fu

    preset = [p["id"] for p in fu.PRESET_DATA["presets"] if not p.get("music") and not p.get("daytime")][0]
    ids = {}
    for name, brightness, extra in (("Bright", 90, {}), ("Night motion", 5, {"skip_cycle": True}), ("Dimmed", 40, {})):
        r = await hass.services.async_call("scene_studio", "save_scene", {
            "name": name, "preset_id": preset, "targets": {"entity_id": LIGHTS}, "brightness": brightness, **extra,
        }, blocking=True, return_response=True)
        ids[name] = r["scene"]["id"]
    # order of the panel: Bright, Night motion, Dimmed
    await runtime(hass).saved_scenes.async_set_order([ids["Bright"], ids["Night motion"], ids["Dimmed"]])
    await hass.async_block_till_done()
    # brightness of light.a in each scene (the preset scales it), then all off again
    for name, scene_id in ids.items():
        # lamp mode (targets): does not mark the scene as activated
        await hass.services.async_call("scene_studio", "activate_saved_scene",
                                       {"id": scene_id, "targets": {"entity_id": ["light.a"]}}, blocking=True)
        await hass.async_block_till_done()
        LEVEL[name] = level(hass)
    await hass.services.async_call("light", "turn_off", {"entity_id": LIGHTS}, blocking=True)
    await hass.async_block_till_done()
    runtime(hass).lamp_modes._last.clear()
    runtime(hass).lamp_modes._rooms.clear()
    assert len(set(LEVEL.values())) == 3
    return area.id, ids


def level(hass, light="light.a"):
    brightness = hass.states.get(light).attributes.get("brightness")
    return None if brightness is None else round(brightness / 2.55)


async def step(hass, area_id, direction="next", **extra):
    await hass.services.async_call("scene_studio", "step_room_scene",
                                   {"area_id": area_id, "direction": direction, **extra}, blocking=True)
    await hass.async_block_till_done()


async def test_steps_in_the_order_of_the_panel_and_skips(hass: HomeAssistant, monkeypatch, userdata):
    area_id, _ = await room(hass, monkeypatch)
    await step(hass, area_id)  # room off: the first scene
    assert level(hass) == LEVEL["Bright"]
    await step(hass, area_id)  # Night motion is skipped
    assert level(hass) == LEVEL["Dimmed"]
    await step(hass, area_id)  # wraps around
    assert level(hass) == LEVEL["Bright"]
    await step(hass, area_id, "previous")
    assert level(hass) == LEVEL["Dimmed"]


async def test_starts_after_the_scene_that_is_on(hass: HomeAssistant, monkeypatch, userdata):
    area_id, ids = await room(hass, monkeypatch)
    await hass.services.async_call("scene_studio", "activate_saved_scene", {"id": ids["Night motion"]}, blocking=True)
    await hass.async_block_till_done()
    await step(hass, area_id)  # a skipped scene keeps its place: next after it is Dimmed
    assert level(hass) == LEVEL["Dimmed"]


async def test_one_lamp_only(hass: HomeAssistant, monkeypatch, userdata):
    area_id, ids = await room(hass, monkeypatch)
    await hass.services.async_call("scene_studio", "activate_saved_scene", {"id": ids["Bright"]}, blocking=True)
    await hass.async_block_till_done()
    target = {"entity_id": ["light.b"]}
    await step(hass, area_id, targets=target)  # no scene of its own yet: after the scene of the room
    assert level(hass, "light.b") == LEVEL["Dimmed"]
    await step(hass, area_id, targets=target)  # then from its own scene
    assert level(hass, "light.b") == LEVEL["Bright"]
    await step(hass, area_id, targets=target)
    assert level(hass, "light.b") == LEVEL["Dimmed"]
    assert level(hass, "light.a") == LEVEL["Bright"]  # the rest of the room stays


async def test_a_time_of_day_scene_counts_as_the_scene_it_started(hass: HomeAssistant, monkeypatch, userdata):
    area_id, ids = await room(hass, monkeypatch)
    r = await hass.services.async_call("scene_studio", "save_scene", {
        "name": "Auto", "preset_id": DAYTIME, "targets": {"entity_id": LIGHTS}, "daytime": {"day": ids["Dimmed"]},
    }, blocking=True, return_response=True)
    monkeypatch.setattr(dm, "phase_at", lambda *a, **k: "day")
    runtime(hass).daytime._update()
    await hass.services.async_call("scene_studio", "activate_saved_scene", {"id": r["scene"]["id"]}, blocking=True)
    await hass.async_block_till_done()
    assert level(hass) == LEVEL["Dimmed"]
    await step(hass, area_id)  # after Dimmed comes Bright (wraps around)
    assert level(hass) == LEVEL["Bright"]


async def test_unknown_area(hass: HomeAssistant, monkeypatch, userdata):
    await room(hass, monkeypatch)
    with pytest.raises(vol.Invalid):
        await step(hass, "nowhere")


async def test_after_a_restart_the_last_activation_counts(hass: HomeAssistant, monkeypatch, userdata):
    area_id, ids = await room(hass, monkeypatch)
    await hass.services.async_call("scene_studio", "activate_saved_scene", {"id": ids["Dimmed"]}, blocking=True)
    await hass.async_block_till_done()
    runtime(hass).lamp_modes._rooms.clear()  # memory is gone after a restart, the scene entity keeps the time
    await step(hass, area_id)
    assert level(hass) == LEVEL["Bright"]


async def test_from_scene_and_response(hass: HomeAssistant, monkeypatch, userdata):
    area_id, ids = await room(hass, monkeypatch)
    r = await hass.services.async_call("scene_studio", "step_room_scene",
                                       {"area_id": area_id, "from_scene": ids["Dimmed"], "targets": {"entity_id": ["light.b"]}},
                                       blocking=True, return_response=True)
    assert r == {"scene_id": ids["Bright"], "name": "Bright"}  # after Dimmed comes Bright
    assert level(hass, "light.b") == LEVEL["Bright"]
