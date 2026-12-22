"""Effects and WLED presets by cover color (music scenes, 4.0)."""

import colorsys

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.util import color as color_util

from custom_components.scene_studio.cover_rules import GROUPS, group_of, lamp_colors, match

from custom_components.scene_studio.cover_colors import extract_cover_palette

from .test_custom_presets import setup, userdata, runtime  # noqa: F401  (fixture and helpers)
from .test_music_scenes import (  # noqa: F401
    LIGHTS, MUSIC, PLAYER, _plain, activate, auto_enable_custom_integrations, music, music_setup, player, wait,
)

EFFECTS = ["Solid", "Fire", "Ocean"]


def _xy(hue, saturation=1.0):
    r, g, b = colorsys.hsv_to_rgb(hue / 360, saturation, 1.0)
    return color_util.color_RGB_to_xy(round(r * 255), round(g * 255), round(b * 255))


@pytest.mark.parametrize(("hue", "group"), [
    (0, "red"), (350, "red"), (28, "orange"), (55, "yellow"), (120, "green"),
    (180, "turquoise"), (225, "blue"), (270, "purple"), (320, "pink"),
])
def test_hues_are_sorted_into_groups(hue, group):
    assert group_of(_xy(hue)) == group
    assert group in GROUPS and len(GROUPS) == 10


def test_white_and_dark():
    assert group_of((0.3227, 0.329)) == "white"
    assert group_of(_xy(120, 0.05)) == "white"
    assert group_of((0.3227, 0.329), neutral="dark") == "dark"


def test_a_color_close_to_the_border_stays_in_its_group():
    # 20 degrees is orange for a fresh cover, but stays red after a red cover
    assert group_of(_xy(21)) == "orange"
    assert group_of(_xy(21), previous="red") == "red"
    assert group_of(_xy(32), previous="red") == "orange"   # clearly orange: changes


def test_each_light_stands_for_a_color_of_the_cover():
    red, blue, green = _xy(0), _xy(225), _xy(120)
    colors = lamp_colors(["light.c", "light.a", "light.b", "light.d"], {"light.a": "main", "light.b": "accent"},
                         [red], [blue, green], [red, blue, green])
    assert colors["light.a"] == tuple(red)      # main light: the main color
    assert colors["light.b"] == tuple(blue)     # accent light: an accent color
    # lights without a role: the colors of the cover one after the other
    assert [colors["light.c"], colors["light.d"]] == [tuple(red), tuple(blue)]


def test_the_rule_with_the_color_wins():
    rules = [{"colors": ["red", "orange"], "effect": "Fire"}, {"colors": ["blue"], "preset": "Ocean"}]
    assert match(rules, "orange")["effect"] == "Fire"
    assert match(rules, "blue")["preset"] == "Ocean"
    assert match(rules, "green") is None


async def _scene(hass, monkeypatch, rules, **extra):
    import custom_components.scene_studio.music_scenes as ms
    from custom_components.scene_studio.speakers import album_key

    await music_setup(hass, monkeypatch)
    covers = {"Red": _plain((215, 40, 50)), "Blue": _plain((30, 60, 220)), "Black": _plain((10, 10, 10)),
              "Orange": _plain((235, 130, 20))}

    async def fake_cover(self, scene_id, state):
        palette = extract_cover_palette(covers[state.attributes["media_album_name"]])
        self._colors[scene_id] = (album_key(state), palette["colors"])
        self._pools[scene_id] = {"main": palette["main"], "accent": palette["accent"], "focus": 100,
                                 "dim": ms.DARK_DIM if palette["neutral"] == "dark" else None}
        return palette["colors"]

    monkeypatch.setattr(ms.MusicScenes, "_colors_from_cover", fake_cover)
    hass.states.async_set(LIGHTS[0], "off", {"supported_color_modes": ["xy"], "color_mode": "xy",
                                             "effect_list": EFFECTS, "effect": "Solid"})
    calls = []

    async def turn_on(call):
        ids = call.data["entity_id"]
        for entity_id in [ids] if isinstance(ids, str) else ids:
            calls.append({**call.data, "entity_id": entity_id})
            new = dict(hass.states.get(entity_id).attributes)
            for key in ("brightness", "xy_color", "effect"):
                if key in call.data:
                    new[key] = tuple(call.data[key]) if key == "xy_color" else call.data[key]
            hass.states.async_set(entity_id, "on", new)

    hass.services.async_register("light", "turn_on", turn_on)
    r = await hass.services.async_call("scene_studio", "save_scene", {
        "name": "Living music", "preset_id": MUSIC, "targets": {"entity_id": LIGHTS},
        "music": {"media_player": PLAYER, "roles": {LIGHTS[0]: "main"}, "color_rules": {LIGHTS[0]: rules}}, **extra,
    }, blocking=True, return_response=True)
    return r["scene"]["id"], calls


def _effects(calls, light=LIGHTS[0]):
    return [c["effect"] for c in calls if c["entity_id"] == light and "effect" in c]


