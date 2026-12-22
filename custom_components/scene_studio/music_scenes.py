# Added by andrejem (2026): music scenes. A saved scene with the preset "Music" takes its colors from
# the album cover of a speaker (the one in the scene's room unless chosen). Selecting the scene
# activates it - until a cover is known nothing changes. It can also start by itself when music
# starts. When the music stops (or moves on to another room), the lights return to their state before.
# Covers are downloaded with a size limit; certificates are only skipped for Home Assistant itself.
# Modified by firepinn (2026): restoring the lights switches WLED segments that show a gradient to Solid
# (option wled_gradients, GradientLights.one_color_effect), except lights whose effect rules restored a
# non-gradient effect from before (_end_rule_effects returns them).

from __future__ import annotations

import asyncio
import contextvars
import functools
import logging
import time
from dataclasses import dataclass, field, replace

from homeassistant.components.light import EFFECT_OFF
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.network import get_url

from .spatial import field_from_bytes
from .const import (
    ATTR_EXCLUDE,
    ATTR_KEEP_GROUPS,
    ATTR_LIGHT_POWER,
    ATTR_OPTIONAL,
    ATTR_SCENE_PRESET_ID,
    ATTR_TARGETS,
    DOMAIN,
    MEDIA_PLAYER_ANY,
    MUSIC_PRESET_ID,
    SERVICE_APPLY_PRESET,
    SERVICE_STOP_DYNAMIC_SCENES_FOR_TARGETS,
)
from .file_utils import RUNTIME_PRESETS
from .data import find_data
from .light_snapshot import async_restore, take_snapshot
from .options import LightOptions
from .presets import apply_preset, is_onoff_light
from .optional_lights import split_optional
from .saved_scenes import build_service_call
from .cover_colors import extract_cover_palette
from .cover_rules import group_of, lamp_colors, match
from .speakers import Speakers, album_key, track_key
from .wled import apply_light_presets, is_wled
from .util import area_of_entity, ensure_list, lights_of_targets, member_entity_ids, resolve_entity_ids

_LOGGER = logging.getLogger(__name__)

ATTR_MUSIC = "music"
AUTO_START_NEVER = "never"
AUTO_START_FOLLOW = "follow"  # only while a music scene is active in another room
AUTO_START_ALWAYS = "always"
AUTO_START_OPTIONS = (AUTO_START_NEVER, AUTO_START_FOLLOW, AUTO_START_ALWAYS)

STOP_DELAY = 30  # seconds without music before the lights return (track changes, hand-overs)
MIN_CHANGE_INTERVAL = 5  # seconds: skipping through tracks does not make the lights flicker
# lights of a music scene turned off (e.g. by a motion light): if they come back on within this time
# while the music still plays, the scene continues with the current cover
WAKE_WINDOW = 30 * 60
COVER_TRANSITION = 3
TRACK_TRANSITION = 2  # new track, same cover: the colors move to other lamps
MAX_COVER_BYTES = 10 * 1024 * 1024  # album covers are a few hundred kB

# Set while the music scene manager calls services itself, so it does not end its own session
_INTERNAL = contextvars.ContextVar("scene_studio_music_internal", default=False)


# a dark cover without colors (3.6): white light, dimmed to this part of the scene brightness
DARK_DIM = 0.4


def runtime_preset_id(scene_id: str) -> str:
    return f"music_{scene_id}"


def is_music_scene(scene: dict | None) -> bool:
    return bool(scene) and (scene.get(ATTR_SCENE_PRESET_ID) == MUSIC_PRESET_ID or bool(scene.get(ATTR_MUSIC)))


@dataclass
class MusicSession:
    scene_id: str
    media_player: str | None
    lights: list[str]
    snapshot: dict[str, dict]
    applied: bool = False  # colors are on the lights (only then there is something to restore)
    album: str | None = None
    track: str | None = None
    last_change: float = 0.0
    stop_timer: object | None = None
    change_timer: object | None = None
    unsub_lights: object | None = field(default=None, repr=False)
    # effects by cover color (4.0): what each light with a matching rule shows right now, the color
    # group it had with the last cover, and its effect from before the first rule
    # option "keep_on" (4.1): the music stopped, the lights stay as they are until it plays again
    waiting: bool = False
    fx: dict = field(default_factory=dict)
    groups: dict = field(default_factory=dict)
    fx_before: dict = field(default_factory=dict)


