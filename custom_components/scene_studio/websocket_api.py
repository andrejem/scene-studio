# Modified by cmgrayb (2026): opt-in group expansion in target previews.
# Modified by andrejem (2026): added scene_studio/get_saved_scenes and
# scene_studio/resolve_targets (lights of a scene, for brightness per light) commands,
# commands for presets created in the panel and replaced preset images (admin only),
# import from Scene Presets, active music scenes (get_music_scenes), gradient lamps in resolve_targets;
# default brightness of built-in presets (set_preset_image bri), presets made from colors (generated),
# hiding built-in presets (set_preset_hidden), order of saved scenes (set_scene_order)
# Modified by bxjrke (2026): expose on/off-only light capability to the scene editor.

import asyncio

import voluptuous as vol
from homeassistant.components import websocket_api
import homeassistant.helpers.config_validation as cv

from .optional_lights import split_optional
from .presets import is_onoff_light
from .util import lights_of_targets
from .migrate import async_import_status, async_import_scene_presets
from .custom_presets import CustomPresetError, save_preset, delete_preset, set_hidden, set_override, reset_override
from .file_utils import PRESET_DATA, RUNTIME_PRESETS, async_reload_preset_data
from .color_management import adjust_saturation
from homeassistant.util import color as color_util
from .data import find_data
from .soft_fade import LEVELS as SOFT_FADE_LEVELS, MAX_RATE as SOFT_FADE_MAX, MIN_RATE as SOFT_FADE_MIN
from .soft_fade import SMOOTHNESS as SOFT_FADE_SMOOTHNESS
from .spatial import PlanError
from .wled import preset_list

from homeassistant.util import dt as dt_util
from .daytime import day_order, next_changes, normalize, phase_at

LIGHT_COLOR = vol.Schema({vol.Required("x"): vol.Coerce(float), vol.Required("y"): vol.Coerce(float)})

