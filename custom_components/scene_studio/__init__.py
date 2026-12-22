# Modified by cmgrayb (2026): opt-in expansion of grouped lights in services and scenes.
# Modified by cmgrayb (2026): preset listing and name lookup actions.
# Modified by andrejem (2026): start_dynamic_scene accepts optional per-light
# interval/transition ranges (interval_min/max, transition_min/max).
# Saved scenes: save/delete/activate services and a scene platform.
# Optional exclude list, keep_groups and optional lights for apply_preset, start_dynamic_scene
# and saved scenes. activate_saved_scene can apply a saved scene to other lights (targets).
# Brightness per light (light_brightness), 0 % turns the light off when the scene starts.
# Light effects per light (light_effects): the effect of the lamp replaces color and brightness.
# Import from Scene Presets (import_scene_presets, admins only).
# Music scenes: colors from the album cover of a media player (music_scenes.py).
# Gradient lamps get all colors of the preset (gradient.py, option gradient).
# Soft fade (3.8): marked lights are faded by Scene Studio in steps (soft_fade.py).
# The integration can be reloaded: everything that runs lives in entry.runtime_data (data.py).
# activate_saved_scene marks the scene entity as activated (active tile).
# Modified by bxjrke (2026): opt-in power actions for on/off-only lights at scene start.
# Modified by firepinn (2026): gradient lamps get the config entry for the option wled_gradients.

import contextvars
import voluptuous as vol
import homeassistant.helpers.config_validation as cv
import logging
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.service import async_register_admin_service
from .const import *

from .dynamic_scenes import DynamicScene, DynamicSceneManager
from .presets import apply_preset, apply_light_effects, apply_light_power
from .wled import apply_light_presets
from .cover_rules import GROUPS as COLOR_GROUPS
from .view import async_setup_view, async_remove_view
from .util import ensure_list, lights_of_targets, resolve_entity_ids, split_off, turn_off_lights
from .websocket_api import async_setup_websocket_api
from .saved_scenes import SavedSceneStore, build_service_call
from .optional_lights import OptionalLights, split_optional
from .migrate import async_import_scene_presets
from .daytime import Daytime, is_daytime_scene
from .music_scenes import MusicScenes, AUTO_START_OPTIONS, AUTO_START_NEVER, runtime_preset_id, is_music_scene
from .file_utils import RUNTIME_PRESETS, find_preset_id, preset_summaries
from .gradient import GradientLights
from .soft_fade import SoftFade
from . import room_cycle
from .spatial import RoomPlans, STEPS_PER_PASS
import time
from .data import SceneStudioConfigEntry, SceneStudioData, get_data
from .file_utils import async_ensure_directories, async_reload_preset_data

PLATFORMS = ["scene", "sensor"]

CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)


def _target_lights(targets: dict) -> list[str]:
    """The lights named in a target (lamp mode): the key under which its scene is remembered."""
    return sorted(ensure_list(targets.get("entity_id") or []))

# 0 = the light is turned off when the scene starts
LIGHT_BRIGHTNESS = vol.Schema({cv.entity_id: vol.All(vol.Coerce(float), vol.Range(min=0, max=100))})
LIGHT_POWER = vol.Schema({cv.entity_domain("light"): vol.In(("on", "off"))})

# Effect per light, e.g. a Nanoleaf or Govee effect from its effect_list; replaces color and brightness
LIGHT_EFFECTS = vol.Schema({cv.entity_id: cv.string})
# WLED preset per light (4.0), from the preset select of the WLED device
LIGHT_PRESETS = vol.Schema({cv.entity_id: cv.string})
# Room canvas (4.0): colors by the place of the lights on a room plan. "direction" is where a dynamic
# scene moves the picture to (degrees, 0 = to the right, 90 = down on the plan). "colors" (4.7):
# "preset" (default) – the lights get colors of the preset; "picture" – the color of the picture itself
SPATIAL = vol.Any(None, vol.Schema({
    vol.Optional("direction", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=359)),
    vol.Optional("colors"): vol.In(["preset", "picture"]),
}))

