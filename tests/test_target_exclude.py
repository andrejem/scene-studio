"""Targets with an "exclude" block (Home Assistant 2026.11): the excluded lights are left out (#16)."""

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er, label_registry as lr

from custom_components.scene_studio.util import light_percent_for

from .test_custom_presets import setup, userdata  # noqa: F401  (fixture and helper)

PRESET = "940fd864-51e1-4761-95d3-75d4d68835ea"  # Arctic aurora


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def _home(hass, monkeypatch):
    """Two areas (office, hallway) with a ceiling and a lamp each, a group of the two ceilings, a label."""
    calls = []

    async def turn_on(call):
        calls.append(dict(call.data))

    hass.services.async_register("light", "turn_on", turn_on)
    areas, entities, labels = ar.async_get(hass), er.async_get(hass), lr.async_get(hass)
    devices = dr.async_get(hass)
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    night = labels.async_create("Night")
    attrs = {"supported_color_modes": ["xy"], "color_mode": "xy"}
    for area_name in ("office", "hallway"):
        area = areas.async_create(area_name)
        for name in ("ceiling", "lamp"):
            device = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", f"{area_name}_{name}")})
            devices.async_update_device(device.id, area_id=area.id)
            entity = entities.async_get_or_create("light", "test", f"{area_name}_{name}", device_id=device.id,
                                                  suggested_object_id=f"{area_name}_{name}")
            if name == "lamp" and area_name == "hallway":
                entities.async_update_entity(entity.entity_id, labels={night.label_id})
            hass.states.async_set(entity.entity_id, "on", attrs)
    hass.states.async_set("light.ceilings", "on", {**attrs, "entity_id": ["light.office_ceiling", "light.hallway_ceiling"]})
    # Zigbee2MQTT publishes group members as group_entities, not entity_id.
    hass.states.async_set("light.z2m_ceilings", "on", {
        **attrs, "group_entities": ["light.office_ceiling", "light.hallway_ceiling"]})
    await setup(hass, monkeypatch)
    return calls, areas, devices, night


async def _lit(hass, calls, targets, **extra):
    calls.clear()
    await hass.services.async_call(
        "scene_studio", "apply_preset", {"preset_id": PRESET, "targets": targets, **extra}, blocking=True)
    await hass.async_block_till_done()
    return sorted(c["entity_id"] for c in calls)


def _device(hass, entity_id):
    """The device of a test light (through the entity registry: device identifiers are no longer unique
    across config entries, so Home Assistant deprecated looking a device up by them)."""
    return dr.async_get(hass).async_get(er.async_get(hass).async_get(entity_id).device_id)


async def test_the_exclude_block_leaves_lights_out(hass: HomeAssistant, monkeypatch, userdata, hass_ws_client):
    calls, areas, devices, night = await _home(hass, monkeypatch)
    office, hallway = areas.async_get_area_by_name("office").id, areas.async_get_area_by_name("hallway").id
    both = [office, hallway]
    everything = ["light.hallway_ceiling", "light.hallway_lamp", "light.office_ceiling", "light.office_lamp"]

    assert await _lit(hass, calls, {"area_id": both}) == everything   # without exclude: as before
    # the case of the issue: the ceiling of each area excluded
    assert await _lit(hass, calls, {"area_id": both, "exclude": {"entity_id": ["light.office_ceiling", "light.hallway_ceiling"]}}) \
        == ["light.hallway_lamp", "light.office_lamp"]
    assert await _lit(hass, calls, {"area_id": both, "exclude": {"area_id": hallway}}) == ["light.office_ceiling", "light.office_lamp"]
    device = _device(hass, "light.office_lamp")
    assert await _lit(hass, calls, {"area_id": both, "exclude": {"device_id": [device.id]}}) \
        == ["light.hallway_ceiling", "light.hallway_lamp", "light.office_ceiling"]
    assert await _lit(hass, calls, {"area_id": both, "exclude": {"label_id": night.label_id}}) \
        == ["light.hallway_ceiling", "light.office_ceiling", "light.office_lamp"]
    # a group in the exclude block leaves out its members
    assert await _lit(hass, calls, {"area_id": both, "exclude": {"entity_id": "light.ceilings"}}) == ["light.hallway_lamp", "light.office_lamp"]
    # together with Scene Studio's own exclude
    assert await _lit(hass, calls, {"area_id": both, "exclude": {"area_id": hallway}}, exclude=["light.office_lamp"]) == ["light.office_ceiling"]
    # an empty block changes nothing
    assert await _lit(hass, calls, {"area_id": both, "exclude": {}}) == everything

    # the panel lists the same lights
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "scene_studio/resolve_targets",
                                    "targets": {"area_id": both, "exclude": {"entity_id": ["light.office_ceiling", "light.hallway_ceiling"]}}})
    lights = (await client.receive_json())["result"]["lights"]
    assert sorted(l["entity_id"] for l in lights) == ["light.hallway_lamp", "light.office_lamp"]


