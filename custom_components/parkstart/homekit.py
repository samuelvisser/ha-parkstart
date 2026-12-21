"""Optional: put guest switches on a HomeKit bridge straight from the ParkStart page.

The HomeKit Bridge integration keeps which entities it shows in its options, as
an include/exclude filter. Adding or removing one guest changes only that
guest's entities: the change is refused if it would change what the bridge shows
of anything else (as a filter built on domains or globs can).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, TemplateError
from homeassistant.helpers.entityfilter import (
    CONF_EXCLUDE_ENTITIES,
    CONF_INCLUDE_ENTITIES,
    EntityFilter,
    convert_filter,
)
from homeassistant.helpers.template import Template

_LOGGER = logging.getLogger(__name__)

HOMEKIT_DOMAIN = "homekit"
# Keys of the HomeKit Bridge integration's options.
_FILTER = "filter"
_ENTITY_CONFIG = "entity_config"
_NAME = "name"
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


def render_name(hass: HomeAssistant, template: str | None, **variables: Any) -> str | None:
    """A name from the user's template, or None for the entity's own name."""
    if not template or not template.strip():
        return None
    try:
        name = Template(template, hass).async_render(variables, parse_result=False)
    except TemplateError as err:
        _LOGGER.warning("Can't render the HomeKit name template %r: %s", template, err)
        return None
    return " ".join(name.split()) or None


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


def _named(entry: ConfigEntry, names: Mapping[str, str | None]) -> dict[str, dict[str, Any]]:
    """The bridge's per-entity settings with the given names set or cleared."""
    config = {k: dict(v) for k, v in (entry.options.get(_ENTITY_CONFIG) or {}).items()}
    for entity_id, name in names.items():
        settings = config.setdefault(entity_id, {})
        if name:
            settings[_NAME] = name
        else:
            settings.pop(_NAME, None)
        if not settings:
            del config[entity_id]
    return config


def async_set_names(
    hass: HomeAssistant, entry: ConfigEntry, names: Mapping[str, str | None]
) -> None:
    """Set the names the bridge gives entities (None: their own name)."""
    config = _named(entry, names)
    if config != (entry.options.get(_ENTITY_CONFIG) or {}):
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, _ENTITY_CONFIG: config}
        )


def async_set_shown(
    hass: HomeAssistant,
    entry: ConfigEntry,
    entity_ids: Iterable[str],
    show: bool,
    names: Mapping[str, str | None] | None = None,
) -> None:
    """Show or hide the entities on the bridge, leaving everything else as it is.

    Names, if given, are what the bridge calls the entities while it shows them.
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
    # A hidden entity keeps no name of ours, so it comes back under its own.
    config = _named(entry, (names or {}) if show else dict.fromkeys(ids))
    options = dict(entry.options)
    if new != old:
        stored: dict[str, Any] = dict(entry.options.get(_FILTER) or {})
        stored.update(new)
        options[_FILTER] = stored
    if config != (entry.options.get(_ENTITY_CONFIG) or {}):
        options[_ENTITY_CONFIG] = config
    if options != dict(entry.options):
        hass.config_entries.async_update_entry(entry, options=options)