APPLY_PRESET_SCHEMA = vol.Schema({
    vol.Required(ATTR_SCENE_PRESET_ID): cv.string,
    vol.Required(ATTR_TARGETS): vol.Any(dict),
    vol.Optional(ATTR_BRIGHTNESS): vol.Coerce(int),
    vol.Optional(ATTR_TRANSITION, default=1): vol.Coerce(int),
    vol.Optional(ATTR_SHUFFLE, default=False): cv.boolean,
    vol.Optional(ATTR_SMART_SHUFFLE, default=False): cv.boolean,
    vol.Optional(ATTR_EXCLUDE): cv.entity_ids,
    vol.Optional(ATTR_KEEP_GROUPS): cv.entity_ids,
    vol.Optional(ATTR_EXPAND_GROUPS): cv.boolean,
    vol.Optional(ATTR_OPTIONAL): cv.entity_ids,
    vol.Optional(ATTR_LIGHT_BRIGHTNESS): LIGHT_BRIGHTNESS,
    vol.Optional(ATTR_LIGHT_POWER): LIGHT_POWER,
    vol.Optional(ATTR_LIGHT_PRESETS): LIGHT_PRESETS,
    vol.Optional(ATTR_LIGHT_EFFECTS): LIGHT_EFFECTS,
    vol.Optional(ATTR_GRADIENT): cv.boolean,
    vol.Optional(ATTR_SATURATION): vol.All(vol.Coerce(float), vol.Range(min=-100, max=100)),
    vol.Optional(ATTR_BRIGHTEN_DEEP): cv.boolean,
    vol.Optional(ATTR_LIGHTEN_DEEP): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
    vol.Optional(ATTR_SPATIAL): SPATIAL,
})

START_DYNAMIC_SCENE_SCHEMA = vol.Schema({
    vol.Required(ATTR_SCENE_PRESET_ID): cv.string,
    vol.Required(ATTR_TARGETS): vol.Any(dict),
    vol.Optional(ATTR_INTERVAL, default=60): vol.Coerce(int),
    vol.Optional(ATTR_LIGHT_EFFECTS): LIGHT_EFFECTS,
    vol.Optional(ATTR_BRIGHTNESS): vol.Coerce(int),
    vol.Optional(ATTR_TRANSITION, default=1): vol.Coerce(int),
    vol.Optional(ATTR_INTERVAL_MIN): vol.All(vol.Coerce(float), vol.Range(min=1)),
    vol.Optional(ATTR_INTERVAL_MAX): vol.All(vol.Coerce(float), vol.Range(min=1)),
    vol.Optional(ATTR_TRANSITION_MIN): vol.All(vol.Coerce(float), vol.Range(min=0)),
    vol.Optional(ATTR_TRANSITION_MAX): vol.All(vol.Coerce(float), vol.Range(min=0)),
    vol.Optional(ATTR_EXCLUDE): cv.entity_ids,
    vol.Optional(ATTR_KEEP_GROUPS): cv.entity_ids,
    vol.Optional(ATTR_EXPAND_GROUPS): cv.boolean,
    vol.Optional(ATTR_OPTIONAL): cv.entity_ids,
    vol.Optional(ATTR_LIGHT_BRIGHTNESS): LIGHT_BRIGHTNESS,
    vol.Optional(ATTR_LIGHT_POWER): LIGHT_POWER,
    vol.Optional(ATTR_LIGHT_PRESETS): LIGHT_PRESETS,
    vol.Optional(ATTR_GRADIENT): cv.boolean,
    vol.Optional(ATTR_SATURATION): vol.All(vol.Coerce(float), vol.Range(min=-100, max=100)),
    vol.Optional(ATTR_BRIGHTEN_DEEP): cv.boolean,
    vol.Optional(ATTR_LIGHTEN_DEEP): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
    vol.Optional(ATTR_SPATIAL): SPATIAL,
})


def _build_range(data, attr_min, attr_max, fallback):
    low = data.get(attr_min, fallback)
    high = data.get(attr_max, fallback)
    if low > high:
        raise vol.Invalid(f"'{attr_min}' must not be greater than '{attr_max}'.")
    return [low, high]

STOP_DYNAMIC_SCENE_SCHEMA = vol.Schema({
    vol.Required(ATTR_DYNAMIC_SCENE_ID): cv.string,
})

COLOR_RULE = vol.Schema({
    vol.Required("colors"): vol.All(cv.ensure_list, [vol.In(COLOR_GROUPS)]),
    vol.Exclusive("effect", "show"): cv.string,
    vol.Exclusive("preset", "show"): cv.string,
})

