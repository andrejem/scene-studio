"""Time of day (Scene Studio 3.7): day, dusk and night, and scenes that follow them.

Three phases in a fixed order: day -> dusk -> night -> (dawn, shown as dusk) -> day. Each of the three
limits (dusk begins, night begins, day begins) is the sun passing an elevation, optionally not before
``earliest`` and at the latest at ``latest`` (clock times). So one setting works in summer and in
winter: "night when the sun is below -25 degrees, but not before 22:00 and at the latest at 23:30".
A limit without an elevation is a clock time only.

The limits of a day are computed as points in time (astral), which makes the phase exact, lets the
panel show today's times and lets scenes change at the right moment.

A time of day scene is a saved scene with the preset ``DAYTIME_PRESET_ID`` and the setting
``daytime``: one other saved scene per phase and ``follow``. Activating it activates the scene of the
current phase. With ``follow`` it stays active and changes to the next scene when the phase changes,
as long as its lights are on and no other scene was started on them.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from astral import Observer, SunDirection
from astral.sun import time_at_elevation

from homeassistant.core import CALLBACK_TYPE, Context, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_time, async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DAYTIME_PRESET_ID, DOMAIN
from .util import resolve_entity_ids

_LOGGER = logging.getLogger(__name__)

PHASES = ("day", "dusk", "night")  # the built-in phases; windows add more (3.11)
MAX_WINDOWS = 12
WINDOW_ID = re.compile(r"^[a-z0-9_-]{1,32}$")
WINDOW_DIRECTIONS = ("evening", "morning")
DEFAULT_CONFIG = {
    "dusk": {"elevation": 0.0, "earliest": None, "latest": None},
    "night": {"elevation": -18.0, "earliest": None, "latest": "23:30"},
    "day": {"elevation": 0.0, "earliest": None, "latest": None},
}
FOLLOW_TRANSITION = 30  # seconds, a scene that follows the time of day changes slowly
# (3.11) option cycle: a start within this many seconds of the last one goes to the next scene (like Hue);
# later starts (e.g. a motion automation) start the scene of the time of day again
CYCLE_WINDOW = 10

STORAGE_KEY = f"{DOMAIN}.daytime"
STORAGE_VERSION = 1


def is_daytime_scene(scene: dict | None) -> bool:
    return bool(scene) and scene.get("preset_id") == DAYTIME_PRESET_ID


@dataclass
class Limits:
    """The limits that belong to one calendar day."""

    dawn: dt.datetime | None  # morning: the sun rises above the night elevation (dusk until the day begins)
    day: dt.datetime  # morning: the day begins
    dusk: dt.datetime | None  # evening
    night: dt.datetime | None  # evening (may be after midnight)


def _clock(day: dt.date, value: str | None, tz: dt.tzinfo, evening: bool) -> dt.datetime | None:
    if not value:
        return None
    hour, minute = (int(part) for part in value.split(":")[:2])
    # an evening time before noon means after midnight
    if evening and hour < 12:
        day = day + dt.timedelta(days=1)
    return dt.datetime.combine(day, dt.time(hour, minute), tz)


def _crossing(observer: Observer, elevation: float | None, day: dt.date, tz: dt.tzinfo, evening: bool):
    """When the sun passes this elevation in the evening (going down) or the morning (rising) of the day."""
    if elevation is None:
        return None
    noon = dt.datetime.combine(day, dt.time(12), tz)
    lo, hi = (noon, noon + dt.timedelta(days=1)) if evening else (noon - dt.timedelta(days=1), noon)
    direction = SunDirection.SETTING if evening else SunDirection.RISING
    for candidate in (day, day + dt.timedelta(days=1 if evening else -1)):
        try:
            when = time_at_elevation(observer, elevation, candidate, direction, tz)
        except ValueError:  # the sun does not get there on this day
            continue
        if lo <= when < hi:
            return when
    return None


def _limit(observer: Observer, rule: dict, day: dt.date, tz: dt.tzinfo, evening: bool) -> dt.datetime | None:
    earliest = _clock(day, rule.get("earliest"), tz, evening)
    latest = _clock(day, rule.get("latest"), tz, evening)
    if rule.get("elevation") is None:
        return earliest or latest
    when = _crossing(observer, rule["elevation"], day, tz, evening)
    if when is None:
        return latest  # the sun never gets there (summer): only "at the latest" starts the phase
    if earliest and when < earliest:
        when = earliest
    if latest and when > latest:
        when = latest
    return when


def limits_of(observer: Observer, config: dict, day: dt.date, tz: dt.tzinfo) -> Limits:
    start = _limit(observer, config["day"], day, tz, False) or dt.datetime.combine(day, dt.time(12), tz)
    dawn = _crossing(observer, config["night"].get("elevation"), day, tz, False)
    if dawn is not None and dawn >= start:
        dawn = None
    dusk = _limit(observer, config["dusk"], day, tz, True)
    night = _limit(observer, config["night"], day, tz, True)
    if dusk is not None and dusk < start:
        dusk = start
    if dusk is not None and night is not None and night < dusk:
        night = dusk
    return Limits(dawn, start, dusk, night)


def windows_of(observer: Observer, config: dict, day: dt.date, tz: dt.tzinfo) -> list[tuple[dt.datetime, str]]:
    """When the extra time windows (3.11) begin on this day, as (when, window id)."""
    moments = []
    for window in config.get("windows", []):
        when = _limit(observer, window, day, tz, window.get("direction", "evening") == "evening")
        if when is not None:
            moments.append((when, window["id"]))
    return moments


def moments_of(observer: Observer, config: dict, day: dt.date, tz: dt.tzinfo) -> list[tuple[dt.datetime, str]]:
    """Every moment a phase begins on this day, as (when, phase). Dawn is a moment of dusk."""
    limits = limits_of(observer, config, day, tz)
    moments = [(limits.day, "day"), (limits.dusk, "dusk"), (limits.night, "night"), (limits.dawn, "dusk")]
    return [(when, phase) for when, phase in moments if when is not None] + windows_of(observer, config, day, tz)


def phase_at(observer: Observer, config: dict, now: dt.datetime) -> str:
    """The phase that began last (the latest moment up to now, yesterday's evening included)."""
    tz = now.tzinfo
    last = None
    for offset in (-1, 0, 1):
        for when, phase in moments_of(observer, config, now.date() + dt.timedelta(days=offset), tz):
            if when <= now and (last is None or when > last[0]):
                last = (when, phase)
    return last[1] if last else "day"


def next_changes(observer: Observer, config: dict, now: dt.datetime, count: int = 3) -> list[tuple[str, dt.datetime]]:
    """The next changes of the phase as (new phase, when)."""
    tz = now.tzinfo
    moments: set[dt.datetime] = set()
    for offset in (-1, 0, 1, 2):
        moments.update(when for when, _ in moments_of(observer, config, now.date() + dt.timedelta(days=offset), tz) if when > now)
    changes, phase = [], phase_at(observer, config, now)
    for moment in sorted(moments):
        new = phase_at(observer, config, moment)
        if new != phase:
            changes.append((new, moment))
            phase = new
        if len(changes) >= count:
            break
    return changes


def day_order(observer: Observer, config: dict, now: dt.datetime) -> list[str]:
    """All phases in the order of a day: day first, then by the clock (windows between the built-in phases)."""
    tz = now.tzinfo
    limits = limits_of(observer, config, now.date(), tz)
    anchors = {"day": limits.day, "dusk": limits.dusk, "night": limits.night}
    anchors.update({key: when for when, key in windows_of(observer, config, now.date(), tz)})
    offsets = {key: (when - limits.day).total_seconds() % 86400 for key, when in anchors.items() if when is not None}
    order = sorted(offsets, key=lambda key: (offsets[key], key != "day"))
    # a phase that does not begin today (e.g. night in summer without a time) keeps its usual place
    for phase in PHASES:
        if phase not in order:
            order.insert(PHASES.index(phase) if phase != "night" else len(order), phase)
    return order


def fallback_phases(observer: Observer, config: dict, now: dt.datetime, phase: str) -> list[str]:
    """The phases a time of day scene tries for ``phase``: the phase itself, then the phase before it, down to day."""
    order = day_order(observer, config, now)
    if phase not in order:
        return [phase, "day"] if phase != "day" else ["day"]
    return list(reversed(order[: order.index(phase) + 1]))


def _rule(given, default: dict) -> dict:
    rule = dict(default)
    if isinstance(given, dict):
        elevation = given.get("elevation", default["elevation"])
        rule["elevation"] = None if elevation is None else max(-60.0, min(60.0, float(elevation)))
        for field in ("earliest", "latest"):
            value = given.get(field, default[field])
            rule[field] = value if _valid_time(value) else None
    return rule


def _windows(given) -> list[dict]:
    """Extra time windows (3.11): name, direction (evening/morning) and a limit like dusk, night and day."""
    windows, ids = [], set(PHASES)
    for item in given if isinstance(given, list) else []:
        if len(windows) >= MAX_WINDOWS or not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()[:40]
        rule = _rule(item, {"elevation": None, "earliest": None, "latest": None})
        if not name or (rule["elevation"] is None and not rule["earliest"] and not rule["latest"]):
            continue  # a window needs a name and a limit
        window_id = item.get("id")
        if not isinstance(window_id, str) or not WINDOW_ID.match(window_id) or window_id in ids:
            window_id = f"window-{uuid.uuid4().hex[:8]}"
        ids.add(window_id)
        direction = item.get("direction") if item.get("direction") in WINDOW_DIRECTIONS else "evening"
        windows.append({"id": window_id, "name": name, "direction": direction, **rule})
    return windows


def normalize(config: dict | None) -> dict:
    """A complete, valid configuration (unknown or broken parts fall back to the default)."""
    result = {}
    for key, default in DEFAULT_CONFIG.items():
        rule = _rule((config or {}).get(key), default)
        if rule["elevation"] is None and not rule["earliest"] and not rule["latest"]:
            rule = dict(default)  # a limit needs the sun or a time
        result[key] = rule
    result["windows"] = _windows((config or {}).get("windows"))
    return result


def _valid_time(value) -> bool:
    if not isinstance(value, str):
        return False
    try:
        hour, minute = (int(part) for part in value.split(":")[:2])
    except ValueError:
        return False
    return 0 <= hour < 24 and 0 <= minute < 60


@dataclass
class Follow:
    """A time of day scene that is running: its lights are on and no other scene was started on them."""

    lights: list[str]
    targets: dict | None  # lamp mode: the scene was applied to these lights only
    unsub: CALLBACK_TYPE | None = None
    follow: bool = False  # change with the time of day
    shown: str | None = None  # (3.11) stepped to the scene of this phase; None: the scene of the current phase
    started: float = 0.0  # time.monotonic() of the last start
    target: str | None = None  # (3.13) id of the saved scene it started


class Daytime:
    """The current phase, its settings and the time of day scenes that follow it."""

    def __init__(self, hass: HomeAssistant, store, activate: Callable):
        self.hass = hass
        self.store = store  # saved scenes
        self._activate = activate  # async (scene, targets, transition, context) -> lights
        self._settings = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.config = normalize(None)
        self.phase = "day"
        self._listeners: list[Callable[[], None]] = []
        self._timer: CALLBACK_TYPE | None = None
        self._following: dict[str, Follow] = {}
        self._internal = False
        self._unsub_store = store.add_listener(self._on_store_change)

    async def async_load(self) -> None:
        self.config = normalize(await self._settings.async_load())
        self._update()

    async def async_set_config(self, config: dict) -> dict:
        self.config = normalize(config)
        await self._settings.async_save(self.config)
        self._update()
        return self.config

    @property
    def observer(self) -> Observer:
        return Observer(self.hass.config.latitude, self.hass.config.longitude, self.hass.config.elevation)

    def changes(self, count: int = 3) -> list[tuple[str, dt.datetime]]:
        return next_changes(self.observer, self.config, dt_util.now(), count)

    def order(self) -> list[str]:
        return day_order(self.observer, self.config, dt_util.now())

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def _update(self, _now=None) -> None:
        if self._timer:
            self._timer()
            self._timer = None
        old, now = self.phase, dt_util.now()
        self.phase = phase_at(self.observer, self.config, now)
        upcoming = next_changes(self.observer, self.config, now, 1)
        if upcoming:
            self._timer = async_track_point_in_time(self.hass, self._update, upcoming[0][1])
        for listener in list(self._listeners):
            listener()
        if self.phase != old and self._following:
            self.hass.async_create_task(self._follow_phase())

    # ------------------------------------------------------------------ scenes

    def scene_for(self, scene: dict, phase: str | None = None) -> dict | None:
        """The saved scene a time of day scene stands for right now (None: nothing set for this phase)."""
        settings = scene.get("daytime") or {}
        for candidate in fallback_phases(self.observer, self.config, dt_util.now(), phase or self.phase):
            target = self.store.get(settings.get(candidate) or "")
            if target is not None and not is_daytime_scene(target):
                return target
        return None

    def steps(self, scene: dict) -> list[str]:
        """(3.11) The phases with a scene of their own, in the order of the day: what stepping goes through."""
        settings = scene.get("daytime") or {}
        result = []
        for phase in day_order(self.observer, self.config, dt_util.now()):
            target = self.store.get(settings.get(phase) or "")
            if target is not None and not is_daytime_scene(target):
                result.append(phase)
        return result

    def _phase_shown(self, scene: dict) -> str | None:
        """The phase whose scene stands for the current phase (the phase itself or the one before it)."""
        settings = scene.get("daytime") or {}
        for candidate in fallback_phases(self.observer, self.config, dt_util.now(), self.phase):
            target = self.store.get(settings.get(candidate) or "")
            if target is not None and not is_daytime_scene(target):
                return candidate
        return None

    def is_running(self, scene_id: str, targets: dict | None = None) -> bool:
        running = self._following.get(scene_id)
        return running is not None and running.targets == targets

    async def async_activate(self, scene: dict, targets: dict | None = None, transition: int | None = None,
                             step: int = 0, context: Context | None = None) -> None:
        """Start the scene of the current phase. ``step`` (3.11): +1 / -1 go to the next / previous scene of
        the list while the scene is running; a repeated start does the same with the option ``cycle``."""
        settings = scene.get("daytime") or {}
        running = self._following.get(scene["id"]) if self.is_running(scene["id"], targets) else None
        if not step and running is not None and settings.get("cycle") and time.monotonic() - running.started <= CYCLE_WINDOW:
            step = 1
        shown = None
        if step and running is not None:
            options = self.steps(scene)
            current = running.shown or self._phase_shown(scene)
            if options:
                index = options.index(current) if current in options else (-1 if step > 0 else 0)
                shown = options[(index + step) % len(options)]
                if shown == self._phase_shown(scene):
                    shown = None  # back at the scene of the current phase
        target = self.store.get(settings.get(shown) or "") if shown else self.scene_for(scene)
        if target is None:
            _LOGGER.warning("Time of day scene %s has no scene for %s", scene.get("name"), self.phase)
            return
        self._stop_following(scene["id"])
        self._internal = True
        try:
            lights = await self._activate(target, targets, transition, context)
        finally:
            self._internal = False
        if lights:
            follow = Follow(list(lights), targets, follow=bool(settings.get("follow")), shown=shown, started=time.monotonic(),
                            target=target["id"])
            follow.unsub = async_track_state_change_event(self.hass, follow.lights, self._on_light)
            self._following[scene["id"]] = follow

    async def _follow_phase(self) -> None:
        for scene_id, follow in list(self._following.items()):
            scene = self.store.get(scene_id)
            if scene is None or not is_daytime_scene(scene):
                self._stop_following(scene_id)
                continue
            if not follow.follow:
                continue  # running, but does not change with the time of day
            if self.scene_for(scene) is None:
                continue
            _LOGGER.debug("Time of day scene %s follows to %s", scene.get("name"), self.phase)
            await self.async_activate(scene, follow.targets, FOLLOW_TRANSITION)

    @callback
    def release_lights(self, lights) -> None:
        """Another scene was started on these lights (or they were stopped): do not follow any longer."""
        if self._internal or not self._following:
            return
        lights = set(lights)
        for entity_id in list(lights):
            lights.update(resolve_entity_ids(self.hass, entity_id, expand_groups=True, warn_missing=False))
        for scene_id, follow in list(self._following.items()):
            followed = set(follow.lights)
            for entity_id in follow.lights:
                followed.update(resolve_entity_ids(self.hass, entity_id, expand_groups=True, warn_missing=False))
            if lights & followed:
                self._stop_following(scene_id)

    @callback
    def stop_all(self) -> None:
        if self._internal:
            return
        for scene_id in list(self._following):
            self._stop_following(scene_id)

    @callback
    def _on_light(self, _event: Event) -> None:
        for scene_id, follow in list(self._following.items()):
            states = [self.hass.states.get(entity_id) for entity_id in follow.lights]
            if not any(state is not None and state.state == "on" for state in states):
                self._stop_following(scene_id)  # all lights off: the scene is over

    @callback
    def _on_store_change(self, scene_id: str, scene: dict | None) -> None:
        if scene_id in self._following and not is_daytime_scene(scene):
            self._stop_following(scene_id)

    def _stop_following(self, scene_id: str) -> None:
        follow = self._following.pop(scene_id, None)
        if follow and follow.unsub:
            follow.unsub()

    def started_scene(self, scene_id: str) -> str | None:
        """(3.13) The saved scene a running time of day scene started (None: not running)."""
        running = self._following.get(scene_id)
        return running.target if running else None

    def following(self) -> list[str]:
        return [scene_id for scene_id, follow in self._following.items() if follow.follow]

    @callback
    def async_shutdown(self) -> None:
        if self._timer:
            self._timer()
            self._timer = None
        self._unsub_store()
        for scene_id in list(self._following):
            self._stop_following(scene_id)
