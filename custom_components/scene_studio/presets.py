# Modified by cmgrayb (2026): apply per-light settings to expanded group members.
# Modified by andrejem (2026): optional brightness per light (light_brightness), runtime presets,
# gradient lamps get the preset colors as gradient (gradient.py), main and accent lights of music
# scenes take their colors from their own part of the preset (roles, pools), soft fade (3.8) for
# lights that jump to a new color instead of fading (soft_fade.py), options for deep colors (3.9, deep_color).
# Modified by bxjrke (2026): explicit power actions for on/off-only lights.
# Modified by firepinn (2026): a gradient that could not be sent falls back to the normal one-color call,
# a running soft fade ends before a gradient is sent; gradient lamps can ask for an effect with one color
# (WLED segments: Solid, gradient.py).

import voluptuous as vol
import asyncio
import logging
from homeassistant.components.light import ATTR_SUPPORTED_COLOR_MODES, ColorMode
from .file_utils import PRESET_DATA, RUNTIME_PRESETS
from .color_management import *
from .color_temperature import find_closest_ct_match
from .util import light_brightness_for, resolve_entity_ids
from .const import DOMAIN
from .gradient import gradient_colors
from .data import find_data

_LOGGER = logging.getLogger(__name__)


def is_onoff_light(state):
    """Whether a light advertises on/off as its only supported color mode."""
    modes = state.attributes.get(ATTR_SUPPORTED_COLOR_MODES) if state else None
    return bool(modes) and set(modes) == {ColorMode.ONOFF}


async def apply_light_power(hass, light_power, light_entity_ids):
    """Apply explicit on/off actions once and return the lights still to process."""
    if not light_power:
        return light_entity_ids
    remaining = []
    actions = {"on": [], "off": []}
    for entity_id in light_entity_ids:
        action = light_power.get(entity_id)
        if action and is_onoff_light(hass.states.get(entity_id)):
            actions[action].append(entity_id)
        else:
            remaining.append(entity_id)
    for action, entity_ids in actions.items():
        if entity_ids:
            await hass.services.async_call(
                "light", f"turn_{action}", {"entity_id": entity_ids}, blocking=False,
            )
    return remaining


def _role_for(hass, entity_id, roles, *, expand_groups=False):
    """Role of a light in a music scene (main / accent): its own or the one of a group it is part of."""
    role = roles.get(entity_id)
    if role is None:
        for key, value in roles.items():
            if key != entity_id and entity_id in resolve_entity_ids(hass, key, expand_groups=expand_groups):
                return value
    return role


async def apply_preset(
    hass,
    preset_id,
    light_entity_ids,
    transition,
    shuffle,
    smart_shuffle,
    brightness_override=None,
    light_brightness=None,
    gradient=True,
    saturation=None,
    brighten_deep=None,
    lighten_deep=None,
    spatial=None,
    expand_groups=False,
):
    preset_data = RUNTIME_PRESETS.get(preset_id)
    for preset in [] if preset_data else PRESET_DATA.get("presets", []):
        if preset.get("id") == preset_id:
            preset_data = preset
            break

    if not preset_data:
        raise vol.Invalid(f"Preset '{preset_id}' not found.")

    brightness = brightness_override if brightness_override else preset_data.get("bri", 255)
    # music scenes (3.6): a dark cover without colors gives white light at a part of the brightness;
    # the next cover is applied without it, so the lights get brighter again
    dim = preset_data.get("dim")

    preset_colors = [(light["x"], light["y"]) for light in preset_data["lights"]]
    # color intensity of the scene (Scene Studio 3.5): applied on top of the preset, also for music colors
    preset_colors = adjust_saturation(preset_colors, saturation)

    randomized_colors = None
    if shuffle:
        randomized_colors = get_randomized_colors(preset_colors, len(light_entity_ids))
        random.shuffle(light_entity_ids) # While this _should_ be redundant, the result somehow feels better with it in place

    # Music scenes (3.6): lights with a role use only the main or the accent colors of the cover.
    # Presets without roles (everything else) are not affected.
    roles = preset_data.get("roles") or {}
    pools = {
        role: adjust_saturation([tuple(c) for c in colors], saturation)
        for role, colors in (preset_data.get("pools") or {}).items() if role in ("main", "accent") and colors
    } if roles else {}
    role_index = {}

    # Room canvas (4.0): lights with a place on a room plan get the color the picture has there.
    # Without "spatial" or without places nothing changes.
    placed = {}
    runtime = find_data(hass)
    if spatial and (len(preset_colors) > 1 or spatial.get("colors") == "picture") and runtime is not None:
        own = {}
        for entity_id in light_entity_ids if pools else ():
            pool = pools.get(_role_for(hass, entity_id, roles, expand_groups=expand_groups))
            if pool:
                own[entity_id] = pool
        options = {"expand_groups": True} if expand_groups else {}
        placed = await runtime.room_plans.async_assign(preset_data, light_entity_ids, preset_colors, spatial, own, **options)
        for item in placed.values():
            if item.get("picture"):
                # colors of the picture itself (4.7): color intensity applies to them like to the preset
                item["color"] = adjust_saturation([item["color"]], saturation)[0]
                if item.get("strip"):
                    item["strip"] = adjust_saturation(item["strip"], saturation)

    tasks = []

    for index, entity_id in enumerate(light_entity_ids):
        light_params = {
            "brightness": light_brightness_for(
                hass, entity_id, light_brightness, brightness, expand_groups=expand_groups),
            "transition": transition,
            "entity_id": entity_id,
        }
        if dim and light_params["brightness"]:
            light_params["brightness"] = max(1, round(light_params["brightness"] * dim))
        hass_state = hass.states.get(entity_id)
        if not hass_state:
            continue

        role = _role_for(hass, entity_id, roles, expand_groups=expand_groups) if pools else None
        pool = pools.get(role)
        if entity_id in placed:
            next_color = placed[entity_id]["color"]
        elif pool:
            current_color = hass_state.attributes.get("xy_color", None)
            if shuffle and smart_shuffle and current_color is not None:
                next_color = get_next_smart_random_color(current_color, pool)
            elif shuffle:
                next_color = get_random_color(pool)
            else:
                next_color = get_next_color(role_index.get(role, 0), pool)
            role_index[role] = role_index.get(role, 0) + 1
        elif shuffle:
            current_color = hass_state.attributes.get("xy_color", None)

            if current_color is not None and smart_shuffle:
                next_color = get_next_smart_random_color(current_color, preset_colors)
            elif randomized_colors is not None and index < len(randomized_colors):
                next_color = randomized_colors[index]
            else:
                next_color = get_random_color(preset_colors)
        else:
            next_color = get_next_color(index, preset_colors)

        supported_color_modes = hass_state.attributes.get(ATTR_SUPPORTED_COLOR_MODES) or ()
        # rgbww (e.g. WiZ): without it such lights only got a white tone instead of the color
        color_support = any(mode in supported_color_modes for mode in ["xy", "hs", "rgb", "rgbw", "rgbww"])
        temp_support = "color_temp" in supported_color_modes
        brightness_support = "brightness" in supported_color_modes

        gradients = runtime.gradient if gradient and runtime is not None else None
        if color_support and gradients is not None and len(preset_colors) > 1 and gradients.is_gradient(entity_id):
            # A gradient lamp shows all colors of the preset, starting with the one it would get
            strip = placed.get(entity_id, {}).get("strip")
            tasks.append(_gradient_or_one_color(
                hass, gradients, strip or gradient_colors(preset_colors, next_color), bool(strip),
                light_params, next_color, brighten_deep, lighten_deep,
            ))
            continue

        effect = None
        if color_support:
            # deep colors (3.9): more brightness and/or some white for colors that give little light
            light_params["xy_color"], light_params["brightness"] = deep_color(
                next_color, light_params["brightness"], brighten_deep, lighten_deep,
            )
            # a gradient lamp that shows one color may need another effect (WLED: Solid), also with
            # gradient: false, so the gradient of an earlier scene does not stay around the new color
            effect = runtime.gradient.one_color_effect(entity_id, hass_state) if runtime is not None else None
            if effect is not None:
                light_params["effect"] = effect
        elif temp_support:
            light_params["color_temp_kelvin"] = find_closest_ct_match(next_color[0], next_color[1])
        elif brightness_support:
            pass # Nothing to add to the payload. Brightness is already part of it
        else:
            continue # Not turning on the light since it neither supports color nor color temperature and not even dimming

        soft = find_data(hass)
        # a change of effect is not faded: the steps would run on the gradient of the last scene
        if effect is None and soft is not None and soft.soft_fade.fade(light_params):
            continue  # Scene Studio fades this light itself, in steps (runs in the background)

        task = hass.services.async_call(
            "light",
            "turn_on",
            light_params,
            blocking=False,
        )
        tasks.append(task)

    await asyncio.gather(*tasks)


async def _gradient_or_one_color(hass, gradients, colors, ordered, light_params, next_color, brighten_deep, lighten_deep):
    """Send the gradient; if it could not be sent, the lamp gets its one color like any other lamp."""
    entity_id = light_params["entity_id"]
    data = find_data(hass)
    if data is not None:
        # the gradient is no light service call: a soft fade still running would paint over it
        data.soft_fade.cancel(entity_id)
    if await gradients.async_apply(entity_id, colors, light_params["brightness"], light_params["transition"], ordered):
        return
    params = dict(light_params)
    params["xy_color"], params["brightness"] = deep_color(next_color, params["brightness"], brighten_deep, lighten_deep)
    # e.g. a WLED segment and a preset whose colors are all the same: one color, so Solid
    effect = gradients.one_color_effect(entity_id, hass.states.get(entity_id))
    if effect is not None:
        params["effect"] = effect
    await hass.services.async_call("light", "turn_on", params, blocking=False)


async def apply_light_effects(hass, light_effects, light_entity_ids, transition):
    """Lights with an effect show it instead of the colors and brightness of the preset.

    Returns the lights without an effect; those get the preset as before.
    """
    if not light_effects:
        return list(light_entity_ids)
    effect_ids = [entity_id for entity_id in light_entity_ids if light_effects.get(entity_id)]
    for entity_id in effect_ids:
        await hass.services.async_call(
            "light", "turn_on",
            {"entity_id": entity_id, "effect": light_effects[entity_id], "transition": transition},
            blocking=False,
        )
    return [entity_id for entity_id in light_entity_ids if entity_id not in effect_ids]
