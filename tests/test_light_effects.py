"""Light effects of a scene (light_effects): the effect replaces color and brightness of the light."""

from homeassistant.core import HomeAssistant

from custom_components.scene_studio.dynamic_scenes import DynamicScene

from .test_custom_presets import setup, userdata  # noqa: F401  (fixture and helper)
from .test_target_exclude import PRESET, _home, auto_enable_custom_integrations  # noqa: F401  (fixture and helper)

EFFECT_LIST = ["Moonlight", "Blaze"]


async def _apply(hass, data):
    await hass.services.async_call("scene_studio", "apply_preset", {"preset_id": PRESET, **data}, blocking=True)
    await hass.async_block_till_done()


async def test_an_effect_replaces_color_and_brightness(hass: HomeAssistant, monkeypatch, userdata):
    calls, areas, _devices, _night = await _home(hass, monkeypatch)
    office = areas.async_get_area_by_name("office").id
    hass.states.async_set("light.office_ceiling", "on",
                          {"supported_color_modes": ["xy"], "color_mode": "xy", "effect_list": EFFECT_LIST})

    await _apply(hass, {"targets": {"area_id": office}, "light_effects": {"light.office_ceiling": "Moonlight"}})

    ceiling = [c for c in calls if c["entity_id"] == "light.office_ceiling"]
    lamp = [c for c in calls if c["entity_id"] == "light.office_lamp"]
    assert ceiling == [{"entity_id": "light.office_ceiling", "effect": "Moonlight", "transition": 1}]
    assert len(lamp) == 1 and "xy_color" in lamp[0] and "effect" not in lamp[0]


async def test_dont_control_wins_over_an_effect(hass: HomeAssistant, monkeypatch, userdata):
    calls, areas, _devices, _night = await _home(hass, monkeypatch)
    office = areas.async_get_area_by_name("office").id
    hass.states.async_set("light.office_ceiling", "on",
                          {"supported_color_modes": ["xy"], "color_mode": "xy", "effect_list": EFFECT_LIST})

    await _apply(hass, {
        "targets": {"area_id": office, "exclude": {"entity_id": ["light.office_ceiling"]}},
        "light_effects": {"light.office_ceiling": "Moonlight"},
    })

    assert not [c for c in calls if c["entity_id"] == "light.office_ceiling"]


async def test_a_dynamic_scene_shows_the_effect_once_and_is_sent_once(hass: HomeAssistant, monkeypatch, userdata):
    calls, areas, _devices, _night = await _home(hass, monkeypatch)
    # the color loops are not needed here; only the start of the scene is tested
    monkeypatch.setattr(DynamicScene, "start_loop", lambda self: None)
    office = areas.async_get_area_by_name("office").id
    hass.states.async_set("light.office_ceiling", "on",
                          {"supported_color_modes": ["xy"], "color_mode": "xy", "effect_list": EFFECT_LIST})

    await hass.services.async_call("scene_studio", "start_dynamic_scene", {
        "preset_id": PRESET, "targets": {"area_id": office}, "interval": 60,
        "light_effects": {"light.office_ceiling": "Blaze"},
    }, blocking=True, return_response=True)
    await hass.async_block_till_done()

    ceiling = [c for c in calls if c["entity_id"] == "light.office_ceiling"]
    assert ceiling == [{"entity_id": "light.office_ceiling", "effect": "Blaze", "transition": 1}]


async def test_a_saved_scene_keeps_its_effects(hass: HomeAssistant, monkeypatch, userdata):
    calls, areas, _devices, _night = await _home(hass, monkeypatch)
    office = areas.async_get_area_by_name("office").id
    hass.states.async_set("light.office_ceiling", "on",
                          {"supported_color_modes": ["xy"], "color_mode": "xy", "effect_list": EFFECT_LIST})
    await hass.services.async_call("scene_studio", "save_scene", {
        "name": "Evening", "preset_id": PRESET, "targets": {"area_id": office},
        "light_effects": {"light.office_ceiling": "Moonlight"},
    }, blocking=True, return_response=True)
    calls.clear()
    await hass.services.async_call("scene", "turn_on", {"entity_id": "scene.evening"}, blocking=True)
    await hass.async_block_till_done()
    assert [c for c in calls if c["entity_id"] == "light.office_ceiling"] == [
        {"entity_id": "light.office_ceiling", "effect": "Moonlight", "transition": 1}]
