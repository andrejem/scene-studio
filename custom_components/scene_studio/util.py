# Modified by cmgrayb (2026): opt-in expansion of Hue and hidden-member groups.
# Modified by andrejem (2026): filter_targets() for the exclude list, groups kept as one light
# and segment lights. Brightness per light (light_brightness), 0 % = off when the scene starts.

import logging
import re
from homeassistant.helpers import entity_registry, device_registry, area_registry

_LOGGER = logging.getLogger(__name__)


def ensure_list(data):
    if isinstance(data, list):
        data = data
    elif isinstance(data, str):
        data = [data]
    else:
        data = []

    return data


def member_entity_ids(entity):
    """Member entity IDs of a group light.

    HA Group helpers and Hue rooms publish ``entity_id`` (a set for Hue);
    Zigbee2MQTT groups publish ``group_entities``. ``keep_groups`` still
    decides whether a group is controlled as one light.
    """
    if entity is None:
        return []
    members = entity.attributes.get("entity_id") or entity.attributes.get("group_entities")
    if isinstance(members, (set, frozenset)):
        return sorted(members)
    return ensure_list(members)


def _is_implicitly_targetable(entity):
    """Return whether an entity discovered through an area/device/label may be targeted.

    Explicit entity targets remain allowed, even when hidden, so advanced users can
    deliberately address them. Home Assistant's implicit target expansion, however,
    must not include hidden or disabled registry entries.
    """
    return entity.hidden_by is None and entity.disabled_by is None


def resolve_targets(hass, entity_ids, device_ids, area_ids, floor_ids, label_ids, *, expand_groups=False):
    entity_reg = entity_registry.async_get(hass)
    device_reg = device_registry.async_get(hass)
    area_reg = area_registry.async_get(hass)


    entity_ids_to_process = set(entity_ids)
    device_ids_to_process = set(device_ids)
    area_ids_to_process = set(area_ids)

    # 1. Process labels: can yield entities, devices, or areas
    for label_id in label_ids:
        for entry in entity_registry.async_entries_for_label(entity_reg, label_id):
            if _is_implicitly_targetable(entry):
                entity_ids_to_process.add(entry.entity_id)
        for entry in device_registry.async_entries_for_label(device_reg, label_id):
            device_ids_to_process.add(entry.id)
        for entry in area_registry.async_entries_for_label(area_reg, label_id):
            area_ids_to_process.add(entry.id)

    # 2. Process floors: can yield areas
    for floor_id in floor_ids:
        for entry in area_registry.async_entries_for_floor(area_reg, floor_id):
            area_ids_to_process.add(entry.id)

    # 3. Process areas: can yield devices or entities
    for area_id in area_ids_to_process:
        # 3.1 Add entities directly assigned to this area
        for entity in entity_registry.async_entries_for_area(entity_reg, area_id):
            if _is_implicitly_targetable(entity):
                entity_ids_to_process.add(entity.entity_id)

        # 3.2 Process devices of areas here, as entities of devices may not be part of the same area the device is in
        #     Only here do we know that the parent device was only referenced by an area + _which_ area it was
        for device in device_registry.async_entries_for_area(device_reg, area_id):
            for entity in entity_registry.async_entries_for_device(entity_reg, device.id):
                # Skip any device entities that are in a different area than their parent device
                if ((entity.area_id is None or entity.area_id == area_id)
                        and _is_implicitly_targetable(entity)):
                    entity_ids_to_process.add(entity.entity_id)

    # 4. Process explicitly targeted devices: can yield entities
    for device_id in device_ids_to_process:
        for entity in entity_registry.async_entries_for_device(entity_reg, device_id):
            if _is_implicitly_targetable(entity):
                entity_ids_to_process.add(entity.entity_id)

    # 5. Process entities: can yield even more entities
    #    This resolves any groups and also filters down to light entities only
    resolved_entity_ids = []
    for entity_id in entity_ids_to_process:
        resolved_entity_ids.extend(resolve_entity_ids(hass, entity_id, expand_groups=expand_groups))

    # 6. Deduplicate all resolved entity_ids
    #    This is required, because we may have resolved multiple groups that share one or more members
    resolved_entity_ids = list(set(resolved_entity_ids))

    return resolved_entity_ids