MUSIC_SCHEMA = vol.Schema({
    # default: speaker of the room; "any": whichever speaker is playing
    vol.Optional("media_player"): vol.Any(MEDIA_PLAYER_ANY, cv.entity_domain("media_player")),
    vol.Optional("auto_start", default=AUTO_START_NEVER): vol.In(AUTO_START_OPTIONS),
    vol.Optional("when_on", default=False): cv.boolean,
    # lights off and on again within 30 minutes while the music plays: continue the music scene
    vol.Optional("resume", default=False): cv.boolean,
    # (4.1) the lights stay on in their last colors when the music stops, the scene waits for the music
    vol.Optional("keep_on", default=False): cv.boolean,
    # which colors of the cover count (3.6): 100 = the most vivid ones (as before), 0 = the largest areas
    vol.Optional("focus", default=100): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
    # lights that show only the main color or only the accent colors of the cover; others get all colors
    vol.Optional("roles", default=dict): {cv.entity_id: vol.In(["main", "accent"])},
    # effects / WLED presets by cover color (4.0): per light a list of rules, each color group in one rule
    vol.Optional("color_rules"): {cv.entity_id: [COLOR_RULE]},
})

# Time of day scene (3.7): the id of another saved scene per phase; "follow" changes the scene by
# itself when the phase changes while it is active
# (3.11) besides day, dusk and night, a scene can have a scene for every extra time window: vol.Extra
DAYTIME_SCHEMA = vol.Schema({
    vol.Optional("follow", default=False): cv.boolean,
    vol.Optional("cycle"): cv.boolean,  # (3.11) starting it again while it runs goes to the next scene
    vol.Extra: vol.Any(None, cv.string),
})

SAVE_SCENE_SCHEMA = vol.Schema({
    vol.Optional(ATTR_DYNAMIC_SCENE_ID): cv.string,
    vol.Required(ATTR_NAME): vol.All(cv.string, vol.Length(min=1)),
    vol.Required(ATTR_SCENE_PRESET_ID): cv.string,
    vol.Required(ATTR_TARGETS): vol.Any(dict),
    vol.Optional(ATTR_DYNAMIC, default=False): cv.boolean,
    vol.Optional(ATTR_BRIGHTNESS): vol.Coerce(int),
    vol.Optional(ATTR_TRANSITION): vol.Coerce(int),
    vol.Optional(ATTR_SHUFFLE): cv.boolean,
    vol.Optional(ATTR_SMART_SHUFFLE): cv.boolean,
    vol.Optional(ATTR_INTERVAL): vol.Coerce(int),
    vol.Optional(ATTR_INTERVAL_MIN): vol.All(vol.Coerce(float), vol.Range(min=1)),
    vol.Optional(ATTR_INTERVAL_MAX): vol.All(vol.Coerce(float), vol.Range(min=1)),
    vol.Optional(ATTR_TRANSITION_MIN): vol.All(vol.Coerce(float), vol.Range(min=0)),
    vol.Optional(ATTR_TRANSITION_MAX): vol.All(vol.Coerce(float), vol.Range(min=0)),
    vol.Optional(ATTR_EXCLUDE): cv.entity_ids,
    vol.Optional(ATTR_KEEP_GROUPS): cv.entity_ids,
    vol.Optional(ATTR_EXPAND_GROUPS): cv.boolean,
    vol.Optional(ATTR_OPTIONAL): cv.entity_ids,
    vol.Optional(ATTR_LIGHT_BRIGHTNESS): LIGHT_BRIGHTNESS,
    vol.Optional(ATTR_LIGHT_POWER): LIGHT_POWER,
    vol.Optional(ATTR_LIGHT_PRESETS): LIGHT_PRESETS,
    vol.Optional(ATTR_LIGHT_EFFECTS): LIGHT_EFFECTS,
    vol.Optional(ATTR_GRADIENT): cv.boolean,
    vol.Optional(ATTR_SATURATION): vol.All(vol.Coerce(float), vol.Range(min=-100, max=100)),
    vol.Optional(ATTR_BRIGHTEN_DEEP): cv.boolean,
    vol.Optional(ATTR_LIGHTEN_DEEP): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
    vol.Optional(ATTR_SPATIAL): SPATIAL,
    vol.Optional("music"): MUSIC_SCHEMA,
    vol.Optional("daytime"): DAYTIME_SCHEMA,
    vol.Optional("skip_cycle"): cv.boolean,  # (3.13) left out by step_room_scene
})

