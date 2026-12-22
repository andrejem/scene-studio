"""WLED segments are gradient lamps (experimental option wled_gradients): the preset colors go to the JSON
API of the device."""

import asyncio

import aiohttp
import pytest

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from custom_components.scene_studio.light_snapshot import async_restore

from .test_custom_presets import setup, userdata, runtime  # noqa: F401  (fixture and helpers)

PRESET = "940fd864-51e1-4761-95d3-75d4d68835ea"  # Arctic aurora, several colors
BRIGHT = "84ebc26c-9d61-4d25-830c-41ea66f1c325"  # Bright, one color
SAME_COLORS = "ce64b00b-efa9-45b0-ad34-9b56776fe8ba"  # Winter mountain, several lights of one color
URL = "http://192.0.2.10/json/state"
# a segment showing the effect of a cover rule
RULE_STATE = {
    "supported_color_modes": ["rgb"], "color_mode": "rgb", "effect": "Fire 2012",
    "effect_list": ["Solid", "Rainbow", "Fire 2012", "Palette"], "hs_color": [200, 80], "brightness": 100,
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def wled_not_loaded_at_the_end(hass):
    """The WLED entries are only marked loaded: unloading them at the end would import the real integration."""
    yield
    for entry in hass.config_entries.async_entries("wled"):
        entry.mock_state(hass, ConfigEntryState.NOT_LOADED)


def test_colors_start_with_the_lamps_color_and_spread():
    from custom_components.scene_studio.wled_gradient import segment_colors

    # up to three: as given (they start with the color the lamp would get)
    assert segment_colors([(0.3, 0.3), (0.1, 0.1)]) == [(0.3, 0.3), (0.1, 0.1)]
    # more: the first one, then the two that differ most from it and each other, the farthest next to it
    colors = [(0.3, 0.3), (0.31, 0.31), (0.1, 0.1), (0.5, 0.4)]
    assert segment_colors(colors) == [(0.3, 0.3), (0.1, 0.1), (0.5, 0.4)]
    # another first color (next step of a dynamic scene): another gradient
    assert segment_colors(colors[2:] + colors[:2])[0] == (0.1, 0.1)
    # the first color again at the end counts once
    assert segment_colors([(0.1, 0.1), (0.2, 0.2), (0.3, 0.3), (0.1, 0.1)]) == [(0.1, 0.1), (0.2, 0.2), (0.3, 0.3)]
    assert segment_colors([(0.1, 0.1), (0.1, 0.1)]) == [(0.1, 0.1)]


def test_a_placed_strip_keeps_its_order():
    from custom_components.scene_studio.wled_gradient import segment_colors

    strip = [(0.1, 0.1), (0.2, 0.2), (0.3, 0.3), (0.4, 0.4), (0.5, 0.4)]
    assert segment_colors(strip, ordered=True) == [(0.1, 0.1), (0.3, 0.3), (0.5, 0.4)]
    assert segment_colors(strip[:2], ordered=True) == strip[:2]
    assert segment_colors([(0.1, 0.1), (0.1, 0.1), (0.3, 0.3)], ordered=True) == [(0.1, 0.1), (0.3, 0.3)]


def test_color_slots_fill_all_three_in_strip_order():
    from custom_components.scene_studio.wled_gradient import color_slots

    # the palette puts the third slot at the start of the strip: the colors go in reversed
    assert color_slots([(255, 0, 0), (0, 255, 0), (0, 0, 255)]) == [[0, 0, 255], [0, 255, 0], [255, 0, 0]]
    # two colors: their blend fills the middle slot, so no slot keeps the color of an earlier scene
    assert color_slots([(255, 0, 0), (0, 0, 255)]) == [[0, 0, 255], [128, 0, 128], [255, 0, 0]]


def _set_option(hass, on: bool):
    """The experimental option wled_gradients of the Scene Studio entry."""
    entry = hass.config_entries.async_entries("scene_studio")[0]
    hass.config_entries.async_update_entry(entry, options={**entry.options, "wled_gradients": on})


async def _setup(hass, monkeypatch, segments=(0,), loaded=True, effect="Palette", enabled=True, wled_options=None):
    """A WLED device at 192.0.2.10 with these segment lights, plus an ordinary bulb.

    The main light (unique id <mac>, brightness only) exists from two segments on, like in the WLED
    integration. enabled: the experimental option wled_gradients; wled_options: options of the WLED
    entry. Returns the light.turn_on calls."""
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    calls = []

    async def turn_on(call):
        calls.append(dict(call.data))

    hass.services.async_register("light", "turn_on", turn_on)
    hass.states.async_set("light.bulb", "off", {"supported_color_modes": ["xy", "color_temp"], "color_mode": "xy"})
    await setup(hass, monkeypatch)
    if enabled:
        _set_option(hass, True)
    entry = MockConfigEntry(domain="wled", data={"host": "192.0.2.10"}, options=wled_options or {},
                            state=ConfigEntryState.LOADED if loaded else ConfigEntryState.SETUP_RETRY)
    entry.add_to_hass(hass)
    ent_reg = er.async_get(hass)
    for segment in segments:
        ent_reg.async_get_or_create("light", "wled", f"aabbccddeeff_{segment}", config_entry=entry,
                                    suggested_object_id=f"strip_{segment}")
        hass.states.async_set(f"light.strip_{segment}", "on", {
            "supported_color_modes": ["rgb"], "color_mode": "rgb", "effect": effect,
            "hs_color": [200, 80], "brightness": 100,
        })
    if len(segments) > 1:
        ent_reg.async_get_or_create("light", "wled", "aabbccddeeff", config_entry=entry,
                                    suggested_object_id="strip_main")
        hass.states.async_set("light.strip_main", "on", {"supported_color_modes": ["brightness"]})
    # other entities of the device are no segments
    ent_reg.async_get_or_create("select", "wled", "aabbccddeeff_palette_0", config_entry=entry)
    return calls


async def _apply(hass, preset, entity_ids, **extra):
    await hass.services.async_call("scene_studio", "apply_preset", {
        "preset_id": preset, "targets": {"entity_id": entity_ids}, **extra}, blocking=True)
    await hass.async_block_till_done()


async def test_segment_gets_a_palette_gradient(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    calls = await _setup(hass, monkeypatch)
    aioclient_mock.post(URL, json={"success": True})
    gradient = runtime(hass).gradient
    assert gradient.is_gradient("light.strip_0") and not gradient.is_gradient("light.bulb")

    await _apply(hass, PRESET, ["light.strip_0", "light.bulb"], transition=2)
    assert aioclient_mock.call_count == 1
    payload = aioclient_mock.mock_calls[0][2]
    seg = payload["seg"][0]
    assert seg["id"] == 0 and seg["fx"] == 65 and seg["pal"] == 4 and seg["sx"] == 0
    # palette once without the wrap back to its start, along the strip, standing still
    assert seg["ix"] == 120 and seg["c1"] == 0 and seg["o1"] is False and seg["o2"] is False
    assert len(seg["col"]) == 3 and all(len(c) == 3 for c in seg["col"])
    # no main light: like the WLED integration, the brightness goes to the device, the segment at full
    assert "bri" in payload and seg["bri"] == 255 and payload["tt"] == 20 and payload["on"] is True
    assert [c["entity_id"] for c in calls] == ["light.bulb"]


async def test_segments_get_their_own_brightness(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    await _setup(hass, monkeypatch, segments=(0, 1))
    aioclient_mock.post(URL, json={"success": True})
    assert not runtime(hass).gradient.is_gradient("light.strip_main")  # brightness only, no segment

    await _apply(hass, PRESET, ["light.strip_0", "light.strip_1"])
    segs = sorted((call[2]["seg"][0] for call in aioclient_mock.mock_calls), key=lambda s: s["id"])
    assert [s["id"] for s in segs] == [0, 1]
    assert all("bri" in s and s["on"] is True for s in segs)
    # with a main light the device stays as the main light has it (like the WLED integration)
    assert all("bri" not in call[2] and "on" not in call[2] for call in aioclient_mock.mock_calls)


async def test_a_disabled_segment_still_counts(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    from homeassistant.helpers import entity_registry as er

    # two segments, the second disabled in Home Assistant (no state), the main light disabled as well
    await _setup(hass, monkeypatch, segments=(0, 1))
    ent_reg = er.async_get(hass)
    for entity_id in ("light.strip_1", "light.strip_main"):
        ent_reg.async_update_entity(entity_id, disabled_by=er.RegistryEntryDisabler.USER)
        hass.states.async_remove(entity_id)
    aioclient_mock.post(URL, json={"success": True})
    await _apply(hass, PRESET, ["light.strip_0"])
    payload = aioclient_mock.mock_calls[0][2]
    assert "bri" not in payload and "bri" in payload["seg"][0]


async def test_keep_main_light_gives_one_segment_its_own_brightness(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    # WLED option "keep main light": the main light entity controls the device brightness
    await _setup(hass, monkeypatch, wled_options={"keep_master_light": True})
    aioclient_mock.post(URL, json={"success": True})
    await _apply(hass, PRESET, ["light.strip_0"], brightness=40)
    payload = aioclient_mock.mock_calls[0][2]
    assert "bri" not in payload and payload["seg"][0]["bri"] == 40


async def test_off_by_default(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    # without the experimental option a segment is a normal light: one color, effect left alone
    calls = await _setup(hass, monkeypatch, enabled=False)
    gradient = runtime(hass).gradient
    assert not gradient.is_gradient("light.strip_0")
    assert gradient.one_color_effect("light.strip_0", hass.states.get("light.strip_0")) is None
    await _apply(hass, PRESET, ["light.strip_0"])
    await _apply(hass, BRIGHT, ["light.strip_0"])
    assert aioclient_mock.call_count == 0
    assert [c["entity_id"] for c in calls] == ["light.strip_0"] * 2 and all("effect" not in c for c in calls)


async def test_the_option_needs_no_reload(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    await _setup(hass, monkeypatch, enabled=False)
    aioclient_mock.post(URL, json={"success": True})
    _set_option(hass, True)
    await _apply(hass, PRESET, ["light.strip_0"])
    assert aioclient_mock.call_count == 1
    _set_option(hass, False)
    await _apply(hass, PRESET, ["light.strip_0"])
    assert aioclient_mock.call_count == 1


async def test_options_flow_switches_wled_gradients(hass: HomeAssistant, monkeypatch, userdata):
    from homeassistant.data_entry_flow import FlowResultType

    await setup(hass, monkeypatch)
    entry = hass.config_entries.async_entries("scene_studio")[0]
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "init"
    # off by default
    assert result["data_schema"]({}) == {"wled_gradients": False}
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"wled_gradients": True})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {"wled_gradients": True}
    assert entry.state is ConfigEntryState.LOADED


async def test_gradient_can_be_switched_off(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    calls = await _setup(hass, monkeypatch)  # the segment still shows the Palette of an earlier gradient
    await _apply(hass, PRESET, ["light.strip_0"], gradient=False)
    # one color, and Solid: a gradient of an earlier scene would stay around it
    assert aioclient_mock.call_count == 0 and [c["entity_id"] for c in calls] == ["light.strip_0"]
    assert calls[0]["effect"] == "Solid" and "xy_color" in calls[0]


async def test_a_preset_of_one_color_switches_to_solid(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    # Winter mountain: several lights, all the same color: no gradient, but Solid
    calls = await _setup(hass, monkeypatch)
    await _apply(hass, SAME_COLORS, ["light.strip_0"])
    assert aioclient_mock.call_count == 0
    assert len(calls) == 1 and calls[0]["effect"] == "Solid" and "xy_color" in calls[0]


async def test_one_color_switches_the_segment_to_solid(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    calls = await _setup(hass, monkeypatch)
    await _apply(hass, BRIGHT, ["light.strip_0"])
    # through the light entity of the WLED integration, not the JSON API
    assert aioclient_mock.call_count == 0
    assert len(calls) == 1 and calls[0]["effect"] == "Solid" and "xy_color" in calls[0]


async def test_a_solid_segment_keeps_soft_fade(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    calls = await _setup(hass, monkeypatch, effect="Solid")
    await runtime(hass).soft_fade.async_set("light.strip_0", 20)
    await _apply(hass, BRIGHT, ["light.strip_0"], transition=1)
    await asyncio.sleep(1.3)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 0
    assert len(calls) > 1 and all("effect" not in c for c in calls)  # faded in steps, effect left alone


async def test_a_change_to_solid_is_not_faded(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    calls = await _setup(hass, monkeypatch)  # the segment shows Palette
    await runtime(hass).soft_fade.async_set("light.strip_0", 20)
    await _apply(hass, BRIGHT, ["light.strip_0"], transition=1)
    await asyncio.sleep(1.3)
    await hass.async_block_till_done()
    assert len(calls) == 1 and calls[0]["effect"] == "Solid" and calls[0]["transition"] == 1


async def test_deep_colors_reach_a_solid_segment(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    from custom_components.scene_studio.color_management import deep_color

    calls = await _setup(hass, monkeypatch)
    await _apply(hass, BRIGHT, ["light.strip_0"], brighten_deep=True, lighten_deep=60)
    plain = await _setup_plain_call(hass, monkeypatch)
    xy, _ = deep_color(tuple(plain["xy_color"]), plain["brightness"], True, 60)
    assert tuple(calls[0]["xy_color"]) == tuple(xy)


async def _setup_plain_call(hass, monkeypatch):
    """The call the Bright preset gives without deep colors (light.bulb)."""
    calls = []

    async def turn_on(call):
        calls.append(dict(call.data))

    hass.services.async_register("light", "turn_on", turn_on)
    await _apply(hass, BRIGHT, ["light.bulb"])
    return calls[0]


async def test_falls_back_to_one_color(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock, caplog):
    calls = await _setup(hass, monkeypatch)
    aioclient_mock.post(URL, exc=aiohttp.ClientError())
    await _apply(hass, PRESET, ["light.strip_0"])
    await _apply(hass, PRESET, ["light.strip_0"])
    assert aioclient_mock.call_count == 2
    assert [c["entity_id"] for c in calls] == ["light.strip_0", "light.strip_0"] and "xy_color" in calls[0]
    # an unreachable device is logged once, not on every scene or dynamic cycle
    assert sum("could not be sent to WLED" in r.message for r in caplog.records if r.levelname == "WARNING") == 1
    # the fallback also ends the Palette of the last gradient
    assert all(c["effect"] == "Solid" for c in calls)
    aioclient_mock.clear_requests()
    aioclient_mock.post(URL, json={"success": True})
    await _apply(hass, PRESET, ["light.strip_0"])
    assert any("takes gradients again" in r.message for r in caplog.records if r.levelname == "INFO")


async def test_an_http_error_falls_back(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    calls = await _setup(hass, monkeypatch)
    aioclient_mock.post(URL, status=503)
    await _apply(hass, PRESET, ["light.strip_0"])
    assert [c["entity_id"] for c in calls] == ["light.strip_0"]


async def test_one_request_per_device_at_a_time(hass: HomeAssistant, monkeypatch, userdata):
    from custom_components.scene_studio import wled_gradient

    await _setup(hass, monkeypatch, segments=(0, 1, 2))
    running, most = 0, 0

    class Response:
        async def __aenter__(self):
            nonlocal running, most
            running += 1
            most = max(most, running)
            await asyncio.sleep(0.01)
            return self

        async def __aexit__(self, *args):
            nonlocal running
            running -= 1

        def raise_for_status(self):
            pass

    class Session:
        def post(self, url, json):
            return Response()

    monkeypatch.setattr(wled_gradient, "async_get_clientsession", lambda hass: Session())
    await _apply(hass, PRESET, ["light.strip_0", "light.strip_1", "light.strip_2"])
    assert most == 1


async def test_a_device_that_does_not_answer_holds_up_its_segments_once(hass: HomeAssistant, monkeypatch, userdata):
    from custom_components.scene_studio import wled_gradient

    calls = await _setup(hass, monkeypatch, segments=(0, 1, 2))
    monkeypatch.setattr(wled_gradient, "TIMEOUT", 0.2)

    class Hanging:
        async def __aenter__(self):
            await asyncio.sleep(10)

        async def __aexit__(self, *args):
            pass

    posts = []

    class Session:
        def post(self, url, json):
            posts.append(json)
            return Hanging()

    monkeypatch.setattr(wled_gradient, "async_get_clientsession", lambda hass: Session())
    await _apply(hass, PRESET, ["light.strip_0", "light.strip_1", "light.strip_2"])
    # one request (and timeout) for the device, not one per segment; every segment gets its one color
    assert len(posts) == 1
    assert sorted(c["entity_id"] for c in calls) == ["light.strip_0", "light.strip_1", "light.strip_2"]


async def test_falls_back_on_a_timeout(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    calls = await _setup(hass, monkeypatch)
    aioclient_mock.post(URL, exc=TimeoutError())
    await _apply(hass, PRESET, ["light.strip_0"])
    assert [c["entity_id"] for c in calls] == ["light.strip_0"]


async def test_unavailable_segment_gets_the_normal_call(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    calls = await _setup(hass, monkeypatch)
    hass.states.async_set("light.strip_0", "unavailable", {"supported_color_modes": ["rgb"]})
    await _apply(hass, PRESET, ["light.strip_0"])
    assert aioclient_mock.call_count == 0 and [c["entity_id"] for c in calls] == ["light.strip_0"]


async def test_wled_not_loaded_is_no_gradient_lamp(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    calls = await _setup(hass, monkeypatch, loaded=False)
    assert not runtime(hass).gradient.is_gradient("light.strip_0")
    await _apply(hass, PRESET, ["light.strip_0"])
    assert aioclient_mock.call_count == 0 and [c["entity_id"] for c in calls] == ["light.strip_0"]


async def test_brightness_zero_is_not_sent_as_a_gradient(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    await _setup(hass, monkeypatch)
    aioclient_mock.post(URL, json={"success": True})
    ok = await runtime(hass).gradient.async_apply("light.strip_0", [(0.1, 0.1), (0.5, 0.4)], 0, None)
    assert ok is False and aioclient_mock.call_count == 0


async def test_a_placed_strip_sends_its_colors_in_order(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    await _setup(hass, monkeypatch)
    aioclient_mock.post(URL, json={"success": True})
    strip = [(0.6, 0.3), (0.3, 0.3), (0.15, 0.06)]  # red, white, blue from start to end

    async def assign(preset, entity_ids, colors, spatial, own=None, **_kwargs):
        return {"light.strip_0": {"color": strip[0], "strip": strip}}

    monkeypatch.setattr(runtime(hass).room_plans, "async_assign", assign)
    await _apply(hass, PRESET, ["light.strip_0"], spatial={})
    col = aioclient_mock.mock_calls[0][2]["seg"][0]["col"]
    # slot 3 is the start of the strip: red there, blue in slot 1
    assert col[2][0] > col[2][2] and col[0][2] > col[0][0]


async def test_segments_the_device_no_longer_has_do_not_count(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    # segment 1 was removed on the device: its entity stays, unavailable, and so does the main light
    await _setup(hass, monkeypatch, segments=(0, 1))
    hass.states.async_set("light.strip_1", "unavailable", {"supported_color_modes": ["rgb"]})
    hass.states.async_set("light.strip_main", "unavailable", {"supported_color_modes": ["brightness"]})
    aioclient_mock.post(URL, json={"success": True})
    await _apply(hass, PRESET, ["light.strip_0"])
    payload = aioclient_mock.mock_calls[0][2]
    assert "bri" in payload and payload["seg"][0]["bri"] == 255


async def test_music_restore_switches_a_segment_back_to_solid(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    # before the music the segment showed one color; the music gave it a gradient (effect Palette)
    calls = await _setup(hass, monkeypatch)
    saved = {"on": True, "brightness": 100, "color_mode": "xy", "xy_color": [0.3, 0.3], "color_temp_kelvin": None}
    await async_restore(hass, {"light.strip_0": saved})
    assert len(calls) == 1 and calls[0]["effect"] == "Solid" and calls[0]["xy_color"] == [0.3, 0.3]


async def test_music_restore_leaves_the_effect_alone_without_the_option(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    calls = await _setup(hass, monkeypatch, enabled=False)
    saved = {"on": True, "brightness": 100, "color_mode": "xy", "xy_color": [0.3, 0.3], "color_temp_kelvin": None}
    await async_restore(hass, {"light.strip_0": saved})
    assert len(calls) == 1 and "effect" not in calls[0]


async def test_music_end_keeps_the_effect_a_rule_restored(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    calls = await _setup(hass, monkeypatch)
    hass.states.async_set("light.strip_0", "on", RULE_STATE)
    assert await _end_music_with_rule(hass, "Rainbow", calls) == ["Rainbow", None]


async def _end_music_with_rule(hass, before, calls):
    """End a music session in which an effect rule showed "Fire 2012" on the segment; before the first
    rule it had the effect before. Returns the effects of the calls to the segment, in order."""
    from custom_components.scene_studio.music_scenes import MusicSession

    music = runtime(hass).music_scenes
    saved = {"on": True, "brightness": 100, "color_mode": "xy", "xy_color": [0.3, 0.3], "color_temp_kelvin": None}
    music.sessions["s1"] = MusicSession("s1", None, ["light.strip_0"], {"light.strip_0": saved}, applied=True,
                                        fx={"light.strip_0": {"effect": "Fire 2012"}},
                                        fx_before={"light.strip_0": before})
    await music.async_end("s1")
    await hass.async_block_till_done()
    return [c.get("effect") for c in calls if c.get("entity_id") == "light.strip_0"]


async def test_music_end_after_a_rule_on_the_gradient_switches_to_solid(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    # the rule matched on a later cover: before it the segment showed the music's gradient (Palette)
    calls = await _setup(hass, monkeypatch)
    hass.states.async_set("light.strip_0", "on", RULE_STATE)
    # no Palette in between (it would flash the music's gradient): straight to Solid
    assert await _end_music_with_rule(hass, "Palette", calls) == ["Solid"]


async def test_music_end_with_no_effect_to_restore_switches_to_solid(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    # the effect from before is not in the effect list (and WLED has no "off" effect): the rule effect
    # would stay
    calls = await _setup(hass, monkeypatch)
    hass.states.async_set("light.strip_0", "on", RULE_STATE)
    assert await _end_music_with_rule(hass, None, calls) == ["Solid"]


async def test_music_end_after_a_rule_without_the_option_gives_palette_back(hass: HomeAssistant, monkeypatch, userdata, aioclient_mock):
    # option off: the effect from before comes back as it did before WLED gradients
    calls = await _setup(hass, monkeypatch, enabled=False)
    hass.states.async_set("light.strip_0", "on", RULE_STATE)
    assert await _end_music_with_rule(hass, "Palette", calls) == ["Palette", None]
