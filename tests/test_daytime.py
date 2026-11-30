"""Time of day (3.7): the phases day, dusk and night, and scenes that stand for another scene per phase."""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import voluptuous as vol
from astral import Observer

from homeassistant.core import HomeAssistant

from custom_components.scene_studio import daytime as dm
from custom_components.scene_studio.daytime import limits_of, next_changes, normalize, phase_at

from .test_custom_presets import setup, userdata, runtime  # noqa: F401  (fixture and helpers)
from .test_music_scenes import fake_lights, on

TZ = ZoneInfo("Europe/Zurich")
BERN = Observer(46.95, 7.48, 0)
DAYTIME = "d4a1f7c0-6b3e-4e52-8c1d-2f9a7b5e0c63"
LIGHTS = ["light.a", "light.b"]
OTHER = ["light.c"]
# night when the sun is below -25 degrees, but not before 22:00 and at the latest at 23:30
WINDOW = normalize({
    "dusk": {"elevation": 0},
    "night": {"elevation": -25, "earliest": "22:00", "latest": "23:30"},
    "day": {"elevation": 0, "earliest": "06:30", "latest": "08:30"},
})
SUN_ONLY = normalize({"dusk": {"elevation": 0}, "night": {"elevation": -25, "latest": None}, "day": {"elevation": 0}})


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


def at(month, day, hour, minute=0):
    return dt.datetime(2026, month, day, hour, minute, tzinfo=TZ)


@pytest.mark.parametrize(("when", "expected"), [
    # winter: sunset 16:41, -25 degrees at 19:17, sunrise 08:15
    (at(12, 21, 12), "day"),
    (at(12, 21, 17), "dusk"),
    (at(12, 21, 20), "dusk"),  # the sun is low enough, but night not before 22:00
    (at(12, 21, 22, 1), "night"),
    (at(12, 22, 3), "night"),
    (at(12, 22, 6), "dusk"),  # dawn: the sun is above -25 degrees again (05:39)
    (at(12, 22, 8, 20), "day"),
    # summer: the sun never gets to -25 degrees, sunset about 21:27, sunrise about 05:36
    (at(6, 21, 18), "day"),
    (at(6, 21, 22), "dusk"),
    (at(6, 21, 23, 29), "dusk"),
    (at(6, 21, 23, 31), "night"),  # at the latest
    (at(6, 22, 3), "night"),
    (at(6, 22, 6), "night"),  # the day does not begin before 06:30
    (at(6, 22, 6, 31), "day"),
])
def test_one_setting_for_summer_and_winter(when, expected):
    assert phase_at(BERN, WINDOW, when) == expected


def test_sun_only_is_the_same_in_the_morning_and_in_the_evening():
    assert phase_at(BERN, SUN_ONLY, at(12, 21, 20)) == "night"
    assert phase_at(BERN, SUN_ONLY, at(12, 22, 5)) == "night"
    assert phase_at(BERN, SUN_ONLY, at(12, 22, 7)) == "dusk"
    # summer without a time: it never gets night
    assert phase_at(BERN, SUN_ONLY, at(6, 22, 1)) == "dusk"
    assert phase_at(BERN, SUN_ONLY, at(6, 22, 12)) == "day"


def test_clock_only():
    config = normalize({
        "dusk": {"elevation": None, "earliest": "18:00"},
        "night": {"elevation": None, "earliest": "00:30"},  # after midnight
        "day": {"elevation": None, "earliest": "07:00"},
    })
    for when, expected in ((at(6, 21, 17, 59), "day"), (at(6, 21, 18), "dusk"), (at(6, 22, 0, 29), "dusk"),
                           (at(6, 22, 0, 30), "night"), (at(6, 22, 6, 59), "night"), (at(6, 22, 7), "day")):
        assert phase_at(BERN, config, when) == expected


def test_next_changes_and_limits():
    changes = next_changes(BERN, WINDOW, at(12, 21, 12), 3)
    assert [phase for phase, _ in changes] == ["dusk", "night", "dusk"]
    assert changes[0][1].strftime("%H:%M") == "16:41"
    assert changes[1][1].strftime("%d %H:%M") == "21 22:00"
    assert changes[2][1].strftime("%d %H:%M") == "22 05:39"
    limits = limits_of(BERN, WINDOW, dt.date(2026, 6, 21), TZ)
    assert limits.dawn is None and limits.night.strftime("%H:%M") == "23:30" and limits.day.strftime("%H:%M") == "06:30"


