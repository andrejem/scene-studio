# Added by andrejem (2026): the state of the lights before the music, and how they get it back.
# Modified by firepinn (2026): restoring the lights switches WLED segments that show a gradient to Solid
# (option wled_gradients, GradientLights.one_color_effect), except lights with ``keep_effect``.

from __future__ import annotations

import asyncio

from homeassistant.core import HomeAssistant

from .const import ATTR_LIGHT_BRIGHTNESS, ATTR_LIGHT_POWER, ATTR_TRANSITION
from .data import find_data
from .presets import is_onoff_light
from .util import light_percent_for

RESTORE_TRANSITION = 2


def _is_on(hass: HomeAssistant, entity_id: str) -> bool:
    state = hass.states.get(entity_id)
    return state is not None and state.state == "on"


def take_snapshot(hass: HomeAssistant, scene: dict, lights: list[str]) -> dict[str, dict]:
    """What these lights show now, for async_restore()."""
    snapshot = {}
    power = scene.get(ATTR_LIGHT_POWER) or {}
    for entity_id in lights:
        state = hass.states.get(entity_id)
        if state is None:
            continue
        if is_onoff_light(state) and entity_id not in power and light_percent_for(
            hass, entity_id, scene.get(ATTR_LIGHT_BRIGHTNESS),
            expand_groups=scene.get("expand_groups", False),
        ) != 0:
            continue  # An unchanged on/off light should not be switched during restoration.
        attrs = state.attributes
        snapshot[entity_id] = {
            "on": state.state == "on",
            "brightness": attrs.get("brightness"),
            "color_mode": attrs.get("color_mode"),
            "xy_color": attrs.get("xy_color"),
            "color_temp_kelvin": attrs.get("color_temp_kelvin"),
        }
    return snapshot


async def async_restore(hass: HomeAssistant, snapshot: dict[str, dict], keep_effect=frozenset()) -> None:
    """Give the lights back what they showed. ``keep_effect``: lights that already got an effect back."""
    tasks = []
    runtime = find_data(hass)

    def one_color_effect(entity_id):
        """Solid for a WLED segment that would keep the gradient of the music (wled_gradients)."""
        if runtime is None or entity_id in keep_effect:
            return None
        return runtime.gradient.one_color_effect(entity_id, hass.states.get(entity_id))

    for entity_id, saved in snapshot.items():
        if is_onoff_light(hass.states.get(entity_id)):
            if saved["on"] != _is_on(hass, entity_id):
                tasks.append(hass.services.async_call(
                    "light", "turn_on" if saved["on"] else "turn_off", {"entity_id": entity_id}, blocking=True,
                ))
            continue
        if not saved["on"]:
            if _is_on(hass, entity_id):
                tasks.append(hass.services.async_call(
                    "light", "turn_off", {"entity_id": entity_id, ATTR_TRANSITION: RESTORE_TRANSITION},
                    blocking=True,
                ))
            continue
        data = {"entity_id": entity_id, ATTR_TRANSITION: RESTORE_TRANSITION}
        if saved.get("brightness"):
            data["brightness"] = saved["brightness"]
        if saved.get("color_mode") == "color_temp" and saved.get("color_temp_kelvin"):
            data["color_temp_kelvin"] = saved["color_temp_kelvin"]
        elif saved.get("xy_color"):
            data["xy_color"] = saved["xy_color"]
        # a WLED segment would keep the gradient of the music around the restored color
        if (effect := one_color_effect(entity_id)) is not None:
            data["effect"] = effect
        tasks.append(hass.services.async_call("light", "turn_on", data, blocking=True))
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