@pytest.mark.parametrize("dynamic", [False, True])
async def test_a_light_shows_its_effect_for_a_cover_color_and_the_cover_colors_otherwise(
        hass: HomeAssistant, monkeypatch, userdata, dynamic):
    from custom_components.scene_studio.dynamic_scenes import DynamicScene

    # the color loop itself is not needed here; only which lights are part of the scene
    monkeypatch.setattr(DynamicScene, "start_loop", lambda self: None)
    scene_id, calls = await _scene(hass, monkeypatch, [{"colors": ["red", "pink"], "effect": "Fire"}],
                                   dynamic=dynamic, interval=60)

    player(hass, PLAYER, "playing", album="Red")
    await activate(hass, scene_id)
    # red cover: the light with the rule plays its effect and gets no color from the scene
    assert _effects(calls) == ["Fire"]
    assert not [c for c in calls if c["entity_id"] == LIGHTS[0] and "xy_color" in c]
    loop_lights = lambda: [d.parameters["light_entity_ids"] for d in music(hass).manager.get_all()]  # noqa: E731
    if dynamic:
        assert loop_lights() == [[LIGHTS[1]]]     # the color loop runs without the light with the effect
    else:
        assert [c for c in calls if c["entity_id"] == LIGHTS[1] and "xy_color" in c]
    assert music(hass).get_state()[scene_id]["effects"] == {LIGHTS[0]: "Fire"}
    assert music(hass).get_state()[scene_id]["groups"] == {LIGHTS[0]: "red"}

    calls.clear()
    player(hass, PLAYER, "playing", album="Blue")
    await wait(hass, 6)
    # blue cover, no rule for blue: the effect from before returns and the light shows the cover color
    assert _effects(calls) == ["Solid"]
    if dynamic:
        assert sorted(loop_lights()[0]) == sorted(LIGHTS) and len(loop_lights()) == 1
    else:
        assert [c for c in calls if c["entity_id"] == LIGHTS[0] and "xy_color" in c]
    assert music(hass).get_state()[scene_id]["effects"] == {}

    calls.clear()
    player(hass, PLAYER, "playing", album="Red")
    await wait(hass, 6)
    assert _effects(calls) == ["Fire"]
    await hass.services.async_call("scene_studio", "stop_all_dynamic_scenes", {}, blocking=True)
    await hass.async_block_till_done()


async def test_a_cover_in_the_same_color_group_does_not_send_the_effect_again(hass: HomeAssistant, monkeypatch, userdata):
    scene_id, calls = await _scene(hass, monkeypatch, [{"colors": ["red", "orange"], "effect": "Fire"}])

    player(hass, PLAYER, "playing", album="Red")
    await activate(hass, scene_id)
    calls.clear()
    player(hass, PLAYER, "playing", album="Orange")
    await wait(hass, 6)

    # not a WLED light: the effect runs already and is not sent again
    assert _effects(calls) == []
    assert not [c for c in calls if c["entity_id"] == LIGHTS[0]]


async def test_dark_covers_have_their_own_group_and_the_end_restores_the_light(hass: HomeAssistant, monkeypatch, userdata):
    scene_id, calls = await _scene(hass, monkeypatch, [{"colors": ["dark"], "effect": "Ocean"}])

    player(hass, PLAYER, "playing", album="Black")
    await activate(hass, scene_id)
    assert _effects(calls) == ["Ocean"]

    calls.clear()
    await music(hass).async_end(scene_id)
    await hass.async_block_till_done()
    assert _effects(calls) == ["Solid"]   # the effect from before the music


async def test_a_wled_light_gets_the_cover_color_with_the_effect_and_presets_work(hass: HomeAssistant, monkeypatch, userdata):
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain="wled")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("wled", "aa")})
    entities = er.async_get(hass)
    # the test lights are light.a and light.b: light.a becomes the light of a WLED device
    entities.async_get_or_create("light", "wled", "aa_0", device_id=device.id, suggested_object_id="a")
    entities.async_get_or_create("select", "wled", "aa_preset", device_id=device.id, suggested_object_id="a_preset")
    hass.states.async_set("select.a_preset", "unknown", {"options": ["Party"]})
    selected = []

    async def select_option(call):
        selected.append(call.data["option"])

    hass.services.async_register("select", "select_option", select_option)
    scene_id, calls = await _scene(hass, monkeypatch, [
        {"colors": ["red"], "effect": "Fire"}, {"colors": ["blue"], "preset": "Party"}])

    player(hass, PLAYER, "playing", album="Red")
    await activate(hass, scene_id)
    fire = [c for c in calls if c["entity_id"] == LIGHTS[0] and c.get("effect") == "Fire"]
    assert len(fire) == 1 and "xy_color" in fire[0]     # WLED draws the effect in the cover color

    player(hass, PLAYER, "playing", album="Blue")
    await wait(hass, 6)
    assert selected == ["Party"]
    assert music(hass).get_state()[scene_id]["effects"] == {LIGHTS[0]: "Party"}


async def test_rules_are_checked_when_saving(hass: HomeAssistant, monkeypatch, userdata):
    import voluptuous as vol

    await music_setup(hass, monkeypatch)
    with pytest.raises(vol.Invalid):
        await hass.services.async_call("scene_studio", "save_scene", {
            "name": "x", "preset_id": MUSIC, "targets": {"entity_id": LIGHTS},
            "music": {"color_rules": {LIGHTS[0]: [{"colors": ["magenta"], "effect": "Fire"}]}},
        }, blocking=True, return_response=True)
