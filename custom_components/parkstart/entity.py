"""Shared entity helpers for ParkStart."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import TemplateError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.template import Template
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Plate
from .const import DOMAIN
from .coordinator import ParkStartConfigEntry, ParkStartCoordinator

_LOGGER = logging.getLogger(__name__)


def guest_name(hass: HomeAssistant, template: str | None, plate: Plate, account: str) -> str | None:
    """A guest switch's full name from the user's name template, or None without one.

    Variables: name (the guest's label, or the plate when it has none), label,
    plate and account (the account's name, as on its device).
    """
    if not template or not template.strip():
        return None
    variables = {
        "name": plate.name,
        "label": plate.label,
        "plate": plate.plate,
        "account": account,
    }
    try:
        name = Template(template, hass).async_render(variables, parse_result=False)
    except TemplateError as err:
        _LOGGER.warning("Can't render the guest name template %r: %s", template, err)
        return None
    return " ".join(name.split()) or None


def device_info(entry: ParkStartConfigEntry) -> DeviceInfo:
    """The one device of an account, which holds all its entities."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="ParkStart",
        model="Parking permits",
        entry_type=DeviceEntryType.SERVICE,
        configuration_url=entry.data.get("portal_url"),
    )


class ParkStartEntity(CoordinatorEntity[ParkStartCoordinator]):
    """An entity on the account's device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ParkStartCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_device_info = device_info(coordinator.config_entry)


@callback
def sync_dynamic_entities[T: Entity](
    hass: HomeAssistant,
    entry: ParkStartConfigEntry,
    platform_domain: str,
    unique_id_prefix: str,
    wanted: Callable[[], Iterable[str]],
    create: Callable[[str], T],
    async_add_entities: AddConfigEntryEntitiesCallback,
    known: set[str],
) -> None:
    """Add entities for new keys and remove the ones whose key is gone."""
    keys = set(wanted())
    new = keys - known
    if new:
        known.update(new)
        async_add_entities([create(key) for key in sorted(new)])
    gone = known - keys
    if gone:
        registry = er.async_get(hass)
        for key in gone:
            known.discard(key)
            entity_id = registry.async_get_entity_id(
                platform_domain, DOMAIN, f"{unique_id_prefix}{key}"
            )
            if entity_id:
                registry.async_remove(entity_id)
