"""Optional: put guest switches on a HomeKit bridge straight from the ParkStart page.

The HomeKit Bridge integration keeps which entities it shows in its options, as
an include/exclude filter. Adding or removing one guest changes only that
guest's entities: the change is refused if it would change what the bridge shows
of anything else (as a filter built on domains or globs can).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entityfilter import (
    CONF_EXCLUDE_ENTITIES,
    CONF_INCLUDE_ENTITIES,
    EntityFilter,
    convert_filter,
)

HOMEKIT_DOMAIN = "homekit"
# Keys of the HomeKit Bridge integration's options.
_FILTER = "filter"
_MODE = "mode"
_MODE_ACCESSORY = "accessory"
_FILTER_KEYS = (
    "include_domains",
    "include_entity_globs",
    CONF_INCLUDE_ENTITIES,
    "exclude_domains",
    "exclude_entity_globs",
    CONF_EXCLUDE_ENTITIES,
)


def bridges(hass: HomeAssistant) -> list[ConfigEntry]:
    """HomeKit bridges that can take more accessories (not single-accessory ones)."""
    return [
        entry
        for entry in hass.config_entries.async_entries(HOMEKIT_DOMAIN)
        if entry.options.get(_MODE) != _MODE_ACCESSORY and not entry.disabled_by
    ]


def bridge(hass: HomeAssistant, entry_id: str | None) -> ConfigEntry | None:
    """The chosen bridge, if it is still there."""
    if not entry_id:
        return None
    return next((e for e in bridges(hass) if e.entry_id == entry_id), None)


def _filter_config(entry: ConfigEntry) -> dict[str, list[str]]:
    stored = entry.options.get(_FILTER) or {}
    return {key: list(stored.get(key) or []) for key in _FILTER_KEYS}


def _filter(config: dict[str, list[str]]) -> EntityFilter:
    return convert_filter({key: list(value) for key, value in config.items()})


def shows(entry: ConfigEntry, entity_id: str) -> bool:
    """Whether the bridge shows the entity."""
    return _filter(_filter_config(entry))(entity_id)


def shows_all(entry: ConfigEntry, entity_ids: Iterable[str]) -> bool:
    """Whether the bridge shows every one of the entities (and there is one)."""
    check = _filter(_filter_config(entry))
    ids = list(entity_ids)
    return bool(ids) and all(check(entity_id) for entity_id in ids)


def async_set_shown(
    hass: HomeAssistant, entry: ConfigEntry, entity_ids: Iterable[str], show: bool
) -> None:
    """Show or hide the entities on the bridge, leaving everything else as it is.

    The bridge reloads by itself when its options change.
    """
    ids = list(entity_ids)
    old = _filter_config(entry)
    new = {key: list(value) for key, value in old.items()}
    for entity_id in ids:
        if show:
            if entity_id in new[CONF_EXCLUDE_ENTITIES]:
                new[CONF_EXCLUDE_ENTITIES].remove(entity_id)
            if not _filter(new)(entity_id):
                new[CONF_INCLUDE_ENTITIES].append(entity_id)
        else:
            if entity_id in new[CONF_INCLUDE_ENTITIES]:
                new[CONF_INCLUDE_ENTITIES].remove(entity_id)
            if _filter(new)(entity_id):
                new[CONF_EXCLUDE_ENTITIES].append(entity_id)
    if new == old:
        return

    before, after = _filter(old), _filter(new)
    changed = [
        entity_id
        for entity_id in hass.states.async_entity_ids()
        if entity_id not in ids and before(entity_id) != after(entity_id)
    ]
    if changed or any(after(entity_id) != show for entity_id in ids):
        raise HomeAssistantError(
            f"Can't change only these entities with the filter of {entry.title}; "
            "change it in the HomeKit Bridge options instead"
        )
    stored: dict[str, Any] = dict(entry.options.get(_FILTER) or {})
    stored.update(new)
    hass.config_entries.async_update_entry(entry, options={**entry.options, _FILTER: stored})
