# Added by andrejem (2026): what the services accept (split from __init__.py in 4.8.1).
# Modified by cmgrayb (2026): opt-in expansion of grouped lights.
# Modified by bxjrke (2026): opt-in power actions for on/off-only lights at scene start.
# A new field also belongs in services.yaml, translations/en.json and docs/Services.md.

import voluptuous as vol

import homeassistant.helpers.config_validation as cv

from .const import *
from .cover_rules import GROUPS as COLOR_GROUPS
from .music_scenes import AUTO_START_NEVER, AUTO_START_OPTIONS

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

PRESET_NAME_SCHEMA = vol.Schema({vol.Required(ATTR_NAME): vol.All(cv.string, str.strip, vol.Length(min=1))})
