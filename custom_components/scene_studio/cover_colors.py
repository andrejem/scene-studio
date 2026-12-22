# Added by andrejem (2026): the colors of an album cover for the lights (blocking, Pillow).

from __future__ import annotations

import colorsys
import math

from homeassistant.util import color as color_util

from .pictures import open_rgb
from .util import pixels_of

MAX_COLORS = 5
# lowest saturation of a cover color on the lights
VIVID_MIN = 0.8
# a cover without colors (3.6): white light
WHITE = (0.3227, 0.329)


def _cover_hsv(data: bytes, max_colors: int, focus: int) -> tuple[list[tuple[float, float]] | None, dict | None]:
    """The colors of a cover as (hue, saturation for the light), most important first (None if it has
    no usable color), and what else is known about it: ``light`` (average brightness), ``white``
    (part of the picture that is white), ``top`` (part with the first color), ``top_sat``.

    ``focus`` decides what "important" means: 100 = vivid (colorful pixels weighted by saturation x
    value, so small but vivid accents count and pale colors are ignored), 0 = area (every pixel counts
    the same, pale areas such as a light sky included). Values in between mix both.
    """
    f = min(100, max(0, focus)) / 100
    min_sat = 0.06 + 0.19 * f  # 0.25 for vivid: black, white, grey are nothing a lamp can show nicely
    image = open_rgb(data, 96)
    image.thumbnail((96, 96))
    pixels = pixels_of(image)
    bins = 24
    weight = [0.0] * bins
    hue_x = [0.0] * bins
    hue_y = [0.0] * bins
    sat_sum = [0.0] * bins
    count = [0] * bins
    colorful = white = 0
    light = 0.0
    for r, g, b in pixels:
        hue, sat, val = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        light += val
        if sat < 0.06 and val > 0.8:
            white += 1
        if sat < min_sat or val < 0.25:
            continue
        colorful += 1
        count[int(hue * bins) % bins] += 1
        w = sat * val if f == 1 else (sat * val) ** f
        k = int(hue * bins) % bins
        weight[k] += w
        hue_x[k] += w * math.cos(2 * math.pi * hue)
        hue_y[k] += w * math.sin(2 * math.pi * hue)
        sat_sum[k] += w * sat
    if not pixels:
        return None, None
    stats = {"light": light / len(pixels), "white": white / len(pixels), "top": 0.0, "top_sat": 0.0}
    if colorful / len(pixels) < 0.03:
        return None, stats

    order = sorted(range(bins), key=lambda k: -weight[k])
    top = weight[order[0]]
    picked = []
    for k in order:
        if weight[k] < top * 0.03 or len(picked) >= max_colors:
            break
        if any(min(abs(k - p), bins - abs(k - p)) < 2 for p in picked):
            continue  # too close to a color we already have
        picked.append(k)

    # lamps look washed out with the cover's own saturation (often 40-60 %): keep the hue, but use a
    # vivid 80-100 % for the light. Towards "area" the main color stays closer to the cover (from
    # 35 %), so a light blue sky stays light blue; the other colors are accents and stay vivid.
    hsv = []
    for k in picked:
        hue = (math.atan2(hue_y[k], hue_x[k]) / (2 * math.pi)) % 1
        cover_sat = sat_sum[k] / weight[k]
        vivid_min = VIVID_MIN if hsv else 0.35 + (VIVID_MIN - 0.35) * f
        sat = vivid_min + (1.0 - vivid_min) * min(1.0, max(0.0, (cover_sat - 0.25) / 0.6))
        hsv.append((hue, sat))
    stats["top"] = count[picked[0]] / len(pixels)
    stats["top_sat"] = sat_sum[picked[0]] / weight[picked[0]]
    return hsv, stats


def _xy(hsv: list[tuple[float, float]]) -> list[tuple[float, float]]:
    colors = []
    for hue, sat in hsv:
        r, g, b = colorsys.hsv_to_rgb(hue % 1, sat, 1.0)
        x, y = color_util.color_RGB_to_xy(round(r * 255), round(g * 255), round(b * 255))
        colors.append((round(x, 4), round(y, 4)))
    return colors


def extract_cover_palette(data: bytes, focus: int = 100, max_colors: int = MAX_COLORS) -> dict | None:
    """Colors of a cover as xy: ``colors`` (all, most important first), ``main`` (the most important
    color with two close variants, for main lights) and ``accent`` (the other colors, for accent
    lights). None only for an empty picture.

    Covers with only one or two colors get close variants, so a dynamic scene still has something to
    change between; a cover with a single color gets accents a bit further away from it.

    A cover without colors gives white, with ``neutral`` = "white" (bright cover) or "dark" (dark
    cover, the lights are dimmed then). A cover that is mostly white with some color gives white as
    main color and the colors as accents, the more the focus is on areas (never for vivid).
    """
    hsv, stats = _cover_hsv(data, max_colors, focus)
    if stats is None:
        return None
    if not hsv:
        neutral = "white" if stats["light"] >= 0.5 else "dark"
        return {"colors": [WHITE], "main": [WHITE], "accent": [WHITE], "neutral": neutral}
    f = min(100, max(0, focus)) / 100
    if f < 1 and stats["white"] * (1 - f) > stats["top"]:
        # white fills more of the cover than its first color: white is the main color
        sat = VIVID_MIN + (1.0 - VIVID_MIN) * min(1.0, max(0.0, (stats["top_sat"] - 0.25) / 0.6))
        accent = _xy([(hsv[0][0], sat)] + hsv[1:])
        return {"colors": [WHITE] + accent, "main": [WHITE], "accent": accent, "neutral": None}
    floor = 0.35 + (VIVID_MIN - 0.35) * f
    hue, sat = hsv[0]
    main = [(hue, sat), (hue + 0.03, sat), (hue - 0.03, max(floor, sat * 0.9))]
    accent = hsv[1:] or [(hue + 0.09, max(VIVID_MIN, sat)), (hue - 0.09, max(VIVID_MIN, sat))]
    colors = list(hsv)
    if len(colors) < 3:
        for i, (h, s) in enumerate(list(colors)):
            low = floor if i == 0 else VIVID_MIN
            colors.append(((h + 0.035) % 1, s))
            colors.append(((h - 0.035) % 1, max(low, s * 0.9)))
    return {"colors": _xy(colors[: max(max_colors, 3)]), "main": _xy(main), "accent": _xy(accent), "neutral": None}


def extract_cover_colors(data: bytes, max_colors: int = MAX_COLORS) -> list[tuple[float, float]] | None:
    """Dominant, colorful colors of a cover as xy (vivid colors first); white for a cover without colors."""
    palette = extract_cover_palette(data, 100, max_colors)
    return palette["colors"] if palette else None
