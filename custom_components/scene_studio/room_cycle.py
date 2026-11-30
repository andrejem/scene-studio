"""Stepping through the saved scenes of a room (Scene Studio 3.13).

The scenes of a room are the saved scenes in that area (the area of the scene entity, else the area of
its targets, the same rule as the panel), in their order (Arrange in the panel). Scenes with
``skip_cycle`` (e.g. a scene only for motion light), time of day scenes and music scenes are left out.

The current scene of a room is the one activated last while a light of the room is on, kept in memory
(``LampModes.remember_room``; a time of day scene counts as the scene it started). After a restart the
time of the last activation of the scene entities is used.
For one lamp only (``targets``) the scene applied to exactly these lights last counts, as long as one
of them is on (kept in memory, like the lamp modes of a button).
"""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .daytime import is_daytime_scene
from .music_scenes import is_music_scene
from .util import ensure_list


def _entity_area(hass: HomeAssistant, entity_id: str | None) -> str | None:
    if not entity_id:
        return None
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None:
        return None
    if entry.area_id:
        return entry.area_id
    if entry.device_id:
        device = dr.async_get(hass).async_get(entry.device_id)
        return device.area_id if device else None
    return None


def scene_entity_id(hass: HomeAssistant, scene_id: str) -> str | None:
    return er.async_get(hass).async_get_entity_id("scene", DOMAIN, f"saved_scene_{scene_id}")


def area_of_scene(hass: HomeAssistant, scene: dict) -> str | None:
    """The room of a saved scene: area of its scene entity, else the one area of its targets."""
    area = _entity_area(hass, scene_entity_id(hass, scene["id"]))
    if area:
        return area
    targets = scene.get("targets") or {}
    areas = ensure_list(targets.get("area_id") or [])
    if len(areas) == 1:
        return areas[0]
    if areas:
        return None
    found = {_entity_area(hass, entity_id) for entity_id in ensure_list(targets.get("entity_id") or [])}
    return found.pop() if len(found) == 1 else None


def in_cycle(scene: dict) -> bool:
    return not scene.get("skip_cycle") and not is_daytime_scene(scene) and not is_music_scene(scene)


def room_scenes(hass: HomeAssistant, store, area_id: str) -> list[dict]:
    """All saved scenes of the room in their order (Arrange), also the ones left out of the cycle."""
    return [scene for scene in store.get_all() if area_of_scene(hass, scene) == area_id]


def room_lights_on(hass: HomeAssistant, area_id: str) -> bool:
    for state in hass.states.async_all("light"):
        if state.state == "on" and _entity_area(hass, state.entity_id) == area_id:
            return True
    return False


def _activated_at(hass: HomeAssistant, scene_id: str):
    entity_id = scene_entity_id(hass, scene_id)
    state = hass.states.get(entity_id) if entity_id else None
    return dt_util.parse_datetime(state.state) if state is not None and state.state else None


def current_scene_id(hass: HomeAssistant, store, daytime, area_id: str, modes=None) -> str | None:
    """The scene activated last in the room while a light of the room is on (None: room off)."""
    if not room_lights_on(hass, area_id):
        if modes is not None:
            modes.forget_room(area_id)
        return None
    remembered = modes.room(area_id) if modes is not None else None
    if remembered is not None and store.get(remembered) is not None:
        return remembered
    newest, newest_at = None, None
    for scene in room_scenes(hass, store, area_id):
        at = _activated_at(hass, scene["id"])
        if at is not None and (newest_at is None or at > newest_at):
            newest, newest_at = scene, at
    if newest is not None and is_daytime_scene(newest):
        return daytime.started_scene(newest["id"])  # the scene it started
    return newest["id"] if newest else None


def next_in_cycle(scenes: list[dict], current_id: str | None, step: int) -> dict | None:
    """The next (step 1) or previous (step -1) scene of the cycle, wrapping around.

    Without a current scene (room off or the current one is not in the cycle): the first (next) or the
    last (previous) one. A current scene left out of the cycle keeps its place in the order.
    """
    if not scenes:
        return None
    cycle = [scene for scene in scenes if in_cycle(scene)]
    if not cycle:
        return None
    ids = [scene["id"] for scene in scenes]
    if current_id not in ids:
        return cycle[0] if step > 0 else cycle[-1]
    index = ids.index(current_id)
    for offset in range(1, len(scenes) + 1):
        candidate = scenes[(index + offset * (1 if step > 0 else -1)) % len(scenes)]
        if in_cycle(candidate):
            return candidate
    return None


class LampModes:
    """The scene applied last to exactly these lights (one lamp only, ``targets``)."""

    def __init__(self, hass: HomeAssistant):
        self.hass = hass
        self._last: dict[frozenset, str] = {}
        self._rooms: dict[str, str] = {}  # area id -> scene activated last for the whole room

    @staticmethod
    def _key(lights) -> frozenset:
        return frozenset(lights)

    def remember(self, lights, scene_id: str) -> None:
        if lights:
            self._last[self._key(lights)] = scene_id

    def remember_room(self, area_id: str | None, scene_id: str) -> None:
        if area_id:
            self._rooms[area_id] = scene_id

    def room(self, area_id: str) -> str | None:
        return self._rooms.get(area_id)

    def forget_room(self, area_id: str) -> None:
        self._rooms.pop(area_id, None)

    def current(self, lights) -> str | None:
        key = self._key(lights)
        if not any((state := self.hass.states.get(entity_id)) is not None and state.state == "on" for entity_id in key):
            self._last.pop(key, None)
            return None
        return self._last.get(key)


def area_name_exists(hass: HomeAssistant, area_id: str) -> bool:
    return ar.async_get(hass).async_get_area(area_id) is not None
