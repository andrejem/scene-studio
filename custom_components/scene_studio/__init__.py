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
# The services are in services.py, their schemas in schemas.py, starting a saved scene in activation.py.

import homeassistant.helpers.config_validation as cv
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from . import room_cycle
from .activation import async_activate_scene
from .const import DOMAIN
from .data import SceneStudioConfigEntry, SceneStudioData
from .daytime import Daytime
from .dynamic_scenes import DynamicSceneManager
from .file_utils import async_ensure_directories, async_reload_preset_data
from .gradient import GradientLights
from .music_scenes import MusicScenes
from .optional_lights import OptionalLights
from .saved_scenes import SavedSceneStore
from .services import async_register_services
from .soft_fade import SoftFade
from .spatial import RoomPlans
from .view import async_remove_view, async_setup_view
from .websocket_api import async_setup_websocket_api

PLATFORMS = ["scene", "sensor"]

CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)


async def async_setup(hass, config):
    async_register_services(hass)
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

    async def activate(scene, targets, transition, context):
        return await async_activate_scene(hass, scene, targets, None, transition, context)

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
