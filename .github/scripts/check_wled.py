"""Checks that a WLED source tree still has what wled_gradient.py relies on (experimental option
wled_gradients): the effect and palette numbers and names, and the JSON keys it sends.

Usage: python check_wled.py <path to a WLED checkout>
The expected values are read from custom_components/scene_studio/wled_gradient.py itself, so this
script never needs to change when the module does. Exits 1 with a message per problem.
"""

import ast
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
MODULE = ROOT / "custom_components" / "scene_studio" / "wled_gradient.py"
# keys of /json/state that wled_gradient.py sends: top level (read from "root") and per segment ("elem")
STATE_KEYS = ["on", "bri", "tt", "seg"]
SEGMENT_KEYS = ["id", "on", "bri", "col", "fx", "pal", "sx", "ix", "c1", "o1", "o2"]


def constants() -> dict:
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                values[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    return values


def read(wled: pathlib.Path, name: str) -> str:
    return (wled / "wled00" / name).read_text(encoding="utf-8", errors="replace")


def effect_name(fx_cpp: str, mode: str) -> str | None:
    match = re.search(r"_data_%s\[\]\s*PROGMEM\s*=\s*\"([^\"@;]*)" % re.escape(mode), fx_cpp)
    return match.group(1) if match else None


def main(wled: pathlib.Path) -> int:
    c = constants()
    problems = []
    fx_h, fx_cpp = read(wled, "FX.h"), read(wled, "FX.cpp")

    # effect "Palette": number and name
    modes = dict(re.findall(r"#define\s+(FX_MODE_\w+)\s+(\d+)", fx_h))
    palette_mode = next((m for m, n in modes.items() if int(n) == c["FX_PALETTE"]), None)
    name = effect_name(fx_cpp, palette_mode) if palette_mode else None
    if name != c["FX_PALETTE_NAME"]:
        problems.append(f"effect {c['FX_PALETTE']} is {name!r} ({palette_mode}), expected {c['FX_PALETTE_NAME']!r}")

    # effect 0 "Solid"
    solid_mode = next((m for m, n in modes.items() if int(n) == 0), None)
    name = effect_name(fx_cpp, solid_mode) if solid_mode else None
    if name != c["FX_SOLID"]:
        problems.append(f"effect 0 is {name!r} ({solid_mode}), expected {c['FX_SOLID']!r}")

    # palette "* Color Gradient": its place in the palette names
    sources = "".join(p.read_text(encoding="utf-8", errors="replace") for p in (wled / "wled00").glob("*.cpp"))
    match = re.search(r"JSON_palette_names\[\]\s*PROGMEM\s*=\s*R\"=====\((.*?)\)=====\"", sources, re.S)
    if not match:
        problems.append("palette names (JSON_palette_names) not found")
    else:
        names = json.loads(match.group(1))
        found = names[c["PAL_COLOR_GRADIENT"]] if len(names) > c["PAL_COLOR_GRADIENT"] else None
        if found != c["PAL_COLOR_GRADIENT_NAME"]:
            problems.append(f"palette {c['PAL_COLOR_GRADIENT']} is {found!r}, expected {c['PAL_COLOR_GRADIENT_NAME']!r}")

    # JSON keys the state API reads (an assignment like root["on"] = ... is the answer, not a read)
    json_cpp = read(wled, "json.cpp")
    for var, keys in (("root", STATE_KEYS), ("elem", SEGMENT_KEYS)):
        for key in keys:
            if not re.search(r"\b%s\[(F\()?\"%s\"\)?\](?!\s*=[^=])" % (var, re.escape(key)), json_cpp):
                problems.append(f"json.cpp does not read {var}[{key!r}] any more")

    for problem in problems:
        print(f"::error::WLED: {problem}")
    if not problems:
        print(f"WLED ok: effect {c['FX_PALETTE']} {c['FX_PALETTE_NAME']!r}, effect 0 {c['FX_SOLID']!r}, "
              f"palette {c['PAL_COLOR_GRADIENT']} {c['PAL_COLOR_GRADIENT_NAME']!r}, JSON keys "
              f"{', '.join(STATE_KEYS)} / seg: {', '.join(SEGMENT_KEYS)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(pathlib.Path(sys.argv[1])))
