"""Gradients on WLED strips (experimental option wled_gradients, #37). Added by firepinn (2026).

A WLED segment has three color slots; effect 65 "Palette" with palette 4 "* Color Gradient" blends
them along the segment. The light entity of the WLED integration sets only the first slot, so the
gradient goes to the JSON API of the device, at the host of its WLED config entry, through Home
Assistant's aiohttp session. If Home Assistant's WLED integration ever exposes the other color slots,
this module can go and the colors can be sent through the light entity instead.
"""

import asyncio
import logging
from itertools import combinations

import aiohttp
from yarl import URL

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.color import color_xy_to_RGB

from .wled import UNUSABLE, WLED_PLATFORM

_LOGGER = logging.getLogger(__name__)

MAX_COLORS = 3
FX_SOLID = "Solid"  # effect name of WLED effect 0, set through the light entity
FX_PALETTE = 65
FX_PALETTE_NAME = "Palette"  # its name in the effect list of the light entity
PAL_COLOR_GRADIENT = 4
PAL_COLOR_GRADIENT_NAME = "* Color Gradient"  # its name in WLED (checked weekly in CI, check_wled.py)
# Palette effect sliders (tested with WLED 16.0.1): ix 128 would show the palette exactly once, but
# the effect wraps it (index 240-255 blends from the last color back to the first, so the strip would
# end in its first color again); 120 maps the strip to index 0-239. c1 is the rotation: 128 turns the
# palette by 90 degrees, which shows one color on a 1D strip, 0 keeps it along the strip.
PALETTE_SIZE = 120
TIMEOUT = 5
# option of the WLED integration: keep the main light entity of a device with one segment
WLED_KEEP_MAIN_LIGHT = "keep_master_light"


def segment_of(hass: HomeAssistant, light_entity_id: str) -> tuple[str, int, bool] | None:
    """(host, segment id, has main light) of a WLED segment light; None for other lights.

    The WLED integration gives segment lights the unique id <mac>_<segment>; the main light of a
    device (brightness only) has the unique id <mac>. Without a main light, the brightness of the
    segment light is the brightness of the whole device. None when the light is unavailable (it gets
    no gradient, so a scene does not wait for the timeout) or the WLED config entry is not loaded (its
    host may be stale then).
    """
    registry = er.async_get(hass)
    entry = registry.async_get(light_entity_id)
    if entry is None or entry.platform != WLED_PLATFORM or entry.domain != "light" or not entry.config_entry_id:
        return None
    mac, _, segment = str(entry.unique_id).rpartition("_")
    if not mac or not segment.isdigit():
        return None
    state = hass.states.get(light_entity_id)
    if state is None or state.state in UNUSABLE:
        return None
    config_entry = hass.config_entries.async_get_entry(entry.config_entry_id)
    if config_entry is None or config_entry.state is not ConfigEntryState.LOADED:
        return None
    host = config_entry.data.get(CONF_HOST)
    if not host:
        return None
    return host, int(segment), _has_main_light(hass, registry, config_entry, mac)


def _has_main_light(hass: HomeAssistant, registry, config_entry, mac: str) -> bool:
    """Whether the device has a main light, as the WLED integration decides it.

    The main light entity is available exactly when the device has one (more than one segment, or
    the WLED option "keep main light"). If it has no state (disabled), the same rule is applied to the
    segment lights; segments the device no longer has keep their entities, unavailable, and do not count.
    """
    entities = er.async_entries_for_config_entry(registry, config_entry.entry_id)
    for other in entities:
        if other.domain == "light" and str(other.unique_id) == mac:
            if (main := hass.states.get(other.entity_id)) is not None:
                return main.state not in UNUSABLE
            break
    if config_entry.options.get(WLED_KEEP_MAIN_LIGHT, False):
        return True
    segments = [
        other for other in entities
        if other.domain == "light" and str(other.unique_id).startswith(mac + "_")
        and str(other.unique_id).rpartition("_")[2].isdigit()
        # a disabled segment has no state but still is a segment of the device
        and ((state := hass.states.get(other.entity_id)) is None and other.disabled_by is not None
             or state is not None and state.state not in UNUSABLE)
    ]
    return len(segments) > 1


