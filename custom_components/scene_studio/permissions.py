# Added by andrejem (2026): the services respect what a user of Home Assistant may control (4.8).
"""Home Assistant checks permissions for its own entity services only. Scene Studio's services control
lights too, so they ask the same question before they do anything. Automations have no user: no check."""

from __future__ import annotations

from collections.abc import Iterable

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized, UnknownUser


async def async_check_control(hass: HomeAssistant, context: Context, entity_ids: Iterable[str]) -> None:
    """Raise Unauthorized unless the user of this call may control all these lights.

    Without any light (e.g. a scene whose lights are gone) only users who may control everything pass,
    so a user with read access never changes anything.
    """
    if not context.user_id:
        return
    user = await hass.auth.async_get_user(context.user_id)
    if user is None:
        raise UnknownUser(context=context, permission=POLICY_CONTROL)
    if user.permissions.access_all_entities(POLICY_CONTROL):
        return
    entity_ids = list(entity_ids)
    if not entity_ids:
        raise Unauthorized(context=context, permission=POLICY_CONTROL)
    for entity_id in entity_ids:
        if not user.permissions.check_entity(entity_id, POLICY_CONTROL):
            raise Unauthorized(context=context, entity_id=entity_id, permission=POLICY_CONTROL)