def test_normalize_repairs_a_configuration():
    config = normalize({"night": {"elevation": None, "earliest": None, "latest": None}, "day": {"elevation": 99, "earliest": "25:00"}, "x": 1})
    assert config["night"] == dm.DEFAULT_CONFIG["night"]  # a limit needs the sun or a time
    assert config["day"]["elevation"] == 60 and config["day"]["earliest"] is None
    assert config["dusk"] == dm.DEFAULT_CONFIG["dusk"]


# ---------------------------------------------------------------- scenes

async def scenes(hass, monkeypatch, follow=False, **phases):
    await setup(hass, monkeypatch)
    fake_lights(hass, LIGHTS + OTHER)
    ids = {}
    import custom_components.scene_studio.file_utils as fu

    presets = [p["id"] for p in fu.PRESET_DATA["presets"] if not p.get("music") and not p.get("daytime")]
    for index, name in enumerate(("day", "dusk", "night")):
        preset_id = presets[index]
        r = await hass.services.async_call("scene_studio", "save_scene", {
            "name": name, "preset_id": preset_id, "targets": {"entity_id": LIGHTS}, "brightness": {"day": 250, "dusk": 150, "night": 20}[name],
        }, blocking=True, return_response=True)
        ids[name] = r["scene"]["id"]
    settings = {phase: ids[phase] for phase in (phases or {"day": 1, "dusk": 1, "night": 1})}
    r = await hass.services.async_call("scene_studio", "save_scene", {
        "name": "Auto", "preset_id": DAYTIME, "targets": {"entity_id": LIGHTS},
        "daytime": {**settings, "follow": follow},
    }, blocking=True, return_response=True)
    return r["scene"]["id"], ids


def set_phase(hass, monkeypatch, phase):
    monkeypatch.setattr(dm, "phase_at", lambda *a, **k: phase)
    runtime(hass).daytime._update()


def brightness(hass, light="light.a"):
    return hass.states.get(light).attributes.get("brightness")


async def activate(hass, scene_id, **extra):
    await hass.services.async_call("scene_studio", "activate_saved_scene", {"id": scene_id, **extra}, blocking=True)
    await hass.async_block_till_done()


async def test_scene_of_the_current_phase(hass: HomeAssistant, monkeypatch, userdata):
    auto, _ = await scenes(hass, monkeypatch)
    for phase, expected in (("day", 250), ("dusk", 150), ("night", 20)):
        set_phase(hass, monkeypatch, phase)
        await activate(hass, auto)
        assert brightness(hass) == expected and brightness(hass, "light.b") == expected
    assert hass.states.get("sensor.scene_studio_time_of_day").state == "night"
    assert runtime(hass).daytime.following() == []  # without "follow" nothing stays active


async def test_missing_phase_uses_the_phase_before(hass: HomeAssistant, monkeypatch, userdata):
    auto, _ = await scenes(hass, monkeypatch, day=1)
    set_phase(hass, monkeypatch, "night")
    await activate(hass, auto)
    assert brightness(hass) == 250
    await hass.services.async_call("light", "turn_off", {"entity_id": LIGHTS}, blocking=True)

    auto2, _ = None, None
    r = await hass.services.async_call("scene_studio", "save_scene", {
        "name": "Empty", "preset_id": DAYTIME, "targets": {"entity_id": LIGHTS}, "daytime": {},
    }, blocking=True, return_response=True)
    await activate(hass, r["scene"]["id"])  # nothing set: nothing happens, no error
    assert not on(hass, "light.a")


async def test_on_one_lamp_only(hass: HomeAssistant, monkeypatch, userdata):
    auto, _ = await scenes(hass, monkeypatch)
    set_phase(hass, monkeypatch, "night")
    await activate(hass, auto, targets={"entity_id": OTHER})
    assert brightness(hass, "light.c") == 20 and not on(hass, "light.a")