SAVED_SCENE_ID_SCHEMA = vol.Schema({
    vol.Required(ATTR_DYNAMIC_SCENE_ID): cv.string,
})

ACTIVATE_SAVED_SCENE_SCHEMA = vol.Schema({
    vol.Required(ATTR_DYNAMIC_SCENE_ID): cv.string,
    vol.Optional(ATTR_DYNAMIC): cv.boolean,
    vol.Optional(ATTR_TARGETS): vol.Any(dict),
})

STEP_TIME_OF_DAY_SCENE_SCHEMA = vol.Schema({
    vol.Required(ATTR_DYNAMIC_SCENE_ID): cv.string,
    vol.Optional("direction", default="next"): vol.In(["next", "previous"]),
    vol.Optional(ATTR_TARGETS): vol.Any(dict),
})

STEP_ROOM_SCENE_SCHEMA = vol.Schema({
    vol.Required("area_id"): cv.string,
    vol.Optional("direction", default="next"): vol.In(["next", "previous"]),
    vol.Optional(ATTR_TARGETS): vol.Any(dict),
    vol.Optional("from_scene"): cv.string,  # (3.13.1) step from this saved scene instead of the one remembered
})

STOP_DYNAMIC_SCENES_FOR_TARGETS_SCHEMA = vol.Schema({
    vol.Required(ATTR_TARGETS): vol.Any(dict),
    vol.Optional(ATTR_EXPAND_GROUPS): cv.boolean,
})


_LOGGER = logging.getLogger(__name__)

def _detach_from_dynamic_scenes(hass, light_entity_ids):
    """Remove lights from running dynamic scenes; a scene without lights left is stopped."""
    targets = set(light_entity_ids)
    for light_entity_id in light_entity_ids:
        targets.update(resolve_entity_ids(hass, light_entity_id, expand_groups=True, warn_missing=False))
    manager = get_data(hass).dynamic_scenes
    for scene in list(manager.get_all()):
        scene_ids = list(scene.parameters.get("light_entity_ids", []))
        leaving = [
            entity_id for entity_id in scene_ids
            if entity_id in targets or targets & set(resolve_entity_ids(hass, entity_id, expand_groups=True, warn_missing=False))
        ]
        if not leaving:
            continue
        if len(leaving) == len(scene_ids):
            manager.delete_by_id(scene.id)
        else:
            for entity_id in leaving:
                scene.remove_light(entity_id)


# (4.2) the saved scene a dynamic scene is started from, so the panel can show which scene runs even
# when several scenes of a room use the same preset (GitHub #35)
_STARTED_FROM = contextvars.ContextVar("scene_studio_started_from", default=None)
ATTR_SAVED_SCENE_ID = "saved_scene_id"


def _lights_of(hass, targets, exclude=None, keep_groups=None, *, expand_groups=False):
    return lights_of_targets(hass, targets, exclude, keep_groups, expand_groups=expand_groups)

