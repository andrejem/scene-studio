"""Effects and WLED presets by cover color (4.0, music scenes).

A light of a music scene can have rules: "for these cover colors show this effect (or this WLED
preset)". The colors of a cover are sorted into ten groups (eight hues, white, dark). Each light
checks the cover color it stands for: main lights the main color, accent lights the accent colors,
lights without a role the colors of the cover one after the other, so one cover can give different
effects in a room. A color without a rule shows the cover colors as before.
"""

from __future__ import annotations

from homeassistant.util import color as color_util

# hue groups: name -> (from, to) in degrees, "red" goes over 0
HUES = {
    "red": (345, 15),
    "orange": (15, 40),
    "yellow": (40, 70),
    "green": (70, 160),
    "turquoise": (160, 200),
    "blue": (200, 255),
    "purple": (255, 290),
    "pink": (290, 345),
}
WHITE, DARK = "white", "dark"
GROUPS = (*HUES, WHITE, DARK)
# below this saturation (percent) a cover color is white
WHITE_SATURATION = 15
# a color close to the border of the group it was in stays there: no flicker between two effects
# when one cover is a bit more orange than the last one
HYSTERESIS = 8


def _inside(hue: float, span: tuple[int, int]) -> bool:
    start, end = span
    return start <= hue < end if start < end else hue >= start or hue < end


def _distance(hue: float, span: tuple[int, int]) -> float:
    """Degrees from a hue to a group (0 inside it)."""
    if _inside(hue, span):
        return 0.0
    return min(min(abs(hue - edge), 360 - abs(hue - edge)) for edge in span)


def group_of(xy, neutral: str | None = None, previous: str | None = None) -> str:
    """The color group of a cover color. ``neutral`` is "dark" or "white" for a cover without
    colors, ``previous`` the group this light had with the last cover."""
    if neutral == DARK:
        return DARK
    hue, saturation = color_util.color_xy_to_hs(xy[0], xy[1])
    if neutral == WHITE or saturation < WHITE_SATURATION:
        return WHITE
    if previous in HUES and _distance(hue, HUES[previous]) <= HYSTERESIS:
        return previous
    return next(name for name, span in HUES.items() if _inside(hue, span))


def lamp_colors(lamps: list[str], roles: dict, main: list, accent: list, colors: list) -> dict:
    """The cover color each light with rules stands for, see the module text."""
    result = {}
    counts = {"accent": 0, None: 0}
    distinct = list(dict.fromkeys(tuple(c) for c in colors)) or [tuple(c) for c in main]
    for entity_id in sorted(lamps):
        role = roles.get(entity_id)
        if role == "main" and main:
            result[entity_id] = tuple(main[0])
        elif role == "accent" and accent:
            result[entity_id] = tuple(accent[counts["accent"] % len(accent)])
            counts["accent"] += 1
        else:
            result[entity_id] = distinct[counts[None] % len(distinct)]
            counts[None] += 1
    return result


def match(rules: list, group: str) -> dict | None:
    """The rule of a light for this color group."""
    for rule in rules or []:
        if group in (rule.get("colors") or []) and (rule.get("effect") or rule.get("preset")):
            return rule
    return None