def resolve_entity_ids(hass, entity_id, depth=0, *, expand_groups=False, warn_missing=True, _seen=None):
    resolved_ids = []

    if not entity_id.startswith(("light", "group")):
        return resolved_ids

    # If you have groups nested 4+ layers deep, you should rethink your life choices
    if depth > 4 or entity_id in (_seen or ()):
        return resolved_ids

    if entity := hass.states.get(entity_id):
        seen = (_seen or frozenset()) | {entity_id}
        nested_entity_ids = member_entity_ids(entity)

        if not nested_entity_ids: # It's just a plain old light
            if expand_groups and warn_missing and entity.attributes.get("is_hue_group"):
                _LOGGER.warning("Hue group %s has no available members; controlling it as one light", entity_id)
            resolved_ids.append(entity_id)

        elif (entity.attributes.get("group_entities") and not entity.attributes.get("entity_id")) or (
            expand_groups and entity.attributes.get("is_hue_group")
        ):
            # Zigbee2MQTT groups publish their members as group_entities and use an mqtt
            # config entry, not the group domain. Their membership is explicit, so expand
            # them like an HA group. keep_groups still re-collapses them in filter_targets().
            if (expand_groups and entity.attributes.get("is_hue_group")
                    and any(hass.states.get(member) is None for member in nested_entity_ids)):
                if warn_missing:
                    _LOGGER.warning("Hue group %s has unavailable members; controlling it as one light", entity_id)
                return [entity_id]
            for nested_entity_id in nested_entity_ids:
                resolved_ids.extend(resolve_entity_ids(
                    hass, nested_entity_id, depth + 1, expand_groups=expand_groups, warn_missing=warn_missing, _seen=seen))
            if expand_groups and entity.attributes.get("is_hue_group") and not resolved_ids:
                if warn_missing:
                    _LOGGER.warning("Hue group %s has no available members; controlling it as one light", entity_id)
                resolved_ids.append(entity_id)

        else: # It's a group possibly pretending to be a light
            conf_entry = get_config_entry(hass, entity_id)

            if conf_entry is not None:
                if conf_entry.domain != "group":
                    # If the domain isn't "group", the entity is something unexpected (e.g. a lightener custom_component entity)
                    # Thus, we don't resolve them further as we can't make assumptions over the purpose of the entity
                    resolved_ids.append(entity_id)
                else:
                    # It's a group
                    # noinspection PySimplifyBooleanCheck
                    if expand_groups or conf_entry.options.get("hide_members", False) == False:
                        # If hide_members is not enabled, we assume that the user uses this group to just organize multiple things
                        # Therefore, we do resolve them further
                        for nested_entity_id in nested_entity_ids:
                            resolved_ids.extend(resolve_entity_ids(
                                hass, nested_entity_id, depth + 1, expand_groups=expand_groups,
                                warn_missing=warn_missing, _seen=seen))
                    else:
                        # If hide_members is enabled, we assume that the user intended to have a single logical light
                        # consisting of multiple physical ones
                        # Consequently, we don't resolve further to not make a single fixture light up with different settings
                        resolved_ids.append(entity_id)
            else:
                # If there is no config entry (e.g. YAML-configured group), continue resolving further
                for nested_entity_id in nested_entity_ids:
                    resolved_ids.extend(resolve_entity_ids(
                        hass, nested_entity_id, depth + 1, expand_groups=expand_groups, warn_missing=warn_missing, _seen=seen))

    return resolved_ids


def area_of_entity(hass, entity_id):
    """Room of an entity: its own, otherwise the one of its device."""
    if not entity_id:
        return None
    entry = entity_registry.async_get(hass).async_get(entity_id)
    if entry is None:
        return None
    if entry.area_id:
        return entry.area_id
    if entry.device_id:
        device = device_registry.async_get(hass).async_get(entry.device_id)
        return device.area_id if device else None
    return None


def get_config_entry(hass, entity_id):
    entity_reg = entity_registry.async_get(hass)

    if entity_reg_entry := entity_reg.async_get(entity_id):
        if conf_entry := hass.config_entries.async_get_entry(entity_reg_entry.config_entry_id):
            return conf_entry

    return None


# Added by andrejem (2026): exclude list and segment lights for area/device/label targets
SEGMENT_SUFFIX = re.compile(r"_segment_\d+$")


def filter_targets(hass, light_entity_ids, explicit_entity_ids, exclude, keep_groups=None, *, expand_groups=False):
    """Remove excluded lights (groups are resolved to their members) and segment lights.

    Segment lights (e.g. Zigbee2MQTT/Govee ``light.x_segment_001``) are only kept when they were
    targeted explicitly; through an area, device or label they would fight with the main light.

    Groups in ``keep_groups`` are controlled as one light: their members are replaced by the group.
    """
    excluded = set()
    for entity_id in ensure_list(exclude):
        excluded.add(entity_id)
        excluded.update(resolve_entity_ids(hass, entity_id, expand_groups=expand_groups))
    explicit = set()
    for entity_id in ensure_list(explicit_entity_ids):
        explicit.update(resolve_entity_ids(hass, entity_id, expand_groups=expand_groups))
    result = [
        entity_id for entity_id in light_entity_ids
        if entity_id not in excluded
        and (entity_id in explicit or not SEGMENT_SUFFIX.search(entity_id))
    ]
    kept_members = set()
    for group_id in ensure_list(keep_groups):
        if group_id in excluded or hass.states.get(group_id) is None:
            continue
        members = set(resolve_entity_ids(hass, group_id, expand_groups=expand_groups))
        if expand_groups and members & excluded:
            continue
        if expand_groups and members & kept_members:
            _LOGGER.warning("Group %s overlaps another kept group; controlling its remaining lights individually", group_id)
            continue
        result = [entity_id for entity_id in result if entity_id not in members]
        if group_id not in result:
            result.append(group_id)
        kept_members.update(members)
    return result


