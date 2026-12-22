"""Things that go wrong or happen at the same time: they end cleanly and nothing is lost (4.7.1)."""

import asyncio
import io
import os
import time

import pytest
from PIL import Image
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .test_custom_presets import COLORS, JPEG, runtime, setup, userdata, ws  # noqa: F401
from .test_music_scenes import COVER, LIGHTS, MUSIC, PLAYER, PRESET, fake_lights, music, music_setup, player, save


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def call(hass, service, data=None, **kwargs):
    return await hass.services.async_call("scene_studio", service, data or {}, blocking=True, **kwargs)


def dynamic(hass):
    return runtime(hass).dynamic_scenes.get_all()


# --- music scenes: something happens while the cover is downloaded --------------------------------------

async def slow_music(hass, monkeypatch):
    """A music scene whose covers arrive when ``gate`` is set."""
    import custom_components.scene_studio.music_scenes as ms
    from custom_components.scene_studio.speakers import album_key

    await music_setup(hass, monkeypatch)
    gate = asyncio.Event()

    async def cover(self, scene_id, state):
        await gate.wait()
        self._colors[scene_id] = (album_key(state), COVER)
        return COVER

    monkeypatch.setattr(ms.MusicScenes, "_colors_from_cover", cover)
    player(hass, PLAYER, "playing")
    return gate, await save(hass, "Music", LIGHTS, PLAYER)


@pytest.mark.parametrize("interruption", ["stop_all", "stop_targets", "other_scene", "delete"])
async def test_a_music_scene_stopped_while_its_cover_loads_does_not_start(
        hass: HomeAssistant, monkeypatch, userdata, interruption):
    gate, scene_id = await slow_music(hass, monkeypatch)
    start = hass.async_create_task(call(hass, "activate_saved_scene", {"id": scene_id}))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert scene_id in music(hass)._starting
    if interruption == "stop_all":
        await call(hass, "stop_all_dynamic_scenes")
    elif interruption == "stop_targets":
        await call(hass, "stop_dynamic_scenes_for_targets", {"targets": {"entity_id": LIGHTS[0]}})
    elif interruption == "other_scene":
        await call(hass, "apply_preset", {"preset_id": PRESET, "targets": {"entity_id": LIGHTS}})
    else:
        await call(hass, "delete_saved_scene", {"id": scene_id})
    gate.set()
    await start
    await hass.async_block_till_done()
    assert scene_id not in music(hass).sessions
    lit = hass.states.get(LIGHTS[0]).state
    assert lit == ("on" if interruption == "other_scene" else "off")


async def test_a_running_music_scene_stopped_while_the_next_cover_loads(hass: HomeAssistant, monkeypatch, userdata):
    gate, scene_id = await slow_music(hass, monkeypatch)
    gate.set()
    await call(hass, "activate_saved_scene", {"id": scene_id})
    await hass.async_block_till_done()
    gate.clear()
    before = hass.states.get(LIGHTS[0])
    music(hass).sessions[scene_id].last_change -= 100
    player(hass, PLAYER, "playing", "Album 2")
    for _ in range(3):
        await asyncio.sleep(0)
    await call(hass, "stop_all_dynamic_scenes")
    gate.set()
    await hass.async_block_till_done()
    assert hass.states.get(LIGHTS[0]).last_updated == before.last_updated  # no colors of the new cover


async def test_starting_a_music_scene_several_times_leaves_no_listeners(hass: HomeAssistant, monkeypatch, userdata):
    import custom_components.scene_studio.music_scenes as ms
    from custom_components.scene_studio.speakers import album_key

    gate, scene_id = await slow_music(hass, monkeypatch)
    listening = []
    track = ms.async_track_state_change_event

    def counted(hass_, entities, action):
        unsub = track(hass_, entities, action)
        if sorted(entities) != LIGHTS:
            return unsub
        listening.append(1)

        def stop():
            listening.pop()
            unsub()
        return stop

    monkeypatch.setattr(ms, "async_track_state_change_event", counted)
    starts = [hass.async_create_task(call(hass, "activate_saved_scene", {"id": scene_id})) for _ in range(3)]
    await asyncio.sleep(0)
    gate.set()
    await asyncio.gather(*starts)
    await hass.async_block_till_done()
    assert scene_id in music(hass).sessions and len(listening) == 1
    await call(hass, "stop_all_dynamic_scenes")
    assert not listening