def segment_colors(colors, ordered: bool = False) -> list:
    """Up to three colors for a WLED segment, in the order along the strip.

    colors start with the color the lamp would get (gradient.gradient_colors), so like on other
    gradient lamps the strip starts with it and changes with every step of a dynamic scene. With more
    than three, the other two are the ones that differ most from it and from each other, the most
    different one next to it. ordered (a strip placed on the room canvas): first, middle and last color
    along the strip. Repeated colors count once (presets often end with their first color again).
    """
    colors = list(dict.fromkeys(tuple(c) for c in colors))
    if len(colors) <= MAX_COLORS:
        return colors
    if ordered:
        return [colors[0], colors[(len(colors) - 1) // 2], colors[-1]]

    def distance(a, b):
        return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5

    first = colors[0]
    pair = max(
        combinations(colors[1:], 2),
        key=lambda p: min(distance(first, p[0]), distance(first, p[1]), distance(p[0], p[1])),
    )
    return [first, *sorted(pair, key=lambda c: -distance(first, c))]


def color_slots(rgb_colors) -> list:
    """The three color slots of a segment for these colors, the first color at the start of the strip.

    Palette "* Color Gradient" is built from all three slots, the third at the start of the strip and
    the first at the end, so the colors go in reversed. Two colors get their blend in the middle slot:
    with only two slots sent, the third would keep the color of an earlier scene.
    """
    rgb_colors = [list(c) for c in rgb_colors]
    if len(rgb_colors) == 2:
        first, last = rgb_colors
        rgb_colors = [first, [round((a + b) / 2) for a, b in zip(first, last)], last]
    return rgb_colors[::-1]


class WledGradients:
    """Sends gradients to WLED segments over the JSON API of the device."""

    def __init__(self, hass: HomeAssistant):
        self.hass = hass
        self._failing: set[str] = set()  # hosts whose last request failed: logged once, not every cycle
        # one request per device at a time: WLED handles JSON requests one after another (one JSON
        # buffer), parallel ones only wait in its queue and use its memory
        self._locks: dict[str, asyncio.Lock] = {}
        self._failed_at: dict[str, float] = {}  # host -> when a request to it failed last

    async def async_apply(self, entity_id: str, segment, colors, brightness, transition, ordered=False) -> bool:
        """Show the colors as a gradient on the segment. False if it was not sent: then the light
        entity has to do it (one color, brightness 0, WLED not reachable)."""
        host, segment_id, has_main_light = segment
        colors = segment_colors(colors, ordered)
        if len(colors) < 2 or brightness == 0:
            return False
        seg = {
            "id": segment_id, "on": True,
            "col": color_slots(color_xy_to_RGB(float(x), float(y)) for x, y in colors),
            # set every time: a segment keeps the slider values of earlier effects
            "fx": FX_PALETTE, "pal": PAL_COLOR_GRADIENT, "sx": 0, "ix": PALETTE_SIZE, "c1": 0, "o1": False, "o2": False,
        }
        payload = {"seg": [seg]}
        if not has_main_light:
            # like the WLED integration: without a main light the segment light switches the device on
            # and its brightness is the brightness of the device, the segment is at full
            payload["on"] = True
        if brightness is not None:
            if has_main_light:
                seg["bri"] = int(brightness)
            else:
                payload["bri"] = int(brightness)
                seg["bri"] = 255
        if transition is not None:
            payload["tt"] = round(float(transition) * 10)  # tenths of a second, only for this change
        started = asyncio.get_running_loop().time()
        try:
            url = URL.build(scheme="http", host=host, path="/json/state")
            session = async_get_clientsession(self.hass)
            async with self._locks.setdefault(host, asyncio.Lock()):
                if self._failed_at.get(host, float("-inf")) >= started:
                    return False  # failed while this one waited: the other segments do not wait again
                async with asyncio.timeout(TIMEOUT), session.post(url, json=payload) as response:
                    response.raise_for_status()
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            self._failed_at[host] = asyncio.get_running_loop().time()
            log = _LOGGER.debug if host in self._failing else _LOGGER.warning
            log("Gradient for %s could not be sent to WLED at %s, it gets one color: %s", entity_id, host, err)
            self._failing.add(host)
            return False
        if host in self._failing:
            self._failing.discard(host)
            _LOGGER.info("WLED at %s takes gradients again", host)
        return True
