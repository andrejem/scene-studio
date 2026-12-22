# Added by andrejem (2026): the services of Scene Studio (split from __init__.py in 4.8.1).
# Modified by cmgrayb (2026): opt-in expansion of grouped lights, preset listing and name lookup actions.
# Modified by bxjrke (2026): opt-in power actions for on/off-only lights at scene start.

import time
from dataclasses import asdict, dataclass, replace

import voluptuous as vol

import homeassistant.helpers.config_validation as cv
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.service import async_register_admin_service

from . import room_cycle
from .activation import ATTR_SAVED_SCENE_ID, STARTED_FROM, async_activate_scene
from .const import *
from .data import get_data
from .daytime import is_daytime_scene
from .file_utils import find_preset_id, preset_summaries
from .migrate import async_import_scene_presets
from .optional_lights import split_optional
from .options import LightOptions
from .permissions import async_check_control
from .presets import apply_light_effects, apply_light_power, apply_preset
from .schemas import *
from .spatial import STEPS_PER_PASS
from .util import ensure_list, lights_of_targets, resolve_entity_ids, split_off, turn_off_lights
from .wled import apply_light_presets


def _target_lights(targets: dict) -> list[str]:
    """The lights named in a target (lamp mode): the key under which its scene is remembered."""
    return sorted(ensure_list(targets.get("entity_id") or []))


def _build_range(data, attr_min, attr_max, fallback):
    low = data.get(attr_min, fallback)
    high = data.get(attr_max, fallback)
    if low > high:
        raise vol.Invalid(f"'{attr_min}' must not be greater than '{attr_max}'.")
    return [low, high]


@dataclass
class PreparedLights:
    """The lights of a service call, ready for the colors of the preset."""

    preset_id: str
    lights: list[str]  # they get the colors
    optional_on: list[str]  # optional lights that are on: they get the colors too
    optional_ids: list[str]  # all optional lights
    transition: float
    options: LightOptions