async def async_activate_scene(hass, scene, override=None, dynamic=None, transition=None):
    """Start a saved scene (not a time of day scene) and return the lights it was put on."""
    d = get_data(hass)
    scene_id = scene["id"]
    if is_music_scene(scene) and not override:
        await d.music_scenes.async_activate(scene)
        return _lights_of(hass, scene.get(ATTR_TARGETS) or {}, scene.get(ATTR_EXCLUDE),
                          scene.get(ATTR_KEEP_GROUPS), expand_groups=scene.get(ATTR_EXPAND_GROUPS, False))

    service, service_data = build_service_call(scene, dynamic)
    if transition is not None and service == SERVICE_APPLY_PRESET:
        service_data[ATTR_TRANSITION] = transition
    if is_music_scene(scene) and runtime_preset_id(scene_id) in RUNTIME_PRESETS:
        # A lamp mode of a music scene shows the current cover colors
        service_data[ATTR_SCENE_PRESET_ID] = runtime_preset_id(scene_id)
    if override:
        # Apply the saved scene to other lights, e.g. one lamp of the room (lamp modes)
        for key in (ATTR_EXCLUDE, ATTR_KEEP_GROUPS, ATTR_OPTIONAL, ATTR_LIGHT_POWER):
            service_data.pop(key, None)
        service_data[ATTR_TARGETS] = override
        # A lamp mode turns these lamps on: 0 % (off) does not apply, they get the scene brightness
        if service_data.get(ATTR_LIGHT_BRIGHTNESS):
            service_data[ATTR_LIGHT_BRIGHTNESS] = {
                key: value for key, value in service_data[ATTR_LIGHT_BRIGHTNESS].items() if value > 0
            }
        lights = _lights_of(hass, override, expand_groups=scene.get(ATTR_EXPAND_GROUPS, False))
        # These lights leave running dynamic scenes, the other lights of those scenes keep going
        _detach_from_dynamic_scenes(hass, lights)
    else:
        lights = _lights_of(hass, scene.get(ATTR_TARGETS) or {}, scene.get(ATTR_EXCLUDE),
                            scene.get(ATTR_KEEP_GROUPS), expand_groups=scene.get(ATTR_EXPAND_GROUPS, False))
        if service == SERVICE_APPLY_PRESET:
            # A running dynamic scene on these lights would immediately override the static one. Only
            # the lights of the scene: a dynamic scene on lights it leaves out keeps going
            await hass.services.async_call(
                DOMAIN, SERVICE_STOP_DYNAMIC_SCENES_FOR_TARGETS,
                {ATTR_TARGETS: {"entity_id": lights}}, blocking=True,
            )
    token = _STARTED_FROM.set(None if override else scene_id)
    try:
        await hass.services.async_call(DOMAIN, service, service_data, blocking=True)
    finally:
        _STARTED_FROM.reset(token)
    return lights


