# Added by andrejem (2026): the settings of a scene for its lights as one object (4.8).
"""Everything that decides how a preset looks on the lights, besides the preset itself.

A new setting is added here (and to the service schema and SCENE_SETTING_KEYS): services, dynamic
scenes, optional lights and music scenes all pass this object on, so none of them can forget it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class LightOptions:
    """Named like the fields of the services and saved scenes."""

    brightness: int | None = None  # 1-255 for all lights; None: the brightness of the preset
    light_brightness: dict | None = None  # {entity_id: percent}, 0 = off when the scene starts
    gradient: bool = True  # gradient lamps show all colors of the preset
    saturation: float | None = None  # color intensity -100..100
    brighten_deep: bool | None = None
    lighten_deep: int | None = None
    spatial: dict | None = None  # room canvas; dynamic scenes add "since" and "period"
    expand_groups: bool = False

    @classmethod
    def from_data(cls, data: Mapping) -> LightOptions:
        """From the data of a service call, a saved scene or the parameters of a dynamic scene."""
        return cls(**{f.name: data[f.name] for f in fields(cls) if data.get(f.name) is not None})
