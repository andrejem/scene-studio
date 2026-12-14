"""Actions get_presets and get_preset_id: list the presets and find one by name (for automations,
voice assistants, Node-RED)."""

import pytest
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .test_auth import COLORS, JPEG
from .test_custom_presets import setup, ws  # noqa: F401  (helpers)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def test_get_presets_action(hass: HomeAssistant, hass_ws_client, monkeypatch, tmp_path):
    """List built-in and custom presets, including changes made while running."""
    import custom_components.scene_studio.file_utils as fu
    import custom_components.scene_studio.custom_presets as cp

    monkeypatch.setattr(fu, "CUSTOM_DIR", str(tmp_path))
    monkeypatch.setattr(fu, "custom_presets_path", str(tmp_path / "presets.json"))
    monkeypatch.setattr(cp, "CUSTOM_DIR", str(tmp_path))
    monkeypatch.setattr(cp, "custom_presets_path", str(tmp_path / "presets.json"))
    monkeypatch.setattr(cp, "USER_IMG_DIR", str(tmp_path / "assets" / "user"))
    await setup(hass, monkeypatch)

    async def get_presets():
        return await hass.services.async_call(
            "scene_studio", "get_presets", {}, blocking=True, return_response=True
        )

    response = await get_presets()
    assert len(response["presets"]) == len(fu.PRESET_DATA["presets"])
    # only the fields automations need, not colors, pictures or other internals
    assert all(set(p) == {"id", "name", "category", "custom", "hidden"} for p in response["presets"])
    builtin = next(p for p in response["presets"] if not p["custom"] and not p["hidden"])
    assert builtin["category"]
    client = await hass_ws_client(hass)
    result = await ws(client, {"type": "scene_studio/save_custom_preset", "name": "My preset",
                               "bri": 200, "lights": COLORS, "image": JPEG})
    assert result["success"], result
    preset_id = result["result"]["preset"]["id"]
    response = await get_presets()
    preset = next(p for p in response["presets"] if p["id"] == preset_id)
    assert preset["name"] == "My preset" and preset["custom"]
    assert any(p["id"] == builtin["id"] for p in response["presets"])
    result = await ws(client, {"type": "scene_studio/set_preset_hidden",
                               "preset_id": builtin["id"], "hidden": True})
    assert result["success"], result
    assert next(p for p in (await get_presets())["presets"] if p["id"] == builtin["id"])["hidden"]

    hass.states.async_set("light.a", "off", {"supported_color_modes": ["xy"]})
    calls = []
    hass.services.async_register("light", "turn_on", lambda call: calls.append(call))
    await hass.services.async_call("scene_studio", "apply_preset", {
        "preset_id": preset["id"], "targets": {"entity_id": ["light.a"]},
    }, blocking=True)
    await hass.async_block_till_done()
    assert calls

    result = await ws(client, {"type": "scene_studio/delete_custom_preset", "preset_id": preset_id})
    assert result["success"], result
    assert all(p["id"] != preset_id for p in (await get_presets())["presets"])
    entry = hass.config_entries.async_entries("scene_studio")[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert any(p["id"] == builtin["id"] for p in (await get_presets())["presets"])
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ServiceValidationError, match="Scene Studio is not set up"):
        await get_presets()


async def test_get_preset_id_action(hass: HomeAssistant, hass_ws_client, monkeypatch, tmp_path):
    """Look up built-in and live custom presets by name."""
    import custom_components.scene_studio.file_utils as fu
    import custom_components.scene_studio.custom_presets as cp

    monkeypatch.setattr(fu, "CUSTOM_DIR", str(tmp_path))
    monkeypatch.setattr(fu, "custom_presets_path", str(tmp_path / "presets.json"))
    monkeypatch.setattr(cp, "CUSTOM_DIR", str(tmp_path))
    monkeypatch.setattr(cp, "custom_presets_path", str(tmp_path / "presets.json"))
    monkeypatch.setattr(cp, "USER_IMG_DIR", str(tmp_path / "assets" / "user"))
    await setup(hass, monkeypatch)

    async def lookup(name):
        return await hass.services.async_call(
            "scene_studio", "get_preset_id", {"name": name}, blocking=True, return_response=True
        )

    miami = [p for p in fu.PRESET_DATA["presets"] if p["name"] == "Miami"]
    assert len(miami) > 1
    assert await lookup("  mIaMi  ") == {"preset_id": miami[0]["id"]}

    # a shown preset wins over a hidden one of the same name; a hidden one is still found alone
    client = await hass_ws_client(hass)
    result = await ws(client, {"type": "scene_studio/set_preset_hidden",
                               "preset_id": miami[0]["id"], "hidden": True})
    assert result["success"], result
    assert await lookup("Miami") == {"preset_id": miami[1]["id"]}
    hidden_alone = next(p for p in fu.PRESET_DATA["presets"] if p.get("hidden")
                        and sum(q["name"] == p["name"] for q in fu.PRESET_DATA["presets"]) == 1)
    assert await lookup(hidden_alone["name"]) == {"preset_id": hidden_alone["id"]}

    # the user's own preset wins over a built-in one of the same name
    builtin = next(p for p in fu.PRESET_DATA["presets"] if not p.get("custom") and not p.get("hidden")
                   and p["name"] != "Miami")
    result = await ws(client, {"type": "scene_studio/save_custom_preset", "name": builtin["name"],
                               "bri": 200, "lights": COLORS, "image": JPEG})
    assert result["success"], result
    own_id = result["result"]["preset"]["id"]
    assert await lookup(builtin["name"].upper()) == {"preset_id": own_id}
    result = await ws(client, {"type": "scene_studio/save_custom_preset", "name": "My voice preset",
                               "bri": 200, "lights": COLORS, "image": JPEG})
    assert result["success"], result
    preset_id = result["result"]["preset"]["id"]
    assert await lookup("my voice preset") == {"preset_id": preset_id}

    hass.states.async_set("light.a", "off", {"supported_color_modes": ["xy"]})
    calls = []
    hass.services.async_register("light", "turn_on", lambda call: calls.append(call))
    response = await lookup("My voice preset")
    await hass.services.async_call("scene_studio", "apply_preset", {
        "preset_id": response["preset_id"], "targets": {"entity_id": ["light.a"]},
    }, blocking=True)
    await hass.async_block_till_done()
    assert calls

    result = await ws(client, {"type": "scene_studio/delete_custom_preset", "preset_id": preset_id})
    assert result["success"], result
    with pytest.raises(ServiceValidationError, match="not found"):
        await lookup("My voice preset")
    with pytest.raises(vol.Invalid):
        await lookup("  ")
