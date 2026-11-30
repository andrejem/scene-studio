"""The time of day as Scene Studio sees it (day, dusk, night), see daytime.py.

Other integrations and automations can use it, so the whole home shares one definition of night.
"""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .daytime import Daytime
from .data import SceneStudioConfigEntry


async def async_setup_entry(hass: HomeAssistant, entry: SceneStudioConfigEntry, async_add_entities: AddEntitiesCallback):
    async_add_entities([DaytimeSensor(entry.runtime_data.daytime)])


class DaytimeSensor(SensorEntity):
    _attr_should_poll = False
    _attr_has_entity_name = False
    _attr_name = "Scene Studio time of day"
    _attr_translation_key = "daytime"
    _attr_unique_id = "scene_studio_daytime"
    _attr_icon = "mdi:theme-light-dark"

    def __init__(self, daytime: Daytime):
        self._daytime = daytime

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._daytime.add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> str:
        # an extra time window (3.11) shows its name
        for window in self._daytime.config.get("windows", []):
            if window["id"] == self._daytime.phase:
                return window["name"]
        return self._daytime.phase

    @property
    def extra_state_attributes(self) -> dict:
        # when each phase begins next
        return {f"next_{phase}": when.isoformat() for phase, when in reversed(self._daytime.changes(4))}
