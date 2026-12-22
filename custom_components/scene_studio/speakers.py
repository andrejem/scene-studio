# Added by andrejem (2026): the media players music scenes listen to.

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .util import area_of_entity


def album_key(state) -> str | None:
    """Identifies the cover. The access token in the picture URL changes, the cache key does not."""
    if state is None:
        return None
    attrs = state.attributes
    picture = attrs.get("entity_picture")
    if picture:
        parts = urlsplit(picture)
        return f"{parts.path}|{parse_qs(parts.query).get('cache', [''])[0]}"
    album = attrs.get("media_album_name")
    return f"{attrs.get('media_artist') or ''}|{album}" if album else None


def track_key(state) -> str | None:
    if state is None:
        return None
    attrs = state.attributes
    return f"{attrs.get('media_artist') or ''}|{attrs.get('media_title') or ''}|{attrs.get('media_content_id') or ''}"


class Speakers:
    """Finds the speaker of a room or the one that plays."""

    def __init__(self, hass: HomeAssistant):
        self.hass = hass

    def candidates(self) -> list[str]:
        """Speakers an "any speaker" scene listens to: all Sonos, without Sonos all media players."""
        sonos = [e.entity_id for e in er.async_get(self.hass).entities.values()
                 if e.domain == "media_player" and e.platform == "sonos" and not e.disabled_by]
        return sorted(sonos or self.hass.states.async_entity_ids("media_player"))

    def has_cover(self, player: str | None) -> bool:
        """Playing with a cover: TV sound or line-in on a Sonos has none and gives no colors."""
        state = self.hass.states.get(player) if player else None
        return state is not None and state.state == "playing" and bool(state.attributes.get("entity_picture"))

    def playing_candidate(self, exclude: str | None = None) -> str | None:
        """The speaker with a cover that started playing most recently."""
        playing = [self.hass.states.get(p) for p in self.candidates() if p != exclude and self.has_cover(p)]
        playing = [s for s in playing if s is not None]
        return max(playing, key=lambda s: s.last_changed).entity_id if playing else None

    def in_area(self, area_id: str | None) -> str | None:
        """The speaker of a room: a Sonos if there is one, otherwise any media player."""
        if not area_id:
            return None
        found = []
        for entry in er.async_get(self.hass).entities.values():
            if entry.domain != "media_player" or entry.disabled_by:
                continue
            if area_of_entity(self.hass, entry.entity_id) == area_id:
                found.append((entry.platform != "sonos", entry.entity_id))
        return sorted(found)[0][1] if found else None

    def playing(self, player: str) -> bool:
        state = self.hass.states.get(player)
        return state is not None and state.state == "playing"
