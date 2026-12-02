"""WLED presets of a scene (light_presets): the preset of the WLED device replaces color and brightness."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.scene_studio.wled import preset_list, preset_select

from .test_custom_presets import setup, userdata  # noqa: F401  (fixture and helper)
from .test_target_exclude import PRESET, _home, auto_enable_custom_integrations  # noqa: F401  (fixture and helper)

PRESETS = ["Fireplace", "Party"]


async def _wled(hass, area_id, state="on"):
    """A WLED strip in the room: its light and the preset select on the same device."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain="wled")
    entry.add_to_hass(hass)
    devices, entities = dr.async_get(hass), er.async_get(hass)
    device = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("wled", "aabbcc")})
    devices.async_update_device(device.id, area_id=area_id)
    entities.async_get_or_create("light", "wled", "aabbcc_0", device_id=device.id, suggested_object_id="strip")
    # the select is found over the device, not by its name
    entities.async_get_or_create("select", "wled", "aabbcc_preset", device_id=device.id, suggested_object_id="something_else")
    entities.async_get_or_create("select", "wled", "aabbcc_playlist", device_id=device.id, suggested_object_id="strip_playlist")
    hass.states.async_set("light.strip", state, {"supported_color_modes": ["rgb"], "color_mode": "rgb"})
    hass.states.async_set("select.something_else", "unknown", {"options": PRESETS})
    hass.states.async_set("select.strip_playlist", "unknown", {"options": ["Evening"]})
    selected = []

    async def select_option(call):
        selected.append(dict(call.data))

    hass.services.async_register("select", "select_option", select_option)
    return selected


async def _apply(hass, data, service="apply_preset"):
    await hass.services.async_call("scene_studio", service, {"preset_id": PRESET, **data}, blocking=True,
                                   return_response=service != "apply_preset")
    await hass.async_block_till_done()


async def test_the_preset_select_is_found_over_the_device(hass: HomeAssistant, monkeypatch, userdata):
    _calls, areas, _devices, _night = await _home(hass, monkeypatch)
    await _wled(hass, areas.async_get_area_by_name("office").id)

    assert preset_select(hass, "light.strip") == "select.something_else"
    assert preset_list(hass, "light.strip") == PRESETS
    # a light of another integration has no presets
    assert preset_select(hass, "light.office_lamp") is None
    assert preset_list(hass, "light.office_lamp") == []


async def test_a_preset_replaces_color_and_brightness(hass: HomeAssistant, monkeypatch, userdata):
    calls, areas, _devices, _night = await _home(hass, monkeypatch)
    office = areas.async_get_area_by_name("office").id
    selected = await _wled(hass, office)

    await _apply(hass, {"targets": {"area_id": office}, "light_presets": {"light.strip": "Party"}})

    assert selected == [{"entity_id": "select.something_else", "option": "Party"}]
    assert not [c for c in calls if c["entity_id"] == "light.strip"]      # no color from the scene, it is on already
    lamp = [c for c in calls if c["entity_id"] == "light.office_lamp"]
    assert len(lamp) == 1 and "xy_color" in lamp[0]


async def test_a_strip_that_is_off_is_turned_on_first(hass: HomeAssistant, monkeypatch, userdata):
    calls, areas, _devices, _night = await _home(hass, monkeypatch)
    office = areas.async_get_area_by_name("office").id
    selected = await _wled(hass, office, state="off")

    await _apply(hass, {"targets": {"area_id": office}, "light_presets": {"light.strip": "Fireplace"}})

    assert [c for c in calls if c["entity_id"] == "light.strip"] == [{"entity_id": "light.strip"}]
    assert selected == [{"entity_id": "select.something_else", "option": "Fireplace"}]


async def test_an_unknown_preset_is_ignored(hass: HomeAssistant, monkeypatch, userdata):
    calls, areas, _devices, _night = await _home(hass, monkeypatch)
    office = areas.async_get_area_by_name("office").id
    selected = await _wled(hass, office)

    await _apply(hass, {"targets": {"area_id": office}, "light_presets": {"light.strip": "Gone"}})

    assert selected == []
    strip = [c for c in calls if c["entity_id"] == "light.strip"]
    assert len(strip) == 1 and "rgb_color" in strip[0] or "xy_color" in strip[0] or "hs_color" in strip[0]


async def test_off_and_dont_control_win_over_a_preset(hass: HomeAssistant, monkeypatch, userdata):
    calls, areas, _devices, _night = await _home(hass, monkeypatch)
    office = areas.async_get_area_by_name("office").id
    selected = await _wled(hass, office)
    hass.services.async_register("light", "turn_off", lambda call: None)

    await _apply(hass, {"targets": {"area_id": office}, "light_presets": {"light.strip": "Party"},
                        "light_brightness": {"light.strip": 0}})
    await _apply(hass, {"targets": {"area_id": office, "exclude": {"entity_id": ["light.strip"]}},
                        "light_presets": {"light.strip": "Party"}})

    assert selected == []


async def test_a_preset_wins_over_an_effect_and_a_dynamic_scene_leaves_the_strip_alone(hass: HomeAssistant, monkeypatch, userdata):
    from custom_components.scene_studio.dynamic_scenes import DynamicScene

    calls, areas, _devices, _night = await _home(hass, monkeypatch)
    monkeypatch.setattr(DynamicScene, "start_loop", lambda self: None)
    office = areas.async_get_area_by_name("office").id
    selected = await _wled(hass, office)

    await _apply(hass, {"targets": {"area_id": office}, "interval": 60, "light_presets": {"light.strip": "Party"},
                        "light_effects": {"light.strip": "Fire"}}, service="start_dynamic_scene")

    assert selected == [{"entity_id": "select.something_else", "option": "Party"}]
    assert not [c for c in calls if c["entity_id"] == "light.strip"]


async def test_the_editor_gets_the_presets_and_a_saved_scene_keeps_them(hass: HomeAssistant, monkeypatch, userdata, hass_ws_client):
    _calls, areas, _devices, _night = await _home(hass, monkeypatch)
    office = areas.async_get_area_by_name("office").id
    selected = await _wled(hass, office)
    client = await hass_ws_client(hass)

    await client.send_json({"id": 1, "type": "scene_studio/resolve_targets", "targets": {"area_id": office}})
    lights = {light["entity_id"]: light for light in (await client.receive_json())["result"]["lights"]}
    assert lights["light.strip"]["preset_list"] == PRESETS
    assert lights["light.office_lamp"]["preset_list"] == []

    await hass.services.async_call("scene_studio", "save_scene", {
        "id": "wled-1", "name": "Strip", "preset_id": PRESET, "targets": {"area_id": office},
        "light_presets": {"light.strip": "Fireplace"},
    }, blocking=True, return_response=True)
    await hass.services.async_call("scene_studio", "activate_saved_scene", {"id": "wled-1"}, blocking=True)
    await hass.async_block_till_done()

    assert selected == [{"entity_id": "select.something_else", "option": "Fireplace"}]
