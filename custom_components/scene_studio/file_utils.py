# Modified by andrejem (2026): presets are built by load_preset_data(), so presets created in the
# panel and replaced preset images (overrides) can be reloaded without a restart
# (async_reload_preset_data reads the files in the executor). Built-in presets can be hidden by the user.
# Runtime presets for music scenes (RUNTIME_PRESETS). No file access at import: the presets are loaded
# and the userdata folder is created when the config entry is set up.
# preset_summaries() and find_preset_id() answer the get_presets and get_preset_id actions.
import json
import os
import logging

_LOGGER = logging.getLogger(__name__)

BASE_PATH = os.path.dirname(os.path.realpath(__file__))
CUSTOM_DIR = os.path.join(BASE_PATH, 'userdata/custom')
custom_presets_path = os.path.join(CUSTOM_DIR, 'presets.json')


def read_custom_presets():
    """Content of userdata/custom/presets.json, None if there is none or it cannot be read."""
    if not os.path.exists(custom_presets_path):
        _LOGGER.info(f"No custom presets file found at {custom_presets_path}")
        return None
    try:
        with open(custom_presets_path, 'r', encoding='utf-8') as file:
            data = json.load(file)
        _LOGGER.info("Custom presets loaded successfully.")
        return data
    except (json.JSONDecodeError, OSError) as e:
        _LOGGER.error(f"Error loading custom presets: {e}")
        return None


def load_preset_data():
    """Built-in presets plus custom presets and categories (flagged custom) and image/color overrides."""
    with open(os.path.join(BASE_PATH, 'presets.json'), 'r', encoding='utf-8') as file:
        data = json.load(file)

    custom = read_custom_presets()
    if custom is not None:
        overrides = custom.get("overrides") or {}
        if overrides:
            for preset in data.get("presets", []):
                override = overrides.get(preset.get("id"))
                if not override:
                    continue
                if override.get("img"):
                    preset["original_img"] = preset.get("img")
                    preset["img"] = override["img"]
                if override.get("lights"):
                    preset["lights"] = override["lights"]
                if override.get("bri"):
                    preset["original_bri"] = preset.get("bri")
                    preset["bri"] = override["bri"]
                if override.get("img") or override.get("lights") or override.get("bri"):
                    preset["overridden"] = True
                if override.get("hidden"):
                    # hidden by the user in the panel (shown under "Hidden presets", can come back)
                    preset["hidden"] = True
                    preset["user_hidden"] = True
        data.get("presets", []).extend([{**d, 'custom': True} for d in custom.get("presets", [])])
        data.get("categories", []).extend([{**d, 'custom': True} for d in custom.get("categories", [])])
    return data


# filled by async_reload_preset_data() when the config entry is set up, changed in place afterwards
PRESET_DATA: dict = {"categories": [], "presets": []}

# Added by andrejem (2026): presets that only exist at runtime (colors of a music scene's cover).
# Not shown in the panel, looked up by apply_preset before the regular presets.
RUNTIME_PRESETS: dict[str, dict] = {}


def reload_preset_data():
    """Reload in place: every module keeps its reference to PRESET_DATA."""
    data = load_preset_data()
    PRESET_DATA.clear()
    PRESET_DATA.update(data)


async def async_ensure_directories(hass):
    """Folder for the user's own presets and pictures (kept by HACS updates)."""
    await hass.async_add_executor_job(
        lambda: os.makedirs(os.path.join(CUSTOM_DIR, 'assets'), exist_ok=True)
    )


async def async_reload_preset_data(hass):
    """Read the files in the executor, swap the data on the event loop (no change from a thread)."""
    data = await hass.async_add_executor_job(load_preset_data)
    PRESET_DATA.clear()
    PRESET_DATA.update(data)


def preset_summaries():
    """Presets for the get_presets action: only the fields automations need, not the internal ones
    (colors, pictures, overrides), so the answer stays small and does not change with the internals."""
    categories = {c.get("id"): c.get("name") for c in PRESET_DATA.get("categories", [])}
    return [
        {
            "id": preset["id"],
            "name": preset.get("name", ""),
            "category": categories.get(preset.get("categoryId")),
            "custom": bool(preset.get("custom")),
            "hidden": bool(preset.get("hidden")),
        }
        for preset in PRESET_DATA.get("presets", [])
    ]


def find_preset_id(name):
    """ID of the preset with this name (case and surrounding spaces ignored), or None.

    With several presets of the same name, a shown one wins over a hidden one and the user's own over a
    built-in one; among equal ones the first in the list.
    """
    wanted = name.strip().casefold()
    matches = [p for p in PRESET_DATA.get("presets", []) if str(p.get("name", "")).strip().casefold() == wanted]
    if not matches:
        return None
    matches.sort(key=lambda p: (bool(p.get("hidden")), not p.get("custom")))  # stable: list order otherwise
    return matches[0]["id"]