async def async_setup(hass, config):
    # Services are registered once; they work on the runtime data of the loaded config entry.

    async def apply_preset_service(call):
        d = get_data(hass)
        preset_id = call.data.get(ATTR_SCENE_PRESET_ID)
        targets = call.data.get(ATTR_TARGETS)
        if preset_id == DAYTIME_PRESET_ID:
            raise vol.Invalid("The preset 'Time of day' has no colors: save it as a scene and choose a scene per time of day.")
        if preset_id == MUSIC_PRESET_ID:
            # Colors of the cover playing in the room right now; no music, nothing happens
            preset_id = await d.music_scenes.async_adhoc_preset(
                targets, expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False))
            if preset_id is None:
                return
        brightness_override = call.data.get(ATTR_BRIGHTNESS)
        transition = call.data.get(ATTR_TRANSITION, 1)
        shuffle = call.data.get(ATTR_SHUFFLE, False)
        smart_shuffle = call.data.get(ATTR_SMART_SHUFFLE, False)

        light_entity_ids = lights_of_targets(
            hass, targets, call.data.get(ATTR_EXCLUDE), call.data.get(ATTR_KEEP_GROUPS),
            expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False),
        )
        light_entity_ids, optional_on, optional_ids = split_optional(
            hass, light_entity_ids, call.data.get(ATTR_OPTIONAL), call.data.get(ATTR_KEEP_GROUPS),
            expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False),
            targets=targets, exclude=call.data.get(ATTR_EXCLUDE),
        )
        d.optional_lights.forget_overlapping(light_entity_ids, optional_ids)
        d.music_scenes.release_lights(light_entity_ids + optional_ids)
        d.daytime.release_lights(light_entity_ids + optional_ids)
        light_entity_ids = await apply_light_power(hass, call.data.get(ATTR_LIGHT_POWER), light_entity_ids)
        light_brightness = call.data.get(ATTR_LIGHT_BRIGHTNESS)
        light_entity_ids, off_ids = split_off(hass, light_entity_ids, light_brightness,
                                               expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False))
        optional_on, optional_off = split_off(hass, optional_on, light_brightness,
                                             expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False))
        await turn_off_lights(hass, off_ids + optional_off, transition)

        # Lights with an effect show it instead of the preset (optional lights get the preset as before)
        light_entity_ids = await apply_light_presets(hass, call.data.get(ATTR_LIGHT_PRESETS), light_entity_ids)
        light_entity_ids = await apply_light_effects(
            hass, call.data.get(ATTR_LIGHT_EFFECTS), light_entity_ids, transition)

        await apply_preset(
            hass,
            preset_id,
            light_entity_ids + optional_on,
            transition,
            shuffle,
            smart_shuffle,
            brightness_override,
            light_brightness=call.data.get(ATTR_LIGHT_BRIGHTNESS),
            gradient=call.data.get(ATTR_GRADIENT, True),
            saturation=call.data.get(ATTR_SATURATION),
            brighten_deep=call.data.get(ATTR_BRIGHTEN_DEEP),
            lighten_deep=call.data.get(ATTR_LIGHTEN_DEEP),
            spatial=call.data.get(ATTR_SPATIAL),
            expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False),
        )
        d.optional_lights.register(
            optional_ids, light_entity_ids, preset_id, brightness_override,
            light_brightness=call.data.get(ATTR_LIGHT_BRIGHTNESS),
            saturation=call.data.get(ATTR_SATURATION),
            brighten_deep=call.data.get(ATTR_BRIGHTEN_DEEP),
            lighten_deep=call.data.get(ATTR_LIGHTEN_DEEP),
            spatial=call.data.get(ATTR_SPATIAL),
            expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False),
        )


    async def start_dynamic_scene(call):
        d = get_data(hass)
        preset_id = call.data.get(ATTR_SCENE_PRESET_ID)
        targets = call.data.get(ATTR_TARGETS)
        interval = call.data.get(ATTR_INTERVAL)
        if preset_id == DAYTIME_PRESET_ID:
            raise vol.Invalid("The preset 'Time of day' has no colors: save it as a scene and choose a scene per time of day.")
        if preset_id == MUSIC_PRESET_ID:
            # Colors of the cover playing in the room right now; no music, nothing happens
            preset_id = await d.music_scenes.async_adhoc_preset(
                targets, expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False))
            if preset_id is None:
                return None

        # always stop any existing actions first
        await stop_dynamic_scenes_for_targets(call)

        brightness_override = call.data.get(ATTR_BRIGHTNESS)
        transition = call.data.get(ATTR_TRANSITION, 1)
        shuffle = True

        light_entity_ids = lights_of_targets(
            hass, targets, call.data.get(ATTR_EXCLUDE), call.data.get(ATTR_KEEP_GROUPS),
            expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False),
        )
        light_entity_ids, optional_on, optional_ids = split_optional(
            hass, light_entity_ids, call.data.get(ATTR_OPTIONAL), call.data.get(ATTR_KEEP_GROUPS),
            expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False),
            targets=targets, exclude=call.data.get(ATTR_EXCLUDE),
        )
        d.optional_lights.forget_overlapping(light_entity_ids, optional_ids)
        d.music_scenes.release_lights(light_entity_ids + optional_ids)
        d.daytime.release_lights(light_entity_ids + optional_ids)
        light_entity_ids = await apply_light_power(hass, call.data.get(ATTR_LIGHT_POWER), light_entity_ids)
        light_brightness = call.data.get(ATTR_LIGHT_BRIGHTNESS)
        light_entity_ids, off_ids = split_off(hass, light_entity_ids, light_brightness,
                                               expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False))
        optional_on, optional_off = split_off(hass, optional_on, light_brightness,
                                             expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False))
        await turn_off_lights(hass, off_ids + optional_off, transition)
        # Lights with an effect show it once and leave the dynamic scene
        light_entity_ids = await apply_light_presets(hass, call.data.get(ATTR_LIGHT_PRESETS), light_entity_ids)
        light_entity_ids = await apply_light_effects(
            hass, call.data.get(ATTR_LIGHT_EFFECTS), light_entity_ids, transition)

        parameters = {
            "preset_id": preset_id,
            "light_entity_ids": light_entity_ids + optional_on,
            "brightness": brightness_override,
            "transition": transition,
            "shuffle": shuffle,
            ATTR_LIGHT_BRIGHTNESS: call.data.get(ATTR_LIGHT_BRIGHTNESS),
            ATTR_GRADIENT: call.data.get(ATTR_GRADIENT, True),
            ATTR_SATURATION: call.data.get(ATTR_SATURATION),
            ATTR_BRIGHTEN_DEEP: call.data.get(ATTR_BRIGHTEN_DEEP),
            ATTR_LIGHTEN_DEEP: call.data.get(ATTR_LIGHTEN_DEEP),
            ATTR_EXPAND_GROUPS: call.data.get(ATTR_EXPAND_GROUPS, False),
        }
        if _STARTED_FROM.get():
            parameters[ATTR_SAVED_SCENE_ID] = _STARTED_FROM.get()
        if call.data.get(ATTR_SPATIAL) is not None:
            # the picture moves through the room: once across in STEPS_PER_PASS color changes
            pace = interval
            if ATTR_INTERVAL_MIN in call.data or ATTR_INTERVAL_MAX in call.data:
                pace = (call.data.get(ATTR_INTERVAL_MIN, interval) + call.data.get(ATTR_INTERVAL_MAX, interval)) / 2
            parameters[ATTR_SPATIAL] = {
                **call.data[ATTR_SPATIAL], "since": time.monotonic(), "period": max(1, pace) * STEPS_PER_PASS,
            }

        range_attrs = (ATTR_INTERVAL_MIN, ATTR_INTERVAL_MAX, ATTR_TRANSITION_MIN, ATTR_TRANSITION_MAX)
        if any(attr in call.data for attr in range_attrs):
            # Every light gets its own schedule with randomized interval and transition
            parameters[ATTR_PER_LIGHT] = True
            parameters[ATTR_INTERVAL_RANGE] = _build_range(call.data, ATTR_INTERVAL_MIN, ATTR_INTERVAL_MAX, interval)
            parameters[ATTR_TRANSITION_RANGE] = _build_range(call.data, ATTR_TRANSITION_MIN, ATTR_TRANSITION_MAX, transition)

        result = d.dynamic_scenes.create_new(hass, parameters, interval)
        d.optional_lights.register(
            optional_ids, light_entity_ids, preset_id, brightness_override, result["id"],
            light_brightness=call.data.get(ATTR_LIGHT_BRIGHTNESS),
            saturation=call.data.get(ATTR_SATURATION),
            brighten_deep=call.data.get(ATTR_BRIGHTEN_DEEP),
            lighten_deep=call.data.get(ATTR_LIGHTEN_DEEP),
            spatial=parameters.get(ATTR_SPATIAL),
            expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False),
        )
        return result

    async def stop_dynamic_scene(call):
        d = get_data(hass)
        scene_id = call.data.get(ATTR_DYNAMIC_SCENE_ID)

        # Stopping the color loop of a music scene stops the music scene, otherwise the next cover
        # would bring the colors back
        scene = d.dynamic_scenes.get_by_id(scene_id)
        if scene is not None:
            d.music_scenes.release_lights(scene.parameters.get("light_entity_ids", []))
            d.daytime.release_lights(scene.parameters.get("light_entity_ids", []))
        d.dynamic_scenes.delete_by_id(scene_id)

    async def stop_dynamic_scenes_for_targets(call):
        d = get_data(hass)
        targets = call.data.get(ATTR_TARGETS)

        light_entity_ids = lights_of_targets(
            hass, targets, call.data.get(ATTR_EXCLUDE), call.data.get(ATTR_KEEP_GROUPS),
            expand_groups=call.data.get(ATTR_EXPAND_GROUPS, False),
        )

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
        d.music_scenes.stop_all()
        d.daytime.stop_all()
        d.dynamic_scenes.stop_all()

    async def get_dynamic_scenes(call):
        d = get_data(hass)
        return d.dynamic_scenes.get_all_as_dict()

    async def save_scene(call):
        d = get_data(hass)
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
        if not await d.saved_scenes.async_delete_scene(scene_id):
            raise vol.Invalid(f"Saved scene '{scene_id}' not found.")

    async def activate_saved_scene(call):
        d = get_data(hass)
        scene_id = call.data.get(ATTR_DYNAMIC_SCENE_ID)
        scene = d.saved_scenes.get(scene_id)
        if scene is None:
            raise vol.Invalid(f"Saved scene '{scene_id}' not found.")

        override = call.data.get(ATTR_TARGETS)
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
            await d.daytime.async_activate(scene, override)
            started = d.daytime.started_scene(scene_id)
            if override and started:
                d.lamp_modes.remember(_target_lights(override), started)  # the lamp shows that scene
            elif started:
                d.lamp_modes.remember_room(room_cycle.area_of_scene(hass, scene), started)
            return
        if not override:
            d.lamp_modes.remember_room(room_cycle.area_of_scene(hass, scene), scene_id)
        await async_activate_scene(hass, scene, override, call.data.get(ATTR_DYNAMIC))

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
        if not override:
            entity = d.scene_entities.get(scene_id)
            if entity is not None:
                entity.mark_activated()
        await d.daytime.async_activate(scene, override, step=1 if call.data["direction"] == "next" else -1)

    hass.services.async_register(
        DOMAIN,
        SERVICE_APPLY_PRESET,
        apply_preset_service,
        schema=APPLY_PRESET_SCHEMA,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_DYNAMIC_SCENES,
        get_dynamic_scenes,
        supports_response=SupportsResponse.ONLY
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_START_DYNAMIC_SCENE,
        start_dynamic_scene,
        schema=START_DYNAMIC_SCENE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_STOP_DYNAMIC_SCENE,
        stop_dynamic_scene,
        schema=STOP_DYNAMIC_SCENE_SCHEMA
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_STOP_DYNAMIC_SCENES_FOR_TARGETS,
        stop_dynamic_scenes_for_targets,
        schema=STOP_DYNAMIC_SCENES_FOR_TARGETS_SCHEMA
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_STOP_ALL_DYNAMIC_SCENES,
        stop_all_dynamic_scenes,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SAVE_SCENE,
        save_scene,
        schema=SAVE_SCENE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_PRESETS,
        get_presets,
        supports_response=SupportsResponse.ONLY,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_PRESET_ID,
        get_preset_id,
        schema=vol.Schema({vol.Required(ATTR_NAME): vol.All(cv.string, str.strip, vol.Length(min=1))}),
        supports_response=SupportsResponse.ONLY,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_DELETE_SAVED_SCENE,
        delete_saved_scene,
        schema=SAVED_SCENE_ID_SCHEMA
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_ACTIVATE_SAVED_SCENE,
        activate_saved_scene,
        schema=ACTIVATE_SAVED_SCENE_SCHEMA
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_STEP_ROOM_SCENE,
        step_room_scene,
        schema=STEP_ROOM_SCENE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_STEP_TIME_OF_DAY_SCENE,
        step_time_of_day_scene,
        schema=STEP_TIME_OF_DAY_SCENE_SCHEMA,
    )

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


    return True