def async_register_services(hass):
    """Registered once; the services work on the runtime data of the loaded config entry."""

    async def prepare(call, before_start=None) -> PreparedLights | None:
        """What applying a preset once and starting a dynamic scene have in common: resolve the lights,
        take them over from whatever controls them, and deal with those that do not get colors (plugs,
        0 %, effects, WLED presets). None: the preset "Music" without music."""
        d = get_data(hass)
        data = call.data
        targets = data.get(ATTR_TARGETS)
        options = LightOptions.from_data(data)
        preset_id = data.get(ATTR_SCENE_PRESET_ID)
        if preset_id == DAYTIME_PRESET_ID:
            raise vol.Invalid("The preset 'Time of day' has no colors: save it as a scene and choose a scene per time of day.")
        lights, optional_on, optional_ids = split_optional(
            hass, lights_of_call(data), data.get(ATTR_OPTIONAL), data.get(ATTR_KEEP_GROUPS),
            expand_groups=options.expand_groups, targets=targets, exclude=data.get(ATTR_EXCLUDE),
        )
        await async_check_control(hass, call.context, lights + optional_ids)
        if preset_id == MUSIC_PRESET_ID:
            # Colors of the cover playing in the room right now; no music, nothing happens
            preset_id = await d.music_scenes.async_adhoc_preset(targets, expand_groups=options.expand_groups)
            if preset_id is None:
                return None
        if before_start is not None:
            await before_start(call)

        d.optional_lights.forget_overlapping(lights, optional_ids)
        d.music_scenes.release_lights(lights + optional_ids)
        d.daytime.release_lights(lights + optional_ids)
        transition = data.get(ATTR_TRANSITION, 1)
        lights = await apply_light_power(hass, data.get(ATTR_LIGHT_POWER), lights, call.context)
        lights, off = split_off(hass, lights, options.light_brightness, expand_groups=options.expand_groups)
        optional_on, optional_off = split_off(
            hass, optional_on, options.light_brightness, expand_groups=options.expand_groups)
        await turn_off_lights(hass, off + optional_off, transition, call.context)
        # Lights with an effect show it instead of the preset (optional lights get the preset as before)
        lights = await apply_light_presets(hass, data.get(ATTR_LIGHT_PRESETS), lights, call.context)
        lights = await apply_light_effects(hass, data.get(ATTR_LIGHT_EFFECTS), lights, transition, call.context)
        return PreparedLights(preset_id, lights, optional_on, optional_ids, transition, options)

    def lights_of_call(data) -> list[str]:
        return lights_of_targets(
            hass, data.get(ATTR_TARGETS), data.get(ATTR_EXCLUDE), data.get(ATTR_KEEP_GROUPS),
            expand_groups=data.get(ATTR_EXPAND_GROUPS, False),
        )

    async def check_scene(call, scene, override):
        """May the user start this scene? A time of day scene can be without lights of its own: the scene
        it starts is checked by its service."""
        if lights := lights_of_call({**scene, ATTR_TARGETS: override} if override else scene):
            await async_check_control(hass, call.context, lights)

    async def apply_preset_service(call):
        prepared = await prepare(call)
        if prepared is None:
            return
        await apply_preset(
            hass, prepared.preset_id, prepared.lights + prepared.optional_on, prepared.transition,
            shuffle=call.data.get(ATTR_SHUFFLE, False), smart_shuffle=call.data.get(ATTR_SMART_SHUFFLE, False),
            options=prepared.options, context=call.context,
        )
        get_data(hass).optional_lights.register(
            prepared.optional_ids, prepared.lights, prepared.preset_id, prepared.options)

    async def start_dynamic_scene(call):
        # any dynamic scene on these lights is stopped first
        prepared = await prepare(call, before_start=stop_dynamic_scenes_for_targets)
        if prepared is None:
            return None
        interval = call.data.get(ATTR_INTERVAL)
        options = prepared.options
        if options.spatial is not None:
            # the picture moves through the room: once across in STEPS_PER_PASS color changes
            pace = interval
            if ATTR_INTERVAL_MIN in call.data or ATTR_INTERVAL_MAX in call.data:
                pace = (call.data.get(ATTR_INTERVAL_MIN, interval) + call.data.get(ATTR_INTERVAL_MAX, interval)) / 2
            options = replace(options, spatial={
                **options.spatial, "since": time.monotonic(), "period": max(1, pace) * STEPS_PER_PASS})

        parameters = {
            ATTR_SCENE_PRESET_ID: prepared.preset_id,
            "light_entity_ids": prepared.lights + prepared.optional_on,
            ATTR_TRANSITION: prepared.transition,
            ATTR_SHUFFLE: True,
            **asdict(options),
        }
        if STARTED_FROM.get():
            parameters[ATTR_SAVED_SCENE_ID] = STARTED_FROM.get()
        range_attrs = (ATTR_INTERVAL_MIN, ATTR_INTERVAL_MAX, ATTR_TRANSITION_MIN, ATTR_TRANSITION_MAX)
        if any(attr in call.data for attr in range_attrs):
            # Every light gets its own schedule with randomized interval and transition
            parameters[ATTR_PER_LIGHT] = True
            parameters[ATTR_INTERVAL_RANGE] = _build_range(call.data, ATTR_INTERVAL_MIN, ATTR_INTERVAL_MAX, interval)
            parameters[ATTR_TRANSITION_RANGE] = _build_range(
                call.data, ATTR_TRANSITION_MIN, ATTR_TRANSITION_MAX, prepared.transition)

        d = get_data(hass)
        result = d.dynamic_scenes.create_new(hass, parameters, interval)
        d.optional_lights.register(
            prepared.optional_ids, prepared.lights, prepared.preset_id, options, result["id"])
        return result

    async def stop_dynamic_scene(call):
        d = get_data(hass)
        scene_id = call.data.get(ATTR_DYNAMIC_SCENE_ID)

        # Stopping the color loop of a music scene stops the music scene, otherwise the next cover
        # would bring the colors back
        scene = d.dynamic_scenes.get_by_id(scene_id)
        if scene is not None:
            await async_check_control(hass, call.context, scene.parameters.get("light_entity_ids", []))
            d.music_scenes.release_lights(scene.parameters.get("light_entity_ids", []))
            d.daytime.release_lights(scene.parameters.get("light_entity_ids", []))
        d.dynamic_scenes.delete_by_id(scene_id)

    async def stop_dynamic_scenes_for_targets(call):
        d = get_data(hass)
        light_entity_ids = lights_of_call(call.data)
        await async_check_control(hass, call.context, light_entity_ids)

        d.music_scenes.release_lights(light_entity_ids)
        d.daytime.release_lights(light_entity_ids)
        # A dynamic scene may control a group as one light, so compare on member level too
        target_ids = set(light_entity_ids)
        for target_id in light_entity_ids:
            target_ids.update(resolve_entity_ids(hass, target_id, expand_groups=True, warn_missing=False))
        for scene in list(d.dynamic_scenes.get_all()):
            scene_ids = set(scene.parameters.get("light_entity_ids", []))
            for scene_light_id in list(scene_ids):
                scene_ids.update(resolve_entity_ids(hass, scene_light_id, expand_groups=True, warn_missing=False))
            if scene_ids & target_ids:
                d.dynamic_scenes.delete_by_id(scene.id)

        return True

    async def stop_all_dynamic_scenes(call):
        d = get_data(hass)
        lights = {light for scene in d.dynamic_scenes.get_all() for light in scene.parameters.get("light_entity_ids", [])}
        lights.update(light for session in d.music_scenes.sessions.values() for light in session.lights)
        await async_check_control(hass, call.context, lights)
        d.music_scenes.stop_all()
        d.daytime.stop_all()
        d.dynamic_scenes.stop_all()

    async def get_dynamic_scenes(call):
        d = get_data(hass)
        return d.dynamic_scenes.get_all_as_dict()

    async def save_scene(call):
        d = get_data(hass)
        old = d.saved_scenes.get(call.data.get("id") or "")
        await async_check_control(hass, call.context, {*lights_of_call(call.data), *(lights_of_call(old) if old else ())})
        scene = await d.saved_scenes.async_save_scene(dict(call.data))
        return {"scene": scene}

    async def get_presets(call):
        get_data(hass)
        return {"presets": preset_summaries()}

    async def get_preset_id(call):
        get_data(hass)
        name = call.data[ATTR_NAME]
        preset_id = find_preset_id(name)
        if preset_id is None:
            raise ServiceValidationError(f"Preset '{name}' not found.")
        return {"preset_id": preset_id}

    async def delete_saved_scene(call):
        d = get_data(hass)
        scene_id = call.data.get(ATTR_DYNAMIC_SCENE_ID)
        scene = d.saved_scenes.get(scene_id)
        if scene is None:
            raise vol.Invalid(f"Saved scene '{scene_id}' not found.")
        await async_check_control(hass, call.context, lights_of_call(scene))
        await d.saved_scenes.async_delete_scene(scene_id)

    async def activate_saved_scene(call):
        d = get_data(hass)
        scene_id = call.data.get(ATTR_DYNAMIC_SCENE_ID)
        scene = d.saved_scenes.get(scene_id)
        if scene is None:
            raise vol.Invalid(f"Saved scene '{scene_id}' not found.")

        override = call.data.get(ATTR_TARGETS)
        await check_scene(call, scene, override)
        if override:
            d.lamp_modes.remember(_target_lights(override), scene_id)
        if not override:
            # the scene entity shows the last activation (active tile in panel and room card), also
            # when the scene is started through this service (panel, buttons) instead of scene.turn_on
            entity = d.scene_entities.get(scene_id)
            if entity is not None:
                entity.mark_activated()
        if is_daytime_scene(scene):
            # the scene of the current phase (day, dusk, night)
            await d.daytime.async_activate(scene, override, context=call.context)
            started = d.daytime.started_scene(scene_id)
            if override and started:
                d.lamp_modes.remember(_target_lights(override), started)  # the lamp shows that scene
            elif started:
                d.lamp_modes.remember_room(room_cycle.area_of_scene(hass, scene), started)
            return
        if not override:
            d.lamp_modes.remember_room(room_cycle.area_of_scene(hass, scene), scene_id)
        await async_activate_scene(hass, scene, override, call.data.get(ATTR_DYNAMIC), context=call.context)

    async def step_room_scene(call):
        """(3.13) The next or previous saved scene of a room, in the order of the panel (room_cycle.py)."""
        d = get_data(hass)
        area_id = call.data["area_id"]
        if not room_cycle.area_name_exists(hass, area_id):
            raise vol.Invalid(f"Area '{area_id}' not found.")
        targets = call.data.get(ATTR_TARGETS)
        scenes = room_cycle.room_scenes(hass, d.saved_scenes, area_id)
        current = call.data.get("from_scene")
        if current and is_daytime_scene(d.saved_scenes.get(current)):
            current = d.daytime.started_scene(current)  # a time of day scene: the scene it started
        if not current and targets:
            current = d.lamp_modes.current(_target_lights(targets))
        if not current:
            # the whole room, or lamps without a scene of their own: from the scene of the room (3.13.1)
            current = room_cycle.current_scene_id(hass, d.saved_scenes, d.daytime, area_id, d.lamp_modes)
        scene = room_cycle.next_in_cycle(scenes, current, 1 if call.data["direction"] == "next" else -1)
        if scene is None:
            raise vol.Invalid(f"No scene to step to in area '{area_id}'.")
        await hass.services.async_call(DOMAIN, SERVICE_ACTIVATE_SAVED_SCENE,
                                       {ATTR_DYNAMIC_SCENE_ID: scene["id"], **({ATTR_TARGETS: targets} if targets else {})},
                                       blocking=True, context=call.context)
        # (3.13.1) which scene it started, e.g. for a button that remembers the mode of its lamps
        return {"scene_id": scene["id"], "name": scene["name"]}

    async def step_time_of_day_scene(call):
        """(3.11) The next or previous scene of a running time of day scene (not running: the current one)."""
        d = get_data(hass)
        scene_id = call.data.get(ATTR_DYNAMIC_SCENE_ID)
        scene = d.saved_scenes.get(scene_id)
        if scene is None or not is_daytime_scene(scene):
            raise vol.Invalid(f"Time of day scene '{scene_id}' not found.")
        override = call.data.get(ATTR_TARGETS)
        await check_scene(call, scene, override)
        if not override:
            entity = d.scene_entities.get(scene_id)
            if entity is not None:
                entity.mark_activated()
        await d.daytime.async_activate(scene, override, step=1 if call.data["direction"] == "next" else -1,
                                       context=call.context)

    for service, handler, schema, response in (
        (SERVICE_APPLY_PRESET, apply_preset_service, APPLY_PRESET_SCHEMA, SupportsResponse.NONE),
        (SERVICE_GET_DYNAMIC_SCENES, get_dynamic_scenes, None, SupportsResponse.ONLY),
        (SERVICE_START_DYNAMIC_SCENE, start_dynamic_scene, START_DYNAMIC_SCENE_SCHEMA, SupportsResponse.OPTIONAL),
        (SERVICE_STOP_DYNAMIC_SCENE, stop_dynamic_scene, STOP_DYNAMIC_SCENE_SCHEMA, SupportsResponse.NONE),
        (SERVICE_STOP_DYNAMIC_SCENES_FOR_TARGETS, stop_dynamic_scenes_for_targets, STOP_DYNAMIC_SCENES_FOR_TARGETS_SCHEMA, SupportsResponse.NONE),
        (SERVICE_STOP_ALL_DYNAMIC_SCENES, stop_all_dynamic_scenes, None, SupportsResponse.NONE),
        (SERVICE_SAVE_SCENE, save_scene, SAVE_SCENE_SCHEMA, SupportsResponse.OPTIONAL),
        (SERVICE_GET_PRESETS, get_presets, None, SupportsResponse.ONLY),
        (SERVICE_GET_PRESET_ID, get_preset_id, PRESET_NAME_SCHEMA, SupportsResponse.ONLY),
        (SERVICE_DELETE_SAVED_SCENE, delete_saved_scene, SAVED_SCENE_ID_SCHEMA, SupportsResponse.NONE),
        (SERVICE_ACTIVATE_SAVED_SCENE, activate_saved_scene, ACTIVATE_SAVED_SCENE_SCHEMA, SupportsResponse.NONE),
        (SERVICE_STEP_ROOM_SCENE, step_room_scene, STEP_ROOM_SCENE_SCHEMA, SupportsResponse.OPTIONAL),
        (SERVICE_STEP_TIME_OF_DAY_SCENE, step_time_of_day_scene, STEP_TIME_OF_DAY_SCENE_SCHEMA, SupportsResponse.NONE),
    ):
        hass.services.async_register(DOMAIN, service, handler, schema=schema, supports_response=response)

    async def import_scene_presets(call):
        d = get_data(hass)
        return await async_import_scene_presets(
            hass, d.saved_scenes,
            take_over_entities=call.data["take_over_entities"],
            overwrite=call.data["overwrite"],
        )

    # changes entries of another integration: admins only
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_IMPORT_SCENE_PRESETS,
        import_scene_presets,
        schema=vol.Schema({
            vol.Optional("take_over_entities", default=True): cv.boolean,
            vol.Optional("overwrite", default=False): cv.boolean,
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )
