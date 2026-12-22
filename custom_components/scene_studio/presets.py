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
import random
from homeassistant.components.light import ATTR_SUPPORTED_COLOR_MODES, ColorMode
from .file_utils import PRESET_DATA, RUNTIME_PRESETS
from .color_management import *
from .color_temperature import find_closest_ct_match
from .util import light_brightness_for, resolve_entity_ids
from .gradient import gradient_colors
from .options import LightOptions
from .data import find_data

_LOGGER = logging.getLogger(__name__)


def is_onoff_light(state):
    """Whether a light advertises on/off as its only supported color mode."""
    modes = state.attributes.get(ATTR_SUPPORTED_COLOR_MODES) if state else None
    return bool(modes) and set(modes) == {ColorMode.ONOFF}


async def apply_light_power(hass, light_power, light_entity_ids, context=None):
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
                "light", f"turn_{action}", {"entity_id": entity_ids}, blocking=False, context=context,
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


def _find_preset(preset_id):
    """A runtime preset (colors of a cover) or one of the presets of the panel."""
    preset = RUNTIME_PRESETS.get(preset_id) or next(
        (p for p in PRESET_DATA.get("presets", []) if p.get("id") == preset_id), None)
    if not preset:
        raise vol.Invalid(f"Preset '{preset_id}' not found.")
    return preset


class _Colors:
    """Which color of the preset each light gets."""

    def __init__(self, hass, preset, light_entity_ids, shuffle, smart_shuffle, options):
        self.hass = hass
        self.preset = preset
        self.shuffle = shuffle
        self.smart_shuffle = smart_shuffle
        self.options = options
        # color intensity of the scene (Scene Studio 3.5): applied on top of the preset, also for music colors
        self.colors = self._intensity([(light["x"], light["y"]) for light in preset["lights"]])
        self.randomized = get_randomized_colors(self.colors, len(light_entity_ids)) if shuffle else None
        # Music scenes (3.6): lights with a role use only the main or the accent colors of the cover.
        # Presets without roles (everything else) are not affected.
        self.roles = preset.get("roles") or {}
        self.pools = {
            role: self._intensity([tuple(c) for c in colors])
            for role, colors in (preset.get("pools") or {}).items() if role in ("main", "accent") and colors
        } if self.roles else {}
        self.role_index = {}
        self.placed = {}

    def _intensity(self, colors):
        return adjust_saturation(colors, self.options.saturation)

    def _role(self, entity_id):
        if not self.pools:
            return None
        return _role_for(self.hass, entity_id, self.roles, expand_groups=self.options.expand_groups)

    async def async_place(self, room_plans, light_entity_ids):
        """Room canvas (4.0): lights with a place on a room plan get the color the picture has there.
        Without "spatial" or without places nothing changes."""
        spatial = self.options.spatial
        if not spatial or (len(self.colors) < 2 and spatial.get("colors") != "picture"):
            return
        own = {}
        for entity_id in light_entity_ids if self.pools else ():
            if pool := self.pools.get(self._role(entity_id)):
                own[entity_id] = pool
        self.placed = await room_plans.async_assign(
            self.preset, light_entity_ids, self.colors, spatial, own, expand_groups=self.options.expand_groups)
        for item in self.placed.values():
            if item.get("picture"):
                # colors of the picture itself (4.7): color intensity applies to them like to the preset
                item["color"] = self._intensity([item["color"]])[0]
                if item.get("strip"):
                    item["strip"] = self._intensity(item["strip"])

    def strip(self, entity_id):
        """Colors along a strip placed on the room canvas."""
        return self.placed.get(entity_id, {}).get("strip")

    def color(self, index, entity_id, current_color):
        """Color of the light at this position in the list; ``current_color`` is what it shows now."""
        if entity_id in self.placed:
            return self.placed[entity_id]["color"]
        role = self._role(entity_id)
        pool = self.pools.get(role)
        smart = self.shuffle and self.smart_shuffle and current_color is not None
        if pool:
            position = self.role_index.get(role, 0)
            self.role_index[role] = position + 1
            if smart:
                return get_next_smart_random_color(current_color, pool)
            return get_random_color(pool) if self.shuffle else get_next_color(position, pool)
        if smart:
            return get_next_smart_random_color(current_color, self.colors)
        if not self.shuffle:
            return get_next_color(index, self.colors)
        return self.randomized[index] if index < len(self.randomized) else get_random_color(self.colors)


async def apply_preset(
    hass,
    preset_id,
    light_entity_ids,
    transition,
    *,
    shuffle=False,
    smart_shuffle=False,
    options=LightOptions(),
    context=None,
):
    """Put a preset on these lights once. ``context`` is the one of the service call that started it."""
    preset = _find_preset(preset_id)
    runtime = find_data(hass)
    light_entity_ids = list(light_entity_ids)
    colors = _Colors(hass, preset, light_entity_ids, shuffle, smart_shuffle, options)
    if shuffle:
        random.shuffle(light_entity_ids) # While this _should_ be redundant, the result somehow feels better with it in place
    if runtime is not None:
        await colors.async_place(runtime.room_plans, light_entity_ids)

    preset_brightness = options.brightness or preset.get("bri", 255)
    # music scenes (3.6): a dark cover without colors gives white light at a part of the brightness;
    # the next cover is applied without it, so the lights get brighter again
    dim = preset.get("dim")

    tasks = []
    for index, entity_id in enumerate(light_entity_ids):
        state = hass.states.get(entity_id)
        if not state:
            continue
        brightness = light_brightness_for(
            hass, entity_id, options.light_brightness, preset_brightness, expand_groups=options.expand_groups)
        if dim and brightness:
            brightness = max(1, round(brightness * dim))
        params = {"brightness": brightness, "transition": transition, "entity_id": entity_id}
        color = colors.color(index, entity_id, state.attributes.get("xy_color"))
        command = _light_command(hass, runtime, state, params, color, colors, options, context)
        if command is not None:
            tasks.append(command)
    await asyncio.gather(*tasks)


def _light_command(hass, runtime, state, params, color, colors, options, context):
    """What to send to one light, depending on what it can show. None: nothing (or a soft fade does it)."""
    entity_id = params["entity_id"]
    modes = state.attributes.get(ATTR_SUPPORTED_COLOR_MODES) or ()
    effect = None
    # rgbww (e.g. WiZ): without it such lights only got a white tone instead of the color
    if any(mode in modes for mode in ("xy", "hs", "rgb", "rgbw", "rgbww")):
        gradients = runtime.gradient if options.gradient and runtime is not None else None
        if gradients is not None and len(colors.colors) > 1 and gradients.is_gradient(entity_id):
            # A gradient lamp shows all colors of the preset, starting with the one it would get
            strip = colors.strip(entity_id)
            return _gradient_or_one_color(
                hass, gradients, strip or gradient_colors(colors.colors, color), bool(strip), params, color, options, context)
        # deep colors (3.9): more brightness and/or some white for colors that give little light
        params["xy_color"], params["brightness"] = deep_color(
            color, params["brightness"], options.brighten_deep, options.lighten_deep)
        # a gradient lamp that shows one color may need another effect (WLED: Solid), also with
        # gradient: false, so the gradient of an earlier scene does not stay around the new color
        effect = runtime.gradient.one_color_effect(entity_id, state) if runtime is not None else None
        if effect is not None:
            params["effect"] = effect
    elif "color_temp" in modes:
        params["color_temp_kelvin"] = find_closest_ct_match(color[0], color[1])
    elif "brightness" not in modes:
        return None  # Not turning on the light since it neither supports color nor color temperature and not even dimming

    # a change of effect is not faded: the steps would run on the gradient of the last scene
    if effect is None and runtime is not None and runtime.soft_fade.fade(params):
        return None  # Scene Studio fades this light itself, in steps (runs in the background)
    return hass.services.async_call("light", "turn_on", params, blocking=False, context=context)


async def _gradient_or_one_color(hass, gradients, colors, ordered, light_params, next_color, options, context):
    """Send the gradient; if it could not be sent, the lamp gets its one color like any other lamp."""
    entity_id = light_params["entity_id"]
    data = find_data(hass)
    if data is not None:
        # the gradient is no light service call: a soft fade still running would paint over it
        data.soft_fade.cancel(entity_id)
    if await gradients.async_apply(entity_id, colors, light_params["brightness"], light_params["transition"], ordered):
        return
    params = dict(light_params)
    params["xy_color"], params["brightness"] = deep_color(next_color, params["brightness"], options.brighten_deep, options.lighten_deep)
    # e.g. a WLED segment and a preset whose colors are all the same: one color, so Solid
    effect = gradients.one_color_effect(entity_id, hass.states.get(entity_id))
    if effect is not None:
        params["effect"] = effect
    await hass.services.async_call("light", "turn_on", params, blocking=False, context=context)


async def apply_light_effects(hass, light_effects, light_entity_ids, transition, context=None):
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
            blocking=False, context=context,
        )
    return [entity_id for entity_id in light_entity_ids if entity_id not in effect_ids]