async def async_setup_entry(hass: HomeAssistant, entry: SceneStudioConfigEntry) -> bool:
    await async_ensure_directories(hass)
    await async_reload_preset_data(hass)

    saved_scenes = SavedSceneStore(hass)
    await saved_scenes.async_load()
    dynamic_scenes = DynamicSceneManager()
    optional_lights = OptionalLights(hass, dynamic_scenes)
    music_scenes = MusicScenes(hass, saved_scenes, dynamic_scenes)
    gradients = GradientLights(hass, entry)
    soft_fade = SoftFade(hass)
    await soft_fade.async_load()
    room_plans = RoomPlans(hass)
    await room_plans.async_load()

    async def activate(scene, targets, transition):
        return await async_activate_scene(hass, scene, targets, None, transition)

    daytime = Daytime(hass, saved_scenes, activate)
    await daytime.async_load()
    music_scenes.also_release = daytime.release_lights
    entry.runtime_data = SceneStudioData(
        saved_scenes=saved_scenes,
        dynamic_scenes=dynamic_scenes,
        optional_lights=optional_lights,
        music_scenes=music_scenes,
        gradient=gradients,
        daytime=daytime,
        soft_fade=soft_fade,
        lamp_modes=room_cycle.LampModes(hass),
        room_plans=room_plans,
    )
    # stopped in reverse order on unload
    entry.async_on_unload(dynamic_scenes.stop_all)
    entry.async_on_unload(optional_lights.async_shutdown)
    entry.async_on_unload(music_scenes.async_shutdown)
    entry.async_on_unload(daytime.async_shutdown)
    entry.async_on_unload(soft_fade.async_shutdown)

    await async_setup_view(hass)
    async_setup_websocket_api(hass, dynamic_scenes, saved_scenes)

    # Finds gradient lamps once MQTT is up; scenes work without it
    entry.async_create_background_task(hass, gradients.async_start(), "scene_studio_gradient_lights")
    entry.async_on_unload(gradients.async_stop)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True

async def async_unload_entry(hass: HomeAssistant, entry: SceneStudioConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        # the panel is registered again by async_setup_entry (reload of the integration)
        await async_remove_view(hass)
    return unloaded

async def async_remove_entry(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:

    await async_remove_view(hass)
