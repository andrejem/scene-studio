# Modified by cmgrayb (2026): opt-in group expansion setting.
# Modified by cmgrayb (2026): preset listing and name lookup actions.
# Modified by andrejem (2026): constants for per-light timing, saved scenes, room card, exclude
# the music preset and gradient lamps.
# Modified by bxjrke (2026): per-scene power actions for on/off-only lights.
# Modified by firepinn (2026): option for gradients on WLED strips.

DOMAIN = "scene_studio"
NAME = "Scene Studio"

# Option (experimental, off by default): WLED segments are gradient lamps (wled_gradient.py)
CONF_WLED_GRADIENTS = "wled_gradients"

PANEL_URL = "/scene_studio_panel.js"
ROOM_CARD_URL = "/scene_studio_room_card.js"  # added by andrejem (2026)

SERVICE_APPLY_PRESET = "apply_preset"
SERVICE_START_DYNAMIC_SCENE = "start_dynamic_scene"
SERVICE_STOP_DYNAMIC_SCENE = "stop_dynamic_scene"
SERVICE_STOP_ALL_DYNAMIC_SCENES = "stop_all_dynamic_scenes"
SERVICE_STOP_DYNAMIC_SCENES_FOR_TARGETS = "stop_dynamic_scenes_for_targets"
SERVICE_GET_DYNAMIC_SCENES = "get_dynamic_scenes"
SERVICE_GET_PRESETS = "get_presets"
SERVICE_GET_PRESET_ID = "get_preset_id"

ATTR_SCENE_PRESET_ID = "preset_id"
ATTR_TARGETS = "targets"
ATTR_BRIGHTNESS = "brightness"
ATTR_TRANSITION = "transition"
ATTR_SHUFFLE = "shuffle"
ATTR_SMART_SHUFFLE = "smart_shuffle"
ATTR_INTERVAL = "interval"

ATTR_DYNAMIC_SCENE_ID = "id"

# Added by andrejem (2026): per-light random timing
ATTR_INTERVAL_MIN = "interval_min"
ATTR_INTERVAL_MAX = "interval_max"
ATTR_TRANSITION_MIN = "transition_min"
ATTR_TRANSITION_MAX = "transition_max"
ATTR_PER_LIGHT = "per_light"
ATTR_INTERVAL_RANGE = "interval_range"
ATTR_TRANSITION_RANGE = "transition_range"

# Added by andrejem (2026): saved scenes
SERVICE_SAVE_SCENE = "save_scene"
SERVICE_DELETE_SAVED_SCENE = "delete_saved_scene"
SERVICE_ACTIVATE_SAVED_SCENE = "activate_saved_scene"
SERVICE_STEP_TIME_OF_DAY_SCENE = "step_time_of_day_scene"  # (3.11) next / previous scene of a time of day scene
SERVICE_STEP_ROOM_SCENE = "step_room_scene"  # (3.13) next / previous saved scene of a room
ATTR_NAME = "name"
ATTR_DYNAMIC = "dynamic"
ATTR_EXCLUDE = "exclude"
ATTR_KEEP_GROUPS = "keep_groups"
ATTR_EXPAND_GROUPS = "expand_groups"
ATTR_OPTIONAL = "optional"
# Brightness per light in a scene: {entity_id: percent 1-100}, overrides the scene brightness
ATTR_LIGHT_BRIGHTNESS = "light_brightness"
ATTR_LIGHT_POWER = "light_power"
ATTR_LIGHT_EFFECTS = "light_effects"
# WLED preset per light (4.0): {entity_id: preset name}, replaces color and brightness like an effect
ATTR_LIGHT_PRESETS = "light_presets"

# Added by andrejem (2026): import from Scene Presets
SERVICE_IMPORT_SCENE_PRESETS = "import_scene_presets"

# Added by andrejem (2026): built-in preset "Music" - colors from the album cover of a speaker
MUSIC_PRESET_ID = "b1c7e3d2-2f4a-4c39-9d7e-6a1f0c5e8b42"
# music scene speaker: whichever speaker is playing (instead of one entity id)
MEDIA_PLAYER_ANY = "any"

# Added by andrejem (2026): built-in preset "Time of day" - a scene that stands for another saved scene
# per phase (day, dusk, night), see daytime.py
DAYTIME_PRESET_ID = "d4a1f7c0-6b3e-4e52-8c1d-2f9a7b5e0c63"

# Added by andrejem (2026): gradient lamps show all preset colors (false = one color like any lamp)
ATTR_GRADIENT = "gradient"
# color intensity of a scene: -100 (pale, towards white) .. 0 (as the preset) .. 100 (vivid)
ATTR_SATURATION = "saturation"
# Added by andrejem (2026): deep colors (3.9) - more brightness / some white for colors that give little light
ATTR_BRIGHTEN_DEEP = "brighten_deep"
ATTR_LIGHTEN_DEEP = "lighten_deep"

# Added by andrejem (2026): room canvas (4.0) - colors by the place of the lights on a room plan,
# {"direction": 0-359} (direction a dynamic scene moves the picture in), see spatial.py
ATTR_SPATIAL = "spatial"