async def test_the_next_cover_keeps_the_brightness_of_an_expanded_group(hass: HomeAssistant, monkeypatch, userdata):
    await music_setup(hass, monkeypatch)
    hue = MockConfigEntry(domain="hue")
    hue.add_to_hass(hass)
    room = er.async_get(hass).async_get_or_create("light", "hue", "room", suggested_object_id="room", config_entry=hue)
    hass.states.async_set(room.entity_id, "on", {
        "is_hue_group": True, "entity_id": set(LIGHTS), "supported_color_modes": ["xy"]})
    player(hass, PLAYER, "playing")
    scene = (await call(hass, "save_scene", {
        "name": "Music", "preset_id": MUSIC, "targets": {"entity_id": room.entity_id}, "expand_groups": True,
        "light_brightness": {room.entity_id: 20}, "music": {"media_player": PLAYER},
    }, return_response=True))["scene"]
    await call(hass, "activate_saved_scene", {"id": scene["id"]})
    await hass.async_block_till_done()
    assert hass.states.get(LIGHTS[0]).attributes["brightness"] == 51
    music(hass).sessions[scene["id"]].last_change -= 100
    player(hass, PLAYER, "playing", "Album 2")
    await hass.async_block_till_done()
    assert hass.states.get(LIGHTS[0]).attributes["brightness"] == 51


# --- dynamic scenes -------------------------------------------------------------------------------------

async def test_a_static_scene_leaves_dynamic_scenes_on_excluded_lights_alone(
        hass: HomeAssistant, monkeypatch, userdata):
    fake_lights(hass, ["light.a", "light.b", "light.reading"])
    await setup(hass, monkeypatch)
    scene = (await call(hass, "save_scene", {
        "name": "Room", "preset_id": PRESET, "targets": {"entity_id": ["light.a", "light.b", "light.reading"]},
        "exclude": ["light.reading"]}, return_response=True))["scene"]
    for light in ("light.reading", "light.a"):
        await call(hass, "start_dynamic_scene", {"preset_id": PRESET, "targets": {"entity_id": light}, "interval": 60})
    await call(hass, "activate_saved_scene", {"id": scene["id"]})
    assert [s.parameters["light_entity_ids"] for s in dynamic(hass)] == [["light.reading"]]
    runtime(hass).dynamic_scenes.stop_all()


@pytest.mark.parametrize("per_light", [False, True])
async def test_a_dynamic_scene_ends_when_its_preset_is_deleted(
        hass: HomeAssistant, monkeypatch, userdata, hass_ws_client, per_light):
    import custom_components.scene_studio.dynamic_scenes as ds

    monkeypatch.setattr(ds, "MIN_INTERVAL", 0.02)
    monkeypatch.setattr(ds, "_pick", lambda value_range: 0.02)
    fake_lights(hass, ["light.a"])
    await setup(hass, monkeypatch)
    client = await hass_ws_client(hass)
    saved = await ws(client, {"type": "scene_studio/save_custom_preset", "name": "Mine", "bri": 200,
                              "lights": COLORS, "image": JPEG})
    preset_id = saved["result"]["preset"]["id"]
    timing = {"interval_min": 1, "interval_max": 2} if per_light else {}
    await call(hass, "start_dynamic_scene", {
        "preset_id": preset_id, "targets": {"entity_id": "light.a"}, "interval": 0, **timing})
    await asyncio.sleep(0.05)
    assert len(dynamic(hass)) == 1
    assert (await ws(client, {"type": "scene_studio/delete_custom_preset", "preset_id": preset_id}))["success"]
    await asyncio.sleep(0.1)
    assert dynamic(hass) == []