class MusicScenes:
    """Runs music scenes: cover colors, auto start, return to the state before."""

    def __init__(self, hass: HomeAssistant, store, dynamic_scene_manager):
        self.hass = hass
        self.speakers = Speakers(hass)
        self.store = store
        self.manager = dynamic_scene_manager
        self.sessions: dict[str, MusicSession] = {}
        # scene_id -> (snapshot before the music, unsub light listener, unsub expiry timer)
        self._sleeping: dict[str, tuple[dict, object, object]] = {}
        self._colors: dict[str, tuple[str | None, list]] = {}  # scene_id -> (album, colors)
        self._pools: dict[str, dict] = {}  # scene_id -> main and accent colors of that cover, focus used
        # scene_id -> lights of the activation that is waiting for its cover (up to 10 s). It goes on only
        # while its entry is still here: stopping, another scene or a newer activation removes it.
        self._starting: dict[str, list[str]] = {}
        self._unsub_players = None
        self._unsub_store = store.add_listener(self._on_store_change)
        # The speaker of a room can change when a scene or a speaker is moved to another room
        self._unsub_registry = hass.bus.async_listen(
            er.EVENT_ENTITY_REGISTRY_UPDATED, self._on_registry_change
        )
        # A scene of Home Assistant (scene.turn_on, scene.apply) on these lights ends a music scene
        self._unsub_services = hass.bus.async_listen(
            EVENT_CALL_SERVICE, self._on_service_call, event_filter=self._is_scene_call
        )
        self._stopped_at: dict[str, float] = {}  # media player -> when it last stopped playing
        self._dismissed: set[str] = set()  # scenes ended by hand: no auto start until the music paused
        # time of day scenes that follow the phase end the same way (set by the integration)
        self.also_release = None
        self._subscribe_players()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def is_internal() -> bool:
        return _INTERNAL.get()

    def _music_scenes(self) -> list[dict]:
        return [s for s in self.store.get_all() if is_music_scene(s)]

    @staticmethod
    def _is_any(scene: dict) -> bool:
        return (scene.get(ATTR_MUSIC) or {}).get("media_player") == MEDIA_PLAYER_ANY

    def _player_of(self, scene: dict) -> str | None:
        chosen = (scene.get(ATTR_MUSIC) or {}).get("media_player")
        if chosen == MEDIA_PLAYER_ANY:
            session = self.sessions.get(scene["id"])
            if session is not None and session.media_player and self.speakers.has_cover(session.media_player):
                return session.media_player
            return self.speakers.playing_candidate() or (session.media_player if session else None)
        if chosen:
            return chosen
        return self.speakers.in_area(self._scene_area(scene))

    def _scene_area(self, scene: dict) -> str | None:
        """Room of the scene entity, otherwise the (first) room of its lights."""
        registry = er.async_get(self.hass)
        entity_id = registry.async_get_entity_id("scene", DOMAIN, f"saved_scene_{scene['id']}")
        entry = registry.async_get(entity_id) if entity_id else None
        if entry is not None and entry.area_id:
            return entry.area_id
        targets = scene.get(ATTR_TARGETS) or {}
        areas = ensure_list(targets.get("area_id"))
        if areas:
            return areas[0]
        for light in self._scene_lights(scene):
            area = area_of_entity(self.hass, light)
            if area:
                return area
        return None

    def _scene_lights(self, scene: dict) -> list[str]:
        targets = scene.get(ATTR_TARGETS) or {}
        lights = lights_of_targets(
            self.hass, targets, scene.get(ATTR_EXCLUDE), scene.get(ATTR_KEEP_GROUPS),
            expand_groups=scene.get("expand_groups", False),
        )
        base, _on, optional = split_optional(
            self.hass, lights, scene.get(ATTR_OPTIONAL), scene.get(ATTR_KEEP_GROUPS),
            expand_groups=scene.get("expand_groups", False), targets=targets, exclude=scene.get(ATTR_EXCLUDE))
        return list(dict.fromkeys(base + optional))

    def _is_on(self, entity_id: str) -> bool:
        state = self.hass.states.get(entity_id)
        return state is not None and state.state == "on"

    def _set_runtime_preset(self, scene: dict, colors: list, preset_id: str | None = None) -> str:
        preset_id = preset_id or runtime_preset_id(scene["id"])
        preset = {
            "id": preset_id,
            "name": scene.get("name", "Music"),
            "bri": 255,
            "lights": [{"x": x, "y": y} for x, y in colors],
        }
        # main and accent lights (3.6): they take their colors from their own part of the cover colors
        roles = (scene.get(ATTR_MUSIC) or {}).get("roles") or {}
        pools = self._pools.get(scene.get("id"))
        if roles and pools:
            preset["roles"] = dict(roles)
            preset["pools"] = pools
        if pools and pools.get("dim"):
            preset["dim"] = pools["dim"]  # dark cover without colors: white, but dimmed
        if pools and pools.get("field"):
            preset["field"] = pools["field"]
        RUNTIME_PRESETS[preset_id] = preset
        return preset_id

    def get_state(self) -> dict:
        return {
            scene_id: {
                "media_player": s.media_player,
                "album": s.album,
                "colors": RUNTIME_PRESETS.get(runtime_preset_id(scene_id), {}).get("lights", []),
                "stopping": s.stop_timer is not None,
                "waiting": s.waiting,
                # effects by cover color (4.0): the color group per light with rules, and what it shows
                "groups": dict(s.groups),
                "effects": {entity_id: action.get("preset") or action.get("effect") for entity_id, action in s.fx.items()},
            }
            for scene_id, s in self.sessions.items()
        }

    # ------------------------------------------------------------------ subscriptions
    @callback
    def _on_store_change(self, scene_id, scene):
        if scene is None or not is_music_scene(scene):
            session = self.sessions.get(scene_id)
            if session is not None:
                self._drop(scene_id)
            self._starting.pop(scene_id, None)
            RUNTIME_PRESETS.pop(runtime_preset_id(scene_id), None)
        self._subscribe_players()

    @callback
    def _on_registry_change(self, event: Event):
        entity_id = event.data.get("entity_id", "")
        if entity_id.startswith(("scene.", "media_player.")):
            self._subscribe_players()

    def _subscribe_players(self):
        if self._unsub_players is not None:
            self._unsub_players()
            self._unsub_players = None
        scenes = self._music_scenes()
        players = {p for p in (self._player_of(s) for s in scenes) if p}
        if any(self._is_any(s) for s in scenes):
            players.update(self.speakers.candidates())
        players = sorted(players)
        if players:
            self._unsub_players = async_track_state_change_event(self.hass, players, self._on_player)

    def _watch_lights(self, session: MusicSession):
        if session.unsub_lights is not None:
            session.unsub_lights()
        session.unsub_lights = async_track_state_change_event(
            self.hass, session.lights, functools.partial(self._on_light, session.scene_id)
        )

    @callback
    def _on_light(self, scene_id: str, event: Event):
        session = self.sessions.get(scene_id)
        if session is None or self.is_internal() or not session.applied:
            return
        if not any(self._is_on(entity_id) for entity_id in session.lights):
            # Lights turned off by hand (or by a motion light): the music scene ends. Only with the
            # option "resume" it pauses instead and continues with the current cover when the lights
            # come back on soon while the music plays.
            scene = self.store.get(scene_id)
            if scene is not None and (scene.get(ATTR_MUSIC) or {}).get("resume", False):
                _LOGGER.debug("Music scene %s paused, all lights off", scene_id)
                self._sleep(session)
            self._dismissed.add(scene_id)
            self._drop(scene_id)
            self._stop_loop(scene_id)

    def _sleep(self, session: MusicSession):
        self._wake_cancel(session.scene_id)
        unsub_lights = async_track_state_change_event(
            self.hass, session.lights, functools.partial(self._on_sleeping_light, session.scene_id)
        )
        unsub_timer = async_call_later(
            self.hass, WAKE_WINDOW, functools.partial(self._wake_expired, session.scene_id)
        )
        self._sleeping[session.scene_id] = (session.snapshot, unsub_lights, unsub_timer)

    def _wake_cancel(self, scene_id: str):
        entry = self._sleeping.pop(scene_id, None)
        if entry is not None:
            for unsub in entry[1:]:
                unsub()

    @callback
    def _wake_expired(self, scene_id: str, _now=None):
        entry = self._sleeping.pop(scene_id, None)
        if entry is not None:
            entry[1]()

    @callback
    def _on_sleeping_light(self, scene_id: str, event: Event):
        new = event.data.get("new_state")
        if self.is_internal() or new is None or new.state != "on" or scene_id in self.sessions:
            return
        snapshot = self._sleeping[scene_id][0] if scene_id in self._sleeping else {}
        self._wake_cancel(scene_id)
        scene = self.store.get(scene_id)
        if scene is None or not is_music_scene(scene):
            return
        player = self._player_of(scene)
        if not player or not self.speakers.playing(player):
            return  # no music anymore: the lights stay as they were turned on
        _LOGGER.debug("Music scene %s continues, lights back on", scene_id)
        self.hass.async_create_task(self._wake(scene, snapshot))

    async def _wake(self, scene: dict, snapshot: dict):
        await self.async_activate(scene)
        session = self.sessions.get(scene["id"])
        if session is not None and snapshot:
            session.snapshot = snapshot  # at the end of the music: the state before the music

    @callback
    def _on_player(self, event: Event):
        player = event.data["entity_id"]
        old = event.data.get("old_state")
        new = event.data.get("new_state")
        was_playing = old is not None and old.state == "playing"
        playing = new is not None and new.state == "playing"
        # A music scene that was ended by hand stays off while this music goes on: it may start by
        # itself again only after a real break. Many players leave "playing" for a moment between two
        # tracks, which would otherwise count as "music starts".
        stopped_at = self._stopped_at.get(player)
        after_break = stopped_at is None or time.monotonic() - stopped_at >= STOP_DELAY
        if was_playing and not playing:
            self._stopped_at[player] = time.monotonic()

        for scene in self._music_scenes():
            session = self.sessions.get(scene["id"])
            if self._is_any(scene):
                if player not in self.speakers.candidates():
                    continue
                if not self.speakers.has_cover(player) and (session is None or session.media_player != player):
                    continue  # e.g. TV sound on a Sonos: no cover, no colors
                if session is not None and session.media_player != player:
                    if not self.speakers.has_cover(session.media_player):
                        # the speaker of the scene went quiet, another one plays: follow it
                        session.media_player = player
                        session.album = session.track = None
                    else:
                        continue
                elif session is None and not playing:
                    continue
            elif self._player_of(scene) != player:
                continue
            if session is not None:
                if playing:
                    if session.stop_timer is not None:
                        session.stop_timer()
                        session.stop_timer = None
                    if album_key(new) != session.album or track_key(new) != session.track:
                        self._schedule_cover(scene)
                elif was_playing and session.stop_timer is None:
                    session.stop_timer = async_call_later(
                        self.hass, STOP_DELAY, functools.partial(self._stop_after_music, scene["id"])
                    )
            elif playing and not was_playing:
                if scene["id"] in self._dismissed:
                    if not after_break:
                        continue
                    self._dismissed.discard(scene["id"])
                if self._may_auto_start(scene):
                    self.hass.async_create_task(self.async_activate(scene))

    # ------------------------------------------------------------------ auto start
    def _may_auto_start(self, scene: dict) -> bool:
        music = scene.get(ATTR_MUSIC) or {}
        mode = music.get("auto_start", AUTO_START_NEVER)
        if mode == AUTO_START_NEVER:
            return False
        if mode == AUTO_START_FOLLOW and not any(sid != scene["id"] for sid in self.sessions):
            return False
        if not music.get("when_on", False):
            if any(self._is_on(entity_id) for entity_id in self._scene_lights(scene)):
                return False
        # Only one music scene per media player starts by itself
        for other in self._music_scenes():
            if other["id"] in self.sessions and self._player_of(other) == self._player_of(scene):
                return False
        return True

    # ------------------------------------------------------------------ activate / stop
    async def async_activate(self, scene: dict, context: Context | None = None) -> None:
        """Start (or re-select) a music scene."""
        scene_id = scene["id"]
        self._wake_cancel(scene_id)
        self._dismissed.discard(scene_id)
        player = self._player_of(scene)
        lights = self._scene_lights(scene)
        previous = self.sessions.get(scene_id)
        snapshot = take_snapshot(self.hass, scene, lights)
        if previous is not None:
            snapshot.update({entity_id: saved for entity_id, saved in previous.snapshot.items() if entity_id in snapshot})
            self._cancel_timers(previous)
        # Another music scene on these lights hands over: its state from before the music is kept
        for other_id, other_lights in list(self._starting.items()):
            if other_id != scene_id and set(other_lights) & set(lights):
                self._starting.pop(other_id)
        for other_id, other in list(self.sessions.items()):
            if other_id != scene_id and set(other.lights) & set(lights):
                if previous is None:
                    snapshot = {
                        **snapshot,
                        **{k: v for k, v in other.snapshot.items() if k in snapshot},
                    }
                self._drop(other_id)

        session = MusicSession(scene_id, player, lights, snapshot)
        if previous is not None:
            session.fx, session.groups, session.fx_before = previous.fx, previous.groups, previous.fx_before
        cached_album, cached_colors = self._colors.get(scene_id, (None, None))
        state = self.hass.states.get(player) if player else None
        album = album_key(state) if self.speakers.playing(player) else cached_album
        colors = cached_colors if album == cached_album else None
        focus = (scene.get(ATTR_MUSIC) or {}).get("focus", 100)
        if colors is not None and self._pools.get(scene_id, {}).get("focus", 100) != focus:
            colors = None  # the color choice of the scene was changed: read the cover again
        if colors is None and self.speakers.playing(player):
            self._starting[scene_id] = lights  # this very list marks this activation
            try:
                colors = await self._colors_from_cover(scene_id, state)
            finally:
                current = self._starting.get(scene_id) is lights
                if current:
                    self._starting.pop(scene_id)
            if not current:
                _LOGGER.debug("Music scene %s was stopped or started again while its cover was read", scene["name"])
                return
        else:
            self._starting.pop(scene_id, None)  # replaces an activation that still waits
        session.album = album
        session.track = track_key(state) if self.speakers.playing(player) else None
        session.last_change = time.monotonic()
        session.applied = previous is not None and previous.applied
        self._drop(scene_id)  # timers and listeners of the session it replaces
        self.sessions[scene_id] = session
        self._watch_lights(session)
        if colors:
            await self._start_lights(scene, session, colors, context=context)
        _LOGGER.debug("Music scene %s selected (%s)", scene["name"], "cover colors" if colors else "waiting for a cover")

    async def _start_lights(self, scene: dict, session: MusicSession, colors: list, *, apply_power: bool = True,
                            context: Context | None = None) -> None:
        """Put the cover colors on the lights of the scene (static or dynamic, like any scene)."""
        preset_id = self._set_runtime_preset(scene, colors)
        service, data = build_service_call(scene)
        data[ATTR_SCENE_PRESET_ID] = preset_id
        if not apply_power:
            data.pop(ATTR_LIGHT_POWER, None)
        # lights with a rule for this cover color show their effect and leave the scene meanwhile
        actions = self._rule_actions(scene, session)
        rest = [entity_id for entity_id in session.lights if entity_id not in actions]
        if actions:
            data[ATTR_EXCLUDE] = list(dict.fromkeys(ensure_list(data.get(ATTR_EXCLUDE)) + list(actions)))
        token = _INTERNAL.set(True)
        try:
            await self._end_rule_effects(session, [entity_id for entity_id in session.fx if entity_id not in actions])
            if service == SERVICE_APPLY_PRESET or not rest:
                await self.hass.services.async_call(
                    DOMAIN, SERVICE_STOP_DYNAMIC_SCENES_FOR_TARGETS, {ATTR_TARGETS: {"entity_id": session.lights}},
                    blocking=True, context=context,
                )
            if rest:
                await self.hass.services.async_call(DOMAIN, service, data, blocking=True, context=context)
            await self._apply_rule_actions(session, actions)
        finally:
            _INTERNAL.reset(token)
        session.applied = True

    # ------------------------------------------------------------------ effects by cover color (4.0)
    def _rule_actions(self, scene: dict, session: MusicSession) -> dict:
        """{light: {"effect" | "preset": name, "color": xy}} for the lights whose rule matches the cover."""
        rules = (scene.get(ATTR_MUSIC) or {}).get("color_rules") or {}
        pools = self._pools.get(scene["id"])
        colors = self._colors.get(scene["id"], (None, None))[1]
        if not rules or not pools or not colors:
            return {}
        off = {entity_id for entity_id, value in (scene.get("light_brightness") or {}).items() if value == 0}
        optional = set(ensure_list(scene.get(ATTR_OPTIONAL)))
        lamps = [
            entity_id for entity_id in session.lights
            if rules.get(entity_id) and entity_id not in off and (entity_id not in optional or self._is_on(entity_id))
            and not is_onoff_light(self.hass.states.get(entity_id))
        ]
        roles = (scene.get(ATTR_MUSIC) or {}).get("roles") or {}
        neutral = "dark" if pools.get("dim") else None
        actions, groups = {}, {}
        for entity_id, color in lamp_colors(lamps, roles, pools.get("main") or [], pools.get("accent") or [], colors).items():
            groups[entity_id] = group_of(color, neutral, session.groups.get(entity_id))
            rule = match(rules[entity_id], groups[entity_id])
            if rule is None:
                continue
            state = self.hass.states.get(entity_id)
            if rule.get("preset"):
                actions[entity_id] = {"preset": rule["preset"]}
            elif state is not None and rule["effect"] in (state.attributes.get("effect_list") or []):
                # WLED effects are drawn in the color of the light: they take the cover color
                actions[entity_id] = {"effect": rule["effect"], **({"color": color} if is_wled(self.hass, entity_id) else {})}
        session.groups = groups
        return actions

    async def _apply_rule_actions(self, session: MusicSession, actions: dict) -> None:
        for entity_id, action in actions.items():
            if session.fx.get(entity_id) == action:
                continue
            state = self.hass.states.get(entity_id)
            if entity_id not in session.fx_before:
                session.fx_before[entity_id] = state.attributes.get("effect") if state is not None else None
            if action.get("preset"):
                left = await apply_light_presets(self.hass, {entity_id: action["preset"]}, [entity_id])
                if left:
                    continue  # the device does not have this preset (any more)
            else:
                data = {"entity_id": entity_id, "effect": action["effect"]}
                if action.get("color"):
                    data["xy_color"] = list(action["color"])
                await self.hass.services.async_call("light", "turn_on", data, blocking=False)
            session.fx[entity_id] = action

    async def _end_rule_effects(self, session: MusicSession, entity_ids: list) -> set:
        """These lights go back to plain colors: the effect from before the first rule returns
        (for WLED e.g. "Solid"), else the standard "off" where the light knows it.

        The gradient effect of a gradient lamp (WLED Palette, option wled_gradients) is not given back:
        the music may have shown its gradient before the rule, and the caller sets the effect itself
        (the scene, or Solid when the lights are restored). Returns the lights that got an effect back."""
        runtime = find_data(self.hass)
        restored = set()
        for entity_id in entity_ids:
            session.fx.pop(entity_id, None)
            before = session.fx_before.pop(entity_id, None)
            state = self.hass.states.get(entity_id)
            effects = (state.attributes.get("effect_list") or []) if state is not None else []
            effect = before if before in effects else (EFFECT_OFF if EFFECT_OFF in effects else None)
            if runtime is not None and effect is not None and effect == runtime.gradient.gradient_effect(entity_id):
                effect = None
            if effect is not None and self._is_on(entity_id):
                await self.hass.services.async_call(
                    "light", "turn_on", {"entity_id": entity_id, "effect": effect}, blocking=False)
                restored.add(entity_id)
        return restored

    async def async_adhoc_preset(self, targets: dict, *, expand_groups: bool = False) -> str | None:
        """Preset "Music" applied directly (presets tab, automations): the current cover of the
        speaker in the room of these lights. None if no music is playing there."""
        lights = lights_of_targets(self.hass, targets, expand_groups=expand_groups)
        areas = ensure_list(targets.get("area_id")) or [a for a in (area_of_entity(self.hass, l) for l in lights) if a]
        for area in dict.fromkeys(areas):
            player = self.speakers.in_area(area)
            if player and self.speakers.playing(player):
                colors = await self._colors_from_cover(f"adhoc_{player}", self.hass.states.get(player))
                if colors:
                    return self._set_runtime_preset({"name": "Music"}, colors, f"music_adhoc_{player}")
        return None

    async def _colors_from_cover(self, scene_id: str, state) -> list | None:
        picture = state.attributes.get("entity_picture") if state is not None else None
        if not picture:
            return None
        album = album_key(state)
        try:
            if picture.startswith("http"):
                # a cover on the internet: certificates are checked
                url = picture
                session = async_get_clientsession(self.hass)
            else:
                # Home Assistant's own media player proxy, reached on the internal URL, which
                # often has a self-signed certificate
                url = get_url(self.hass, prefer_external=False, allow_ip=True) + picture
                session = async_get_clientsession(self.hass, verify_ssl=False)
            async with asyncio.timeout(10):
                response = await session.get(url)
                response.raise_for_status()
                if int(response.headers.get("Content-Length") or 0) > MAX_COVER_BYTES:
                    raise ValueError("cover too large")
                chunks, size = [], 0
                async for chunk in response.content.iter_chunked(65536):
                    size += len(chunk)
                    if size > MAX_COVER_BYTES:
                        raise ValueError("cover too large")
                    chunks.append(chunk)
                data = b"".join(chunks)
            scene = self.store.get(scene_id)
            focus = (scene.get(ATTR_MUSIC) or {}).get("focus", 100) if scene else 100
            palette = await self.hass.async_add_executor_job(extract_cover_palette, data, focus)
        except Exception as err:  # noqa: BLE001 - no cover colors, the preset stays
            _LOGGER.warning("Cover of %s could not be read: %s", state.entity_id, err)
            return None
        if not palette:
            return None
        self._colors[scene_id] = (album, palette["colors"])
        self._pools[scene_id] = {
            "main": palette["main"], "accent": palette["accent"], "focus": focus,
            "dim": DARK_DIM if palette.get("neutral") == "dark" else None,
        }
        if scene and scene.get("spatial") and not palette.get("neutral"):
            # room canvas (4.0): the cover lies over the room, left on the cover is left in the room
            self._pools[scene_id]["field"] = await self.hass.async_add_executor_job(field_from_bytes, data)
        return palette["colors"]

    def _schedule_cover(self, scene: dict):
        session = self.sessions.get(scene["id"])
        if session is None:
            return
        wait = MIN_CHANGE_INTERVAL - (time.monotonic() - session.last_change)
        if session.change_timer is not None:
            return  # a change is already planned and will read the newest cover
        if wait <= 0:
            self.hass.async_create_task(self._change_cover(scene["id"]))
        else:
            session.change_timer = async_call_later(
                self.hass, wait, functools.partial(self._change_cover_later, scene["id"])
            )

    @callback
    def _change_cover_later(self, scene_id: str, _now=None):
        session = self.sessions.get(scene_id)
        if session is not None:
            session.change_timer = None
        self.hass.async_create_task(self._change_cover(scene_id))

    async def _change_cover(self, scene_id: str):
        session = self.sessions.get(scene_id)
        scene = self.store.get(scene_id)
        if session is None or scene is None:
            return
        session.change_timer = None
        if not self.speakers.playing(session.media_player):
            return
        state = self.hass.states.get(session.media_player)
        album, track = album_key(state), track_key(state)
        if album == session.album and track == session.track:
            return
        new_cover = album != session.album
        session.album, session.track = album, track
        session.last_change = time.monotonic()
        preset_id = runtime_preset_id(scene_id)
        if new_cover:
            colors = await self._colors_from_cover(scene_id, state)
            if self.sessions.get(scene_id) is not session:
                return  # stopped or started again while the cover was read
            if session.waiting:
                # the music is back (option "keep_on"): go on like a fresh start, with the colors
                # from before if this cover cannot be read
                colors = colors or self._colors.get(scene_id, (None, None))[1]
                session.waiting = False
                if colors:
                    await self._start_lights(scene, session, colors, apply_power=False)
                    return
            if colors and not session.applied:
                await self._start_lights(scene, session, colors)
                return
            if colors:
                preset_id = self._set_runtime_preset(scene, colors)
            # cover that cannot be read: keep the colors we have, but still move them on
        if not session.applied:
            return
        if new_cover and colors and (session.fx or (scene.get(ATTR_MUSIC) or {}).get("color_rules")):
            # effects by cover color: lights join or leave the scene with the new cover
            actions = self._rule_actions(scene, session)
            if set(actions) != set(session.fx):
                await self._start_lights(scene, session, colors, apply_power=False)
                return
            token = _INTERNAL.set(True)
            try:
                await self._apply_rule_actions(session, actions)
            finally:
                _INTERNAL.reset(token)
        on = [entity_id for entity_id in session.lights if self._is_on(entity_id) and entity_id not in session.fx]
        if not on or preset_id not in RUNTIME_PRESETS:
            return
        options = LightOptions.from_data(scene)
        # 0 % = off when the scene starts: such a light that is on now was turned on by hand
        brightness = {k: v for k, v in (options.light_brightness or {}).items() if v > 0}
        token = _INTERNAL.set(True)
        try:
            await apply_preset(
                self.hass, preset_id, on, COVER_TRANSITION if new_cover else TRACK_TRANSITION,
                shuffle=True, smart_shuffle=True, options=replace(options, light_brightness=brightness or None),
            )
        finally:
            _INTERNAL.reset(token)

    @callback
    def _stop_after_music(self, scene_id: str, _now=None):
        session = self.sessions.get(scene_id)
        if session is None:
            return
        session.stop_timer = None
        if self.speakers.playing(session.media_player):
            return
        scene = self.store.get(scene_id)
        if scene is not None and self._is_any(scene):
            other = self.speakers.playing_candidate(exclude=session.media_player)
            if other is not None:
                # music still plays elsewhere: take its cover instead of ending
                session.media_player = other
                session.album = session.track = None
                self._schedule_cover(scene)
                return
        if scene is not None and (scene.get(ATTR_MUSIC) or {}).get("keep_on", False) and session.applied:
            # option "keep_on" (4.1): the lights stay on in their last colors (a color loop stops
            # moving them) and the scene waits for the music to come back
            _LOGGER.debug("Music scene %s waits, the music stopped", scene_id)
            self._stop_loop(scene_id)
            session.waiting = True
            session.album = session.track = None
            return
        self.hass.async_create_task(self.async_end(scene_id, restore=True))

    async def async_end(self, scene_id: str, restore: bool = True):
        session = self.sessions.get(scene_id)
        if session is None:
            return
        self._drop(scene_id)
        if not restore or not session.applied:
            return
        token = _INTERNAL.set(True)
        try:
            await self.hass.services.async_call(
                DOMAIN, SERVICE_STOP_DYNAMIC_SCENES_FOR_TARGETS, {ATTR_TARGETS: {"entity_id": session.lights}},
                blocking=True,
            )
            restored = await self._end_rule_effects(session, list(session.fx))
            # lights of effect rules that got a (non-gradient) effect from before back: no Solid over it
            await async_restore(self.hass, session.snapshot, keep_effect=restored)
        finally:
            _INTERNAL.reset(token)
        _LOGGER.debug("Music scene %s ended, lights restored", scene_id)

    def _with_members(self, light_entity_ids) -> set[str]:
        """These lights and, for groups, the lights in them (to compare on member level)."""
        lights = set(light_entity_ids)
        for entity_id in light_entity_ids:
            lights.update(resolve_entity_ids(self.hass, entity_id, expand_groups=True, warn_missing=False))
        return lights

    @callback
    def release_lights(self, light_entity_ids) -> None:
        """Another scene was started on these lights: music sessions on them end without restoring."""
        if self.is_internal() or not (self.sessions or self._sleeping or self._starting):
            return
        lights = self._with_members(light_entity_ids)
        for scene_id, session in list(self.sessions.items()):
            if lights & self._with_members(session.lights):
                self._dismissed.add(scene_id)
                self._drop(scene_id)
                self._stop_loop(scene_id)
        for scene_id, starting in list(self._starting.items()):
            if lights & self._with_members(starting):
                self._dismissed.add(scene_id)
                self._starting.pop(scene_id)
        for scene_id in list(self._sleeping):
            scene = self.store.get(scene_id)
            if scene is None or lights & self._with_members(self._scene_lights(scene)):
                self._wake_cancel(scene_id)

    @callback
    def stop_all(self) -> None:
        """Stop everything (service stop_all_dynamic_scenes): the lights stay as they are."""
        if self.is_internal():
            return
        for scene_id in list(self.sessions):
            self._dismissed.add(scene_id)
            self._drop(scene_id)
        self._dismissed.update(self._starting)
        self._starting.clear()
        for scene_id in list(self._sleeping):
            self._wake_cancel(scene_id)

    @staticmethod
    @callback
    def _is_scene_call(event_data) -> bool:
        return event_data.get("domain") == "scene" and event_data.get("service") in ("turn_on", "apply")

    @callback
    def _on_service_call(self, event: Event):
        """A scene of Home Assistant was started: music scenes on its lights end (like with a scene of
        Scene Studio). Changing lights directly (dimming, a color, on/off) does not end them."""
        if self.is_internal() or not (self.sessions or self._sleeping or self._starting or self.also_release):
            return
        data = event.data.get("service_data") or {}
        if event.data.get("service") == "apply":
            entities = data.get("entities")
            lights = list(entities) if isinstance(entities, dict) else []
        else:
            lights = []
            registry = er.async_get(self.hass)
            for scene_entity in ensure_list(data.get("entity_id")):
                entry = registry.async_get(scene_entity)
                if entry is not None and entry.platform == DOMAIN:
                    continue  # our own scenes release the lights themselves when they start
                state = self.hass.states.get(scene_entity)
                lights.extend(member_entity_ids(state))
        if lights:
            self.release_lights(lights)
            if self.also_release:
                self.also_release(self._with_members(lights))

    def _stop_loop(self, scene_id: str) -> None:
        """The color loop of an ended music scene must not go on (or come back with the lights)."""
        preset_id = runtime_preset_id(scene_id)
        for dynamic in list(self.manager.get_all()):
            if dynamic.parameters.get("preset_id") == preset_id:
                self.manager.delete_by_id(dynamic.id)

    def _cancel_timers(self, session: MusicSession):
        for attr in ("stop_timer", "change_timer", "unsub_lights"):
            unsub = getattr(session, attr)
            if unsub is not None:
                unsub()
                setattr(session, attr, None)

    def _drop(self, scene_id: str):
        session = self.sessions.pop(scene_id, None)
        if session is not None:
            self._cancel_timers(session)

    @callback
    def async_shutdown(self):
        self._starting.clear()
        for scene_id in list(self.sessions):
            self._drop(scene_id)
        for scene_id in list(self._sleeping):
            self._wake_cancel(scene_id)
        if self._unsub_players is not None:
            self._unsub_players()
        self._unsub_store()
        self._unsub_registry()
        self._unsub_services()