async def test_follow_changes_with_the_phase_until_another_scene_or_lights_off(
    hass: HomeAssistant, monkeypatch, userdata
):
    auto, ids = await scenes(hass, monkeypatch, follow=True)
    daytime = runtime(hass).daytime
    set_phase(hass, monkeypatch, "dusk")
    await activate(hass, auto)
    assert brightness(hass) == 150 and daytime.following() == [auto]

    set_phase(hass, monkeypatch, "night")
    await hass.async_block_till_done()
    assert brightness(hass) == 20 and daytime.following() == [auto]

    # another scene on these lights: the time of day scene is over
    await activate(hass, ids["day"])
    assert brightness(hass) == 250 and daytime.following() == []
    set_phase(hass, monkeypatch, "dusk")
    await hass.async_block_till_done()
    assert brightness(hass) == 250

    # lights off: over as well
    await activate(hass, auto)
    assert daytime.following() == [auto]
    await hass.services.async_call("light", "turn_off", {"entity_id": LIGHTS}, blocking=True)
    await hass.async_block_till_done()
    assert daytime.following() == []
    set_phase(hass, monkeypatch, "night")
    await hass.async_block_till_done()
    assert not on(hass, "light.a")

    # the stop services and a scene of Home Assistant end it too
    await activate(hass, auto)
    await hass.services.async_call("scene_studio", "stop_all_dynamic_scenes", {}, blocking=True)
    assert daytime.following() == []
    await activate(hass, auto)
    hass.bus.async_fire("call_service", {
        "domain": "scene", "service": "apply", "service_data": {"entities": {"light.a": {"state": "on"}}}})
    await hass.async_block_till_done()
    assert daytime.following() == []


async def test_settings_over_websocket(hass: HomeAssistant, monkeypatch, userdata, hass_ws_client):
    await setup(hass, monkeypatch)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "scene_studio/get_daytime"})
    result = (await client.receive_json())["result"]
    assert result["phase"] in ("day", "dusk", "night") and result["config"] == {**dm.DEFAULT_CONFIG, "windows": []} and result["next"]

    await client.send_json({"id": 2, "type": "scene_studio/set_daytime", "config": {
        "night": {"elevation": -25, "earliest": "22:00", "latest": "23:30"}}})
    result = (await client.receive_json())["result"]
    assert result["config"]["night"] == {"elevation": -25.0, "earliest": "22:00", "latest": "23:30"}
    assert runtime(hass).daytime.config["night"]["earliest"] == "22:00"


# ---------------------------------------------------------------- extra time windows (3.11)

NOON = {"id": "noon", "name": "Noon", "direction": "morning", "earliest": "12:00"}
WITH_NOON = normalize({**{k: WINDOW[k] for k in ("dusk", "night", "day")}, "windows": [NOON]})


def test_a_window_begins_its_own_phase():
    assert phase_at(BERN, WITH_NOON, at(12, 21, 11, 59)) == "day"
    assert phase_at(BERN, WITH_NOON, at(12, 21, 12, 0)) == "noon"
    assert phase_at(BERN, WITH_NOON, at(12, 21, 17)) == "dusk"
    assert [phase for phase, _ in next_changes(BERN, WITH_NOON, at(12, 21, 9), 3)] == ["noon", "dusk", "night"]


def test_fallback_follows_the_order_of_the_day():
    now = at(12, 21, 12)
    assert dm.fallback_phases(BERN, WITH_NOON, now, "night") == ["night", "dusk", "noon", "day"]
    assert dm.fallback_phases(BERN, WITH_NOON, now, "noon") == ["noon", "day"]
    assert dm.fallback_phases(BERN, WITH_NOON, now, "day") == ["day"]
    assert dm.fallback_phases(BERN, WITH_NOON, now, "unknown") == ["unknown", "day"]


def test_windows_are_repaired():
    config = normalize({"windows": [
        {"id": "day", "name": "Clash", "earliest": "09:00"},  # reserved id: a new one
        {"id": "ok", "name": "  Ok  ", "direction": "sideways", "earliest": "10:00"},
        {"name": "", "earliest": "10:00"},  # no name
        {"name": "No limit"},  # no limit
        "junk",
    ] + [{"name": f"W{i}", "earliest": "10:00"} for i in range(20)]})
    windows = config["windows"]
    assert len(windows) == dm.MAX_WINDOWS
    assert windows[0]["id"] not in dm.PHASES and windows[0]["name"] == "Clash"
    assert windows[1] == {"id": "ok", "name": "Ok", "direction": "evening", "elevation": None, "earliest": "10:00", "latest": None}