# Added by andrejem (2026): the lights of a target, one function for services, saved scenes and panel
TARGET_KEYS = ("entity_id", "device_id", "area_id", "floor_id", "label_id")


def lights_of_targets(hass, targets, exclude=None, keep_groups=None, *, expand_groups=False):
    """The lights a target controls, with the same rules everywhere.

    ``targets`` is a target as Home Assistant writes it. Since Home Assistant 2026.11 it can hold an
    ``exclude`` block with the same keys (``entity_id``, ``device_id``, ``area_id``, ``floor_id``,
    ``label_id``): the lights of that block are left out. ``exclude`` is Scene Studio's own list of
    lights that are not controlled ("Don't control"), ``keep_groups`` the groups controlled as one
    light; both work as before (see filter_targets).
    """
    targets = targets or {}
    entity_ids = ensure_list(targets.get("entity_id"))
    lights = resolve_targets(
        hass, *(ensure_list(targets.get(key)) for key in TARGET_KEYS), expand_groups=expand_groups)
    excluded = ensure_list(exclude)
    block = targets.get("exclude")
    if isinstance(block, dict) and any(block.get(key) for key in TARGET_KEYS):
        # the excluded groups themselves too, so a group in keep_groups is not added back
        excluded = excluded + ensure_list(block.get("entity_id")) + resolve_targets(
            hass, *(ensure_list(block.get(key)) for key in TARGET_KEYS), expand_groups=expand_groups
        )
    return filter_targets(hass, lights, entity_ids, excluded, keep_groups, expand_groups=expand_groups)


def light_percent_for(hass, entity_id, light_brightness, *, expand_groups=False):
    """Percent from ``light_brightness`` for one light, or None when it has no own value.

    A light inside a group that has a value uses the group's value; a group without own value
    uses the value of its first member that has one.
    """
    if not light_brightness:
        return None
    percent = light_brightness.get(entity_id)
    if percent is None:
        for key, value in light_brightness.items():
            if key != entity_id and entity_id in resolve_entity_ids(hass, key, expand_groups=expand_groups):
                percent = value
                break
    if percent is None:
        state = hass.states.get(entity_id)
        for member in member_entity_ids(state):
            if member in light_brightness:
                percent = light_brightness[member]
                break
    return None if percent is None else float(percent)


def light_brightness_for(hass, entity_id, light_brightness, default, *, expand_groups=False):
    """Brightness (0-255) for one light: its own percent from ``light_brightness`` or the default.

    0 % means "off when the scene starts"; a light with 0 % that is turned on later (optional
    light, lamp mode) gets the default brightness.
    """
    percent = light_percent_for(hass, entity_id, light_brightness, expand_groups=expand_groups)
    if percent is None or percent <= 0:
        return default
    return max(1, min(255, round(percent * 255 / 100)))


def split_off(hass, light_entity_ids, light_brightness, *, expand_groups=False):
    """Split lights into (lights to turn on, lights with 0 % that the scene turns off)."""
    on, off = [], []
    for entity_id in light_entity_ids:
        percent = light_percent_for(hass, entity_id, light_brightness, expand_groups=expand_groups)
        (off if percent is not None and percent <= 0 else on).append(entity_id)
    return on, off


async def turn_off_lights(hass, light_entity_ids, transition, context=None):
    """Turn off the lights a scene switches off (0 % brightness)."""
    if not light_entity_ids:
        return
    await hass.services.async_call(
        "light", "turn_off",
        {"entity_id": list(light_entity_ids), "transition": transition},
        blocking=False, context=context,
    )


def pixels_of(image):
    """The pixels of a Pillow image as a list. Pillow 12.1 renamed getdata() to get_flattened_data()
    (getdata goes away with Pillow 14); the old name stays for the Pillow of older Home Assistant versions."""
    flat = getattr(image, "get_flattened_data", None)
    return list(flat() if flat is not None else image.getdata())
