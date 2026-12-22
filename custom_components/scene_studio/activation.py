# Added by andrejem (2026): starting a saved scene, for the services and for time of day scenes
# (split from __init__.py in 4.8.1).

import contextvars

from .const import *
from .data import get_data
from .file_utils import RUNTIME_PRESETS
from .music_scenes import is_music_scene, runtime_preset_id
from .saved_scenes import build_service_call
from .util import lights_of_targets, resolve_entity_ids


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
STARTED_FROM = contextvars.ContextVar("scene_studio_started_from", default=None)
ATTR_SAVED_SCENE_ID = "saved_scene_id"


async def async_activate_scene(hass, scene, override=None, dynamic=None, transition=None, context=None):
    """Start a saved scene (not a time of day scene) and return the lights it was put on."""
    d = get_data(hass)
    scene_id = scene["id"]
    if is_music_scene(scene) and not override:
        await d.music_scenes.async_activate(scene, context)
        return lights_of_targets(hass, scene.get(ATTR_TARGETS) or {}, scene.get(ATTR_EXCLUDE),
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
        lights = lights_of_targets(hass, override, expand_groups=scene.get(ATTR_EXPAND_GROUPS, False))
        # These lights leave running dynamic scenes, the other lights of those scenes keep going
        _detach_from_dynamic_scenes(hass, lights)
    else:
        lights = lights_of_targets(hass, scene.get(ATTR_TARGETS) or {}, scene.get(ATTR_EXCLUDE),
                            scene.get(ATTR_KEEP_GROUPS), expand_groups=scene.get(ATTR_EXPAND_GROUPS, False))
        if service == SERVICE_APPLY_PRESET:
            # A running dynamic scene on these lights would immediately override the static one. Only
            # the lights of the scene: a dynamic scene on lights it leaves out keeps going
            await hass.services.async_call(
                DOMAIN, SERVICE_STOP_DYNAMIC_SCENES_FOR_TARGETS,
                {ATTR_TARGETS: {"entity_id": lights}}, blocking=True, context=context,
            )
    token = STARTED_FROM.set(None if override else scene_id)
    try:
        await hass.services.async_call(DOMAIN, service, service_data, blocking=True, context=context)
    finally:
        STARTED_FROM.reset(token)
    return lights