async def test_a_window_has_its_own_scene(hass: HomeAssistant, monkeypatch, userdata):
    _, ids = await scenes(hass, monkeypatch)
    import custom_components.scene_studio.file_utils as fu
    PRESET_FOR_NOON = [p["id"] for p in fu.PRESET_DATA["presets"] if not p.get("music") and not p.get("daytime")][3]
    noon = await hass.services.async_call("scene_studio", "save_scene", {
        "name": "Noon", "preset_id": PRESET_FOR_NOON, "targets": {"entity_id": LIGHTS}, "brightness": 90,
    }, blocking=True, return_response=True)
    await runtime(hass).daytime.async_set_config({"windows": [NOON]})
    auto = await hass.services.async_call("scene_studio", "save_scene", {
        "name": "With noon", "preset_id": DAYTIME, "targets": {"entity_id": LIGHTS},
        "daytime": {"day": ids["day"], "noon": noon["scene"]["id"]},
    }, blocking=True, return_response=True)
    set_phase(hass, monkeypatch, "noon")
    await activate(hass, auto["scene"]["id"])
    assert brightness(hass) == 90
    set_phase(hass, monkeypatch, "dusk")  # no scene for dusk: the phase before it, noon
    await activate(hass, auto["scene"]["id"])
    assert brightness(hass) == 90


def test_the_order_of_the_day_puts_windows_between():
    late = {"id": "late", "name": "Late", "direction": "evening", "earliest": "21:00", "elevation": None}
    config = normalize({**{k: WINDOW[k] for k in ("dusk", "night", "day")}, "windows": [NOON, late]})
    assert dm.day_order(BERN, config, at(12, 21, 12)) == ["day", "noon", "dusk", "late", "night"]
    # summer: night only by "at the latest", still last
    assert dm.day_order(BERN, SUN_ONLY, at(6, 21, 12))[-1] == "night"


# ---------------------------------------------------------------- stepping through the scenes (3.11, #25)

async def cycling(hass, monkeypatch, cycle=True):
    _, ids = await scenes(hass, monkeypatch)
    r = await hass.services.async_call("scene_studio", "save_scene", {
        "name": "Cycling", "preset_id": DAYTIME, "targets": {"entity_id": LIGHTS},
        "daytime": {**ids, "cycle": cycle},
    }, blocking=True, return_response=True)
    return r["scene"]["id"]


async def step(hass, scene_id, direction="next", **extra):
    await hass.services.async_call("scene_studio", "step_time_of_day_scene",
                                   {"id": scene_id, "direction": direction, **extra}, blocking=True)
    await hass.async_block_till_done()


async def test_starting_again_goes_to_the_next_scene(hass: HomeAssistant, monkeypatch, userdata):
    auto = await cycling(hass, monkeypatch)
    set_phase(hass, monkeypatch, "day")
    seen = []
    for _ in range(4):
        await activate(hass, auto)
        seen.append(brightness(hass))
    assert seen == [250, 150, 20, 250]  # day, dusk, night, back to day
    assert auto not in runtime(hass).daytime.following()  # running, but does not change with the time of day


async def test_without_cycle_starting_again_keeps_the_scene(hass: HomeAssistant, monkeypatch, userdata):
    auto = await cycling(hass, monkeypatch, cycle=False)
    set_phase(hass, monkeypatch, "dusk")
    await activate(hass, auto)
    await activate(hass, auto)
    assert brightness(hass) == 150


async def test_step_action_next_and_previous(hass: HomeAssistant, monkeypatch, userdata):
    auto = await cycling(hass, monkeypatch, cycle=False)
    set_phase(hass, monkeypatch, "day")
    await step(hass, auto)  # not running yet: the scene of the current time of day
    assert brightness(hass) == 250
    await step(hass, auto, "previous")
    assert brightness(hass) == 20  # day -> night (wraps around)
    await step(hass, auto, "next")
    assert brightness(hass) == 250


async def test_a_later_start_is_not_cycling(hass: HomeAssistant, monkeypatch, userdata):
    auto = await cycling(hass, monkeypatch)
    set_phase(hass, monkeypatch, "day")
    await activate(hass, auto)
    await activate(hass, auto)
    assert brightness(hass) == 150
    monkeypatch.setattr(dm, "CYCLE_WINDOW", -1)  # the next start comes too late (e.g. a motion automation)
    await activate(hass, auto)
    assert brightness(hass) == 250


async def test_after_lights_off_it_starts_with_the_current_time_again(hass: HomeAssistant, monkeypatch, userdata):
    auto = await cycling(hass, monkeypatch)
    set_phase(hass, monkeypatch, "day")
    await activate(hass, auto)
    await activate(hass, auto)
    assert brightness(hass) == 150
    await hass.services.async_call("light", "turn_off", {"entity_id": LIGHTS}, blocking=True)
    await hass.async_block_till_done()
    await activate(hass, auto)
    assert brightness(hass) == 250


async def test_step_needs_a_time_of_day_scene(hass: HomeAssistant, monkeypatch, userdata):
    _, ids = await scenes(hass, monkeypatch)
    with pytest.raises(vol.Invalid):
        await step(hass, ids["day"])