async def test_a_saved_scene_with_an_exclude_block(hass: HomeAssistant, monkeypatch, userdata):
    calls, areas, _devices, _night = await _home(hass, monkeypatch)
    both = [areas.async_get_area_by_name("office").id, areas.async_get_area_by_name("hallway").id]
    saved = await hass.services.async_call("scene_studio", "save_scene", {
        "name": "Evening", "preset_id": PRESET,
        "targets": {"area_id": both, "exclude": {"entity_id": ["light.office_ceiling", "light.hallway_ceiling"]}},
    }, blocking=True, return_response=True)
    calls.clear()
    await hass.services.async_call("scene", "turn_on", {"entity_id": "scene.evening"}, blocking=True)
    await hass.async_block_till_done()
    assert sorted(c["entity_id"] for c in calls) == ["light.hallway_lamp", "light.office_lamp"], saved


async def test_z2m_group_entities_expand(hass: HomeAssistant, monkeypatch, userdata):
    calls, _areas, _devices, _night = await _home(hass, monkeypatch)

    assert await _lit(hass, calls, {"entity_id": "light.z2m_ceilings"}) == [
        "light.hallway_ceiling", "light.office_ceiling"]

    assert await _lit(
        hass, calls,
        {"entity_id": ["light.office_lamp", "light.z2m_ceilings"]},
        exclude=["light.z2m_ceilings"],
    ) == ["light.office_lamp"]

    assert await _lit(
        hass, calls, {"entity_id": "light.z2m_ceilings"},
        keep_groups=["light.z2m_ceilings"],
    ) == ["light.z2m_ceilings"]


async def test_z2m_group_entities_from_an_area(hass: HomeAssistant, monkeypatch, userdata):
    calls, areas, _devices, _night = await _home(hass, monkeypatch)
    area = areas.async_create("z2m")
    registry = er.async_get(hass)
    entry = registry.async_get_or_create("light", "test", "z2m_area_group", suggested_object_id="z2m_area_group")
    hass.states.async_set(entry.entity_id, "on", dict(hass.states.get("light.z2m_ceilings").attributes))
    registry.async_update_entity(entry.entity_id, area_id=area.id)

    assert await _lit(hass, calls, {"area_id": area.id}) == [
        "light.hallway_ceiling", "light.office_ceiling"]


async def test_z2m_group_member_brightness(hass: HomeAssistant, monkeypatch, userdata):
    await _home(hass, monkeypatch)
    assert light_percent_for(hass, "light.z2m_ceilings", {"light.office_ceiling": 40}) == 40


async def test_hidden_and_disabled_entities_are_not_implicitly_targeted(hass: HomeAssistant, monkeypatch, userdata):
    calls, areas, devices, _night = await _home(hass, monkeypatch)
    registry = er.async_get(hass)
    office = areas.async_get_area_by_name("office").id
    device = _device(hass, "light.office_lamp")

    registry.async_update_entity("light.office_lamp", hidden_by=er.RegistryEntryHider.USER)
    registry.async_update_entity("light.office_ceiling", disabled_by=er.RegistryEntryDisabler.USER)

    # Area and device expansion must follow Home Assistant's target visibility rules.
    assert await _lit(hass, calls, {"area_id": office}) == []
    assert await _lit(hass, calls, {"device_id": device.id}) == []

    # An explicit entity target remains an intentional override.
    assert await _lit(hass, calls, {"entity_id": "light.office_lamp"}) == ["light.office_lamp"]
