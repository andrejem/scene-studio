"""A running dynamic scene knows the saved scene it was started from (4.2, GitHub #35)."""

import pytest

from homeassistant.core import HomeAssistant

from custom_components.scene_studio.dynamic_scenes import DynamicScene

from .test_custom_presets import setup, userdata, runtime  # noqa: F401  (fixture and helpers)
from .test_music_scenes import fake_lights

PRESET = "940fd864-51e1-4761-95d3-75d4d68835ea"  # Arctic aurora
LIGHTS = ["light.a", "light.b"]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def _save(hass, name, **extra):
    r = await hass.services.async_call("scene_studio", "save_scene", {
        "name": name, "preset_id": PRESET, "targets": {"entity_id": LIGHTS}, "dynamic": True, "interval": 60, **extra,
    }, blocking=True, return_response=True)
    return r["scene"]["id"]


def _running(hass):
    return [scene.parameters for scene in runtime(hass).dynamic_scenes.get_all()]


async def test_two_scenes_with_the_same_preset_are_told_apart(hass: HomeAssistant, monkeypatch, userdata):
    monkeypatch.setattr(DynamicScene, "start_loop", lambda self: None)
    await setup(hass, monkeypatch)
    fake_lights(hass, LIGHTS)
    first = await _save(hass, "Bright")
    second = await _save(hass, "Dim", brightness=20)

    await hass.services.async_call("scene_studio", "activate_saved_scene", {"id": second}, blocking=True)
    await hass.async_block_till_done()
    assert [p.get("saved_scene_id") for p in _running(hass)] == [second]

    # through the scene entity too
    entity_id = runtime(hass).scene_entities[first].entity_id
    await hass.services.async_call("scene", "turn_on", {"entity_id": entity_id}, blocking=True)
    await hass.async_block_till_done()
    assert [p.get("saved_scene_id") for p in _running(hass)] == [first]


async def test_a_plain_service_call_has_no_saved_scene(hass: HomeAssistant, monkeypatch, userdata):
    monkeypatch.setattr(DynamicScene, "start_loop", lambda self: None)
    await setup(hass, monkeypatch)
    fake_lights(hass, LIGHTS)
    await hass.services.async_call("scene_studio", "start_dynamic_scene", {
        "preset_id": PRESET, "targets": {"entity_id": LIGHTS}, "interval": 60,
    }, blocking=True, return_response=True)
    await hass.async_block_till_done()
    assert [p.get("saved_scene_id") for p in _running(hass)] == [None]
