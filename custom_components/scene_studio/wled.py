"""WLED presets per light (4.0).

A WLED device has its presets on a select entity of its own (not in the effect list of the light).
The select is found over the device of the light, not by name. A preset replaces color and
brightness of the scene for this light, like an effect does.
"""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

WLED_PLATFORM = "wled"
PRESET_KEY = "preset"
UNUSABLE = ("unavailable", "unknown")


def is_wled(hass: HomeAssistant, light_entity_id: str) -> bool:
    entry = er.async_get(hass).async_get(light_entity_id)
    return entry is not None and entry.platform == WLED_PLATFORM


def preset_select(hass: HomeAssistant, light_entity_id: str) -> str | None:
    """The preset select of the WLED device this light belongs to."""
    registry = er.async_get(hass)
    entry = registry.async_get(light_entity_id)
    if entry is None or entry.platform != WLED_PLATFORM or not entry.device_id:
        return None
    for other in er.async_entries_for_device(registry, entry.device_id):
        if other.domain != "select" or other.platform != WLED_PLATFORM:
            continue
        if other.translation_key == PRESET_KEY or str(other.unique_id).endswith("_" + PRESET_KEY):
            return other.entity_id
    return None


def preset_list(hass: HomeAssistant, light_entity_id: str) -> list[str]:
    """The presets saved on the WLED device of this light (empty: no WLED light or no presets)."""
    select = preset_select(hass, light_entity_id)
    state = hass.states.get(select) if select else None
    if state is None or state.state == "unavailable":
        return []
    return [option for option in (state.attributes.get("options") or []) if option]


async def apply_light_presets(hass: HomeAssistant, light_presets, light_entity_ids, context=None) -> list[str]:
    """Lights with a WLED preset show it instead of the colors and brightness of the scene.

    Returns the lights without a preset; those go on as before. A preset the device does not
    have (any more) is ignored: the light then gets the scene.
    """
    if not light_presets:
        return list(light_entity_ids)
    done = []
    for entity_id in light_entity_ids:
        preset = light_presets.get(entity_id)
        if not preset or preset not in preset_list(hass, entity_id):
            continue
        state = hass.states.get(entity_id)
        if state is None or state.state != "on":
            await hass.services.async_call("light", "turn_on", {"entity_id": entity_id}, blocking=False, context=context)
        await hass.services.async_call(
            "select", "select_option",
            {"entity_id": preset_select(hass, entity_id), "option": preset},
            blocking=False, context=context,
        )
        done.append(entity_id)
    return [entity_id for entity_id in light_entity_ids if entity_id not in done]