async def test_an_interval_of_zero_does_not_flood_the_lights(hass: HomeAssistant, monkeypatch, userdata):
    fake_lights(hass, ["light.a"])
    await setup(hass, monkeypatch)
    sent = []
    hass.bus.async_listen("call_service", lambda event: sent.append(1) if event.data["domain"] == "light" else None)
    await call(hass, "start_dynamic_scene", {"preset_id": PRESET, "targets": {"entity_id": "light.a"}, "interval": 0})
    await asyncio.sleep(0.1)
    runtime(hass).dynamic_scenes.stop_all()
    assert len(sent) == 1


# --- own presets ----------------------------------------------------------------------------------------

async def test_presets_saved_at_the_same_time_are_all_kept(
        hass: HomeAssistant, monkeypatch, userdata, hass_ws_client):
    import custom_components.scene_studio.custom_presets as cp

    await setup(hass, monkeypatch)
    read = cp._read

    def slow_read():
        data = read()
        time.sleep(0.02)
        return data

    monkeypatch.setattr(cp, "_read", slow_read)
    clients = [await hass_ws_client(hass) for _ in range(3)]
    results = await asyncio.gather(*(
        ws(client, {"type": "scene_studio/save_custom_preset", "name": f"P{i}", "bri": 200, "lights": COLORS,
                    "image": JPEG}) for i, client in enumerate(clients)))
    assert all(r["success"] for r in results)
    assert sorted(p["name"] for p in read()["presets"]) == ["P0", "P1", "P2"]


async def test_a_rejected_change_keeps_the_picture(hass: HomeAssistant, monkeypatch, userdata):
    import custom_components.scene_studio.custom_presets as cp

    await setup(hass, monkeypatch)
    cp.set_override(PRESET, JPEG, None)
    picture = cp._read()["overrides"][PRESET]["img"]

    def unchanged():
        return (cp._read()["overrides"][PRESET]["img"] == picture
                and os.listdir(cp.USER_IMG_DIR) == [picture.removeprefix(cp.USER_IMG_PREFIX)])

    with pytest.raises(cp.CustomPresetError):
        cp.set_override(PRESET, JPEG, [{"x": 5, "y": 5}])
    assert unchanged()

    write = cp._write

    def disk_full(data):
        raise OSError("disk full")

    monkeypatch.setattr(cp, "_write", disk_full)
    with pytest.raises(OSError):
        cp.set_override(PRESET, JPEG, None)
    assert unchanged()
    monkeypatch.setattr(cp, "_write", write)
    cp.set_override(PRESET, JPEG, None)
    assert len(os.listdir(cp.USER_IMG_DIR)) == 1 and not unchanged()  # replaced, the old one is gone


# --- pictures with many pixels --------------------------------------------------------------------------

def _picture(fmt, size):
    out = io.BytesIO()
    Image.new("RGB", size, (220, 20, 30)).save(out, fmt)
    return out.getvalue()


def test_a_picture_with_too_many_pixels_is_not_decoded(monkeypatch):
    from custom_components.scene_studio import pictures
    from custom_components.scene_studio.cover_colors import extract_cover_palette
    from custom_components.scene_studio.spatial import field_from_bytes

    monkeypatch.setattr(pictures, "MAX_PIXELS", 100_000)
    assert pictures.open_rgb(_picture("PNG", (300, 300)), 96).size == (300, 300)
    big = _picture("PNG", (400, 400))
    with pytest.raises(pictures.PictureTooLarge):
        extract_cover_palette(big)
    assert field_from_bytes(big) is None
    # a large photo (JPEG) is decoded smaller instead
    photo = pictures.open_rgb(_picture("JPEG", (1600, 1600)), 96)
    assert 96 <= photo.width <= 316