def async_setup_websocket_api(_hass, dynamic_scene_manager, saved_scene_store=None) -> None:
    @websocket_api.websocket_command(
        {
            vol.Required("type"): "scene_studio/get_dynamic_scenes",
        }
    )
    def ws_get_dynamic_scenes(
            hass, connection, msg
    ) -> None:
        connection.send_result(msg["id"], dynamic_scene_manager.get_all_as_dict())


    websocket_api.async_register_command(_hass, ws_get_dynamic_scenes)

    @websocket_api.websocket_command(
        {
            vol.Required("type"): "scene_studio/get_saved_scenes",
        }
    )
    def ws_get_saved_scenes(
            hass, connection, msg
    ) -> None:
        scenes = saved_scene_store.get_all() if saved_scene_store is not None else []
        connection.send_result(msg["id"], {"saved_scenes": scenes})

    websocket_api.async_register_command(_hass, ws_get_saved_scenes)

    @websocket_api.websocket_command({vol.Required("type"): "scene_studio/get_music_scenes"})
    @websocket_api.callback
    def ws_get_music_scenes(hass, connection, msg) -> None:
        """Active music scenes with their media player, album and current colors."""
        data = find_data(hass)
        music = data.music_scenes if data is not None else None
        connection.send_result(msg["id"], {"active": music.get_state() if music else {}})

    websocket_api.async_register_command(_hass, ws_get_music_scenes)

    def _daytime_state(daytime) -> dict:
        return {
            "phase": daytime.phase,
            "config": daytime.config,
            # every phase once (3.11: with the time windows), so each one shows when it begins next
            "next": [{"phase": phase, "at": when.isoformat()} for phase, when in daytime.changes(3 + len(daytime.config["windows"]))],
            "order": daytime.order(),
            "following": daytime.following(),
        }

    # Soft fade (3.8, 3.10): lights Scene Studio fades itself with their steps per second, and the smoothness
    @websocket_api.websocket_command({vol.Required("type"): "scene_studio/get_soft_fade"})
    @websocket_api.callback
    def ws_get_soft_fade(hass, connection, msg) -> None:
        data = find_data(hass)
        connection.send_result(msg["id"], {
            "lights": data.soft_fade.lights() if data else {},
            "smoothness": data.soft_fade.smoothness() if data else "normal",
        })

    websocket_api.async_register_command(_hass, ws_get_soft_fade)

    @websocket_api.websocket_command({
        vol.Required("type"): "scene_studio/set_soft_fade",
        vol.Required("entity_id"): cv.entity_id,
        # steps per second; "level" (coarse/normal/fine) of 3.8/3.9 still works
        vol.Exclusive("rate", "rate"): vol.Any(None, vol.All(vol.Coerce(int), vol.Range(min=SOFT_FADE_MIN, max=SOFT_FADE_MAX))),
        vol.Exclusive("level", "rate"): vol.Any(None, vol.In(list(SOFT_FADE_LEVELS))),
    })
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_soft_fade(hass, connection, msg) -> None:
        data = find_data(hass)
        if not msg["entity_id"].startswith("light."):
            connection.send_error(msg["id"], "invalid_light", "Only lights can be faded")
            return
        await data.soft_fade.async_set(msg["entity_id"], msg.get("rate", msg.get("level")))
        connection.send_result(msg["id"], {"lights": data.soft_fade.lights()})

    websocket_api.async_register_command(_hass, ws_set_soft_fade)

    @websocket_api.websocket_command({
        vol.Required("type"): "scene_studio/set_soft_fade_smoothness",
        vol.Required("smoothness"): vol.In(list(SOFT_FADE_SMOOTHNESS)),
    })
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_soft_fade_smoothness(hass, connection, msg) -> None:
        data = find_data(hass)
        await data.soft_fade.async_set_smoothness(msg["smoothness"])
        connection.send_result(msg["id"], {"smoothness": data.soft_fade.smoothness()})

    websocket_api.async_register_command(_hass, ws_set_soft_fade_smoothness)

    # Room canvas (4.0): plans of the rooms with the places of their lights
    @websocket_api.websocket_command({vol.Required("type"): "scene_studio/get_room_plans"})
    @websocket_api.callback
    def ws_get_room_plans(hass, connection, msg) -> None:
        data = find_data(hass)
        connection.send_result(msg["id"], {"plans": data.room_plans.get_all() if data else []})

    websocket_api.async_register_command(_hass, ws_get_room_plans)

    @websocket_api.websocket_command({
        vol.Required("type"): "scene_studio/preview_room_colors",
        vol.Required("preset_id"): cv.string,
        vol.Required("lights"): cv.entity_ids,
        vol.Optional("direction"): vol.Coerce(int),
        vol.Optional("saturation"): vol.Coerce(float),
        vol.Optional("colors"): vol.In(["preset", "picture"]),
    })
    @websocket_api.async_response
    async def ws_preview_room_colors(hass, connection, msg) -> None:
        """Preview for the scene editor: the color each placed light gets from the picture (as RGB)."""
        data = find_data(hass)
        preset = RUNTIME_PRESETS.get(msg["preset_id"]) or next(
            (p for p in PRESET_DATA.get("presets", []) if p.get("id") == msg["preset_id"]), None)
        colors = [(light["x"], light["y"]) for light in (preset or {}).get("lights", [])]
        colors = adjust_saturation(colors, msg.get("saturation"))
        picture = msg.get("colors") == "picture"
        if data is None or len(colors) < (1 if picture else 2):
            connection.send_result(msg["id"], {"colors": {}})
            return
        spatial = {"direction": msg.get("direction", 0), **({"colors": "picture"} if picture else {})}
        placed = await data.room_plans.async_assign(preset, msg["lights"], colors, spatial)
        for item in placed.values():
            if item.get("picture"):
                item["color"] = adjust_saturation([item["color"]], msg.get("saturation"))[0]
                if item.get("strip"):
                    item["strip"] = adjust_saturation(item["strip"], msg.get("saturation"))

        def rgb(xy):
            return list(color_util.color_xy_to_RGB(xy[0], xy[1]))

        connection.send_result(msg["id"], {"colors": {
            entity_id: {"rgb": rgb(item["color"]), "strip": [rgb(c) for c in item.get("strip") or []]}
            for entity_id, item in placed.items()
        }})

    websocket_api.async_register_command(_hass, ws_preview_room_colors)

    @websocket_api.websocket_command({
        vol.Required("type"): "scene_studio/save_room_plan",
        vol.Optional("plan_id"): cv.string,
        vol.Required("name"): cv.string,
        vol.Optional("area_id"): vol.Any(None, cv.string),
        vol.Required("lights"): {cv.entity_id: dict},
        vol.Optional("aspect"): vol.Any(None, vol.Coerce(float)),
        vol.Optional("image"): vol.Any(None, cv.string),
    })
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_save_room_plan(hass, connection, msg) -> None:
        data = find_data(hass)
        try:
            plan = await data.room_plans.async_save_plan({
                "id": msg.get("plan_id"), "name": msg["name"], "area_id": msg.get("area_id"), "lights": msg["lights"],
                "aspect": msg.get("aspect"), "image": msg.get("image"),
            })
        except (PlanError, KeyError, TypeError, ValueError) as err:
            connection.send_error(msg["id"], "invalid_plan", str(err) if isinstance(err, PlanError) else "Invalid plan")
            return
        connection.send_result(msg["id"], {"plan": plan})

    websocket_api.async_register_command(_hass, ws_save_room_plan)

    @websocket_api.websocket_command({
        vol.Required("type"): "scene_studio/delete_room_plan",
        vol.Required("plan_id"): cv.string,
    })
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_delete_room_plan(hass, connection, msg) -> None:
        data = find_data(hass)
        connection.send_result(msg["id"], {"deleted": await data.room_plans.async_delete_plan(msg["plan_id"])})

    websocket_api.async_register_command(_hass, ws_delete_room_plan)

    @websocket_api.websocket_command({vol.Required("type"): "scene_studio/get_daytime"})
    @websocket_api.callback
    def ws_get_daytime(hass, connection, msg) -> None:
        """Time of day: current phase, the limits and when the next phases begin."""
        data = find_data(hass)
        if data is None:
            connection.send_error(msg["id"], "not_ready", "Scene Studio is not set up")
            return
        connection.send_result(msg["id"], _daytime_state(data.daytime))

    websocket_api.async_register_command(_hass, ws_get_daytime)

    DAYTIME_RULE = vol.Schema({
        vol.Optional("elevation"): vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=-60, max=60))),
        vol.Optional("earliest"): vol.Any(None, cv.string),
        vol.Optional("latest"): vol.Any(None, cv.string),
    })
    # (3.11) extra time windows: an id (kept if valid), a name, evening or morning, and a limit
    DAYTIME_WINDOW = vol.Schema({
        vol.Optional("id"): vol.Any(None, cv.string),
        vol.Required("name"): cv.string,
        vol.Optional("direction"): vol.Any(None, vol.In(["evening", "morning"])),
        **DAYTIME_RULE.schema,
    })
    DAYTIME_CONFIG = vol.Schema({
        **{vol.Optional(key): DAYTIME_RULE for key in ("dusk", "night", "day")},
        vol.Optional("windows"): [DAYTIME_WINDOW],
    })

    @websocket_api.websocket_command({
        vol.Required("type"): "scene_studio/set_daytime",
        vol.Required("config"): DAYTIME_CONFIG,
    })
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_daytime(hass, connection, msg) -> None:
        """Change when dusk, night and day begin (for the whole integration)."""
        data = find_data(hass)
        if data is None:
            connection.send_error(msg["id"], "not_ready", "Scene Studio is not set up")
            return
        await data.daytime.async_set_config(msg["config"])
        connection.send_result(msg["id"], _daytime_state(data.daytime))

    websocket_api.async_register_command(_hass, ws_set_daytime)

    @websocket_api.websocket_command({
        vol.Required("type"): "scene_studio/preview_daytime",
        vol.Required("config"): DAYTIME_CONFIG,
    })
    @websocket_api.callback
    def ws_preview_daytime(hass, connection, msg) -> None:
        """What these limits would give (nothing is saved): the phase now and the next changes."""
        data = find_data(hass)
        if data is None:
            connection.send_error(msg["id"], "not_ready", "Scene Studio is not set up")
            return
        config = normalize(msg["config"])
        now = dt_util.now()
        observer = data.daytime.observer
        connection.send_result(msg["id"], {
            "phase": phase_at(observer, config, now),
            "config": config,
            "next": [{"phase": phase, "at": when.isoformat()} for phase, when in next_changes(observer, config, now, 3 + len(config["windows"]))],
            "order": day_order(observer, config, now),
        })

    websocket_api.async_register_command(_hass, ws_preview_daytime)

    @websocket_api.websocket_command(
        {
            vol.Required("type"): "scene_studio/resolve_targets",
            vol.Required("targets"): dict,
            vol.Optional("exclude"): cv.entity_ids,
            vol.Optional("keep_groups"): cv.entity_ids,
            vol.Optional("expand_groups"): cv.boolean,
            vol.Optional("optional"): cv.entity_ids,
        }
    )
    def ws_resolve_targets(
            hass, connection, msg
    ) -> None:
        """The lights a scene with these targets controls (same rules as the services)."""
        expand = msg.get("expand_groups", False)
        lights = lights_of_targets(hass, msg["targets"], msg.get("exclude"), msg.get("keep_groups"),
                                   expand_groups=expand)
        base, _on, optional_ids = split_optional(hass, lights, msg.get("optional"), msg.get("keep_groups"),
                                                 expand_groups=expand, targets=msg["targets"],
                                                 exclude=msg.get("exclude"))
        data = find_data(hass)
        gradients = data.gradient if data is not None else None
        result = []
        for entity_id in base + optional_ids:
            state = hass.states.get(entity_id)
            result.append({
                "entity_id": entity_id,
                "name": state.name if state else entity_id,
                "optional": entity_id in optional_ids,
                "power_only": is_onoff_light(state),
                "gradient": bool(gradients and gradients.is_gradient(entity_id)),
                "soft_fade": data.soft_fade.level_of(entity_id) if data is not None else None,
                "effect_list": [effect for effect in (state.attributes.get("effect_list") or []) if effect] if state else [],
                "preset_list": preset_list(hass, entity_id),
            })
        result.sort(key=lambda light: light["name"].lower())
        # Whether expand_groups would change the lights (Hue rooms, groups with hidden members):
        # the panel only offers the switch then
        other = lights_of_targets(hass, msg["targets"], msg.get("exclude"), msg.get("keep_groups"),
                                  expand_groups=not expand)
        expandable = set(other) != set(lights)
        connection.send_result(msg["id"], {"lights": result, "expandable": expandable})

    websocket_api.async_register_command(_hass, ws_resolve_targets)

    def _scenes_using(preset_id):
        scenes = saved_scene_store.get_all() if saved_scene_store is not None else []
        return [s for s in scenes if s.get("preset_id") == preset_id]

    def _refresh_scenes(preset_id):
        # scene entities show the preset image: let them pick up the new one
        if saved_scene_store is not None:
            saved_scene_store.notify_preset_changed(preset_id)

    # one change of the presets file at a time: every job reads it, changes it and writes it back
    presets_lock = asyncio.Lock()

    async def _run(hass, connection, msg, job, *args):
        async with presets_lock:
            try:
                result = await hass.async_add_executor_job(job, *args)
            except CustomPresetError as err:
                connection.send_error(msg["id"], "invalid_preset", str(err))
                return None, False
            await async_reload_preset_data(hass)
        return result, True

    @websocket_api.websocket_command(
        {
            vol.Required("type"): "scene_studio/save_custom_preset",
            vol.Optional("preset_id"): cv.string,
            vol.Required("name"): cv.string,
            vol.Optional("category_id"): cv.string,
            vol.Optional("new_category"): cv.string,
            vol.Optional("default_category_name"): cv.string,
            vol.Required("bri"): vol.All(vol.Coerce(int), vol.Range(min=1, max=255)),
            vol.Required("lights"): [LIGHT_COLOR],
            vol.Optional("image"): cv.string,
            vol.Optional("generated"): cv.boolean,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_save_custom_preset(hass, connection, msg) -> None:
        preset, ok = await _run(hass, connection, msg, save_preset, msg)
        if ok:
            _refresh_scenes(preset["id"])
            connection.send_result(msg["id"], {"preset": preset})

    websocket_api.async_register_command(_hass, ws_save_custom_preset)

    @websocket_api.websocket_command(
        {
            vol.Required("type"): "scene_studio/delete_custom_preset",
            vol.Required("preset_id"): cv.string,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_delete_custom_preset(hass, connection, msg) -> None:
        used_by = [s["name"] for s in _scenes_using(msg["preset_id"])]
        _, ok = await _run(hass, connection, msg, delete_preset, msg["preset_id"], used_by)
        if ok:
            connection.send_result(msg["id"], {})

    websocket_api.async_register_command(_hass, ws_delete_custom_preset)

    @websocket_api.websocket_command(
        {
            vol.Required("type"): "scene_studio/set_preset_image",
            vol.Required("preset_id"): cv.string,
            vol.Optional("image"): cv.string,
            vol.Optional("lights"): [LIGHT_COLOR],
            vol.Optional("bri"): vol.All(vol.Coerce(int), vol.Range(min=1, max=255)),
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_preset_image(hass, connection, msg) -> None:
        _, ok = await _run(
            hass, connection, msg, set_override, msg["preset_id"], msg.get("image"), msg.get("lights"), msg.get("bri")
        )
        if ok:
            _refresh_scenes(msg["preset_id"])
            connection.send_result(msg["id"], {})

    websocket_api.async_register_command(_hass, ws_set_preset_image)

    @websocket_api.websocket_command(
        {
            vol.Required("type"): "scene_studio/set_scene_order",
            vol.Required("scene_ids"): [cv.string],
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_scene_order(hass, connection, msg) -> None:
        await saved_scene_store.async_set_order(msg["scene_ids"])
        connection.send_result(msg["id"], {})

    websocket_api.async_register_command(_hass, ws_set_scene_order)

    @websocket_api.websocket_command(
        {
            vol.Required("type"): "scene_studio/set_preset_hidden",
            vol.Required("preset_id"): cv.string,
            vol.Required("hidden"): cv.boolean,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_set_preset_hidden(hass, connection, msg) -> None:
        _, ok = await _run(hass, connection, msg, set_hidden, msg["preset_id"], msg["hidden"])
        if ok:
            connection.send_result(msg["id"], {})

    websocket_api.async_register_command(_hass, ws_set_preset_hidden)

    @websocket_api.websocket_command(
        {
            vol.Required("type"): "scene_studio/reset_preset",
            vol.Required("preset_id"): cv.string,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_reset_preset(hass, connection, msg) -> None:
        _, ok = await _run(hass, connection, msg, reset_override, msg["preset_id"])
        if ok:
            _refresh_scenes(msg["preset_id"])
            connection.send_result(msg["id"], {})

    websocket_api.async_register_command(_hass, ws_reset_preset)

    @websocket_api.websocket_command({vol.Required("type"): "scene_studio/import_status"})
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_import_status(hass, connection, msg) -> None:
        connection.send_result(msg["id"], await async_import_status(hass, saved_scene_store))

    websocket_api.async_register_command(_hass, ws_import_status)

    @websocket_api.websocket_command(
        {
            vol.Required("type"): "scene_studio/import",
            vol.Optional("take_over_entities", default=True): bool,
            vol.Optional("overwrite", default=False): bool,
        }
    )
    @websocket_api.require_admin
    @websocket_api.async_response
    async def ws_import(hass, connection, msg) -> None:
        result = await async_import_scene_presets(
            hass, saved_scene_store, take_over_entities=msg["take_over_entities"], overwrite=msg["overwrite"]
        )
        connection.send_result(msg["id"], result)

    websocket_api.async_register_command(_hass, ws_import)
