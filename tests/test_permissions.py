"""Services respect what a user may control, and lights see who started a scene (4.8)."""

import pytest

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized

from .test_custom_presets import runtime, setup, userdata  # noqa: F401
from .test_music_scenes import PRESET

LIGHTS = ["light.a", "light.b"]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
async def home(hass: HomeAssistant, monkeypatch, userdata):
    """Lights whose commands are recorded, a saved scene, and users by group."""
    commands = []

    async def record(call):
        commands.append(call)

    for service in ("turn_on", "turn_off"):
        hass.services.async_register("light", service, record)
    for light in LIGHTS:
        hass.states.async_set(light, "on", {"supported_color_modes": ["xy"]})
    await setup(hass, monkeypatch)
    scene = (await hass.services.async_call("scene_studio", "save_scene", {
        "name": "Room", "preset_id": PRESET, "targets": {"entity_id": LIGHTS}}, blocking=True, return_response=True))["scene"]
    return commands, scene["id"]


async def user(hass, group):
    if not await hass.auth.async_get_users():
        await hass.auth.async_create_user("owner")  # the first user owns Home Assistant and may do everything
    return Context(user_id=(await hass.auth.async_create_user(group, group_ids=[f"system-{group}"])).id)


CHANGES = {
    "apply_preset": {"preset_id": PRESET, "targets": {"entity_id": LIGHTS}},
    "start_dynamic_scene": {"preset_id": PRESET, "targets": {"entity_id": LIGHTS}, "interval": 60},
    "stop_dynamic_scenes_for_targets": {"targets": {"entity_id": LIGHTS}},
    "stop_all_dynamic_scenes": {},
    "save_scene": {"name": "New", "preset_id": PRESET, "targets": {"entity_id": LIGHTS}},
    "activate_saved_scene": {"id": None},
    "delete_saved_scene": {"id": None},
}


@pytest.mark.parametrize("service", CHANGES)
async def test_a_user_with_read_access_changes_nothing(hass: HomeAssistant, home, service):
    commands, scene_id = home
    data = {key: value or scene_id if key == "id" else value for key, value in CHANGES[service].items()}
    with pytest.raises(Unauthorized):
        await hass.services.async_call("scene_studio", service, data, blocking=True,
                                       context=await user(hass, "read-only"))
    await hass.async_block_till_done()
    assert not commands
    assert [s["name"] for s in runtime(hass).saved_scenes.get_all()] == ["Room"]
    assert not runtime(hass).dynamic_scenes.get_all()


@pytest.mark.parametrize("service", CHANGES)
async def test_normal_users_can_do_everything_as_before(hass: HomeAssistant, home, service):
    _commands, scene_id = home
    data = {key: value or scene_id if key == "id" else value for key, value in CHANGES[service].items()}
    await hass.services.async_call("scene_studio", service, data, blocking=True, context=await user(hass, "users"))
    runtime(hass).dynamic_scenes.stop_all()


async def test_the_lights_see_who_started_a_scene(hass: HomeAssistant, home):
    commands, scene_id = home
    context = await user(hass, "users")
    await hass.services.async_call("scene_studio", "activate_saved_scene", {"id": scene_id}, blocking=True, context=context)
    await hass.async_block_till_done()
    assert len(commands) == 2 and all(c.context.user_id == context.user_id for c in commands)


async def test_automations_have_no_user_and_need_no_permission(hass: HomeAssistant, home):
    commands, scene_id = home
    await hass.services.async_call("scene_studio", "activate_saved_scene", {"id": scene_id}, blocking=True, context=Context())
    await hass.async_block_till_done()
    assert len(commands) == 2


async def test_an_optional_light_joins_with_all_settings_of_the_scene(hass: HomeAssistant, home, monkeypatch):
    """The setting gradient: false was lost for lights that join later (fixed with LightOptions)."""
    commands, _scene_id = home
    gradients = []

    async def gradient(entity_id, *_args):
        gradients.append(entity_id)
        return True

    monkeypatch.setattr(runtime(hass).gradient, "is_gradient", lambda entity_id: entity_id == "light.b")
    monkeypatch.setattr(runtime(hass).gradient, "async_apply", gradient)
    hass.states.async_set("light.b", "off", {"supported_color_modes": ["xy"]})
    await hass.services.async_call("scene_studio", "apply_preset", {
        "preset_id": PRESET, "targets": {"entity_id": LIGHTS}, "optional": ["light.b"], "gradient": False,
        "saturation": 40}, blocking=True)
    commands.clear()
    hass.states.async_set("light.b", "on", {"supported_color_modes": ["xy"]})
    await hass.async_block_till_done()
    assert not gradients and [c.data["entity_id"] for c in commands] == ["light.b"]


def test_options_from_the_data_of_a_scene():
    from custom_components.scene_studio.options import LightOptions
    from custom_components.scene_studio.saved_scenes import SCENE_SETTING_KEYS

    assert LightOptions.from_data({}) == LightOptions()
    options = LightOptions.from_data({"gradient": False, "saturation": 0, "brightness": None, "name": "x"})
    assert options.gradient is False and options.saturation == 0 and options.brightness is None
    # every option can be saved with a scene
    assert set(LightOptions.__dataclass_fields__) <= set(SCENE_SETTING_KEYS)
