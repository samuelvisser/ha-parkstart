"""Shared entity helpers for ParkStart."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import TemplateError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.template import Template
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .api import Plate
from .const import CONF_NAME_TEMPLATE, DOMAIN, VERSION
from .coordinator import ParkStartConfigEntry, ParkStartCoordinator

_LOGGER = logging.getLogger(__name__)


def guest_name(hass: HomeAssistant, template: str | None, plate: Plate, account: str) -> str | None:
    """A guest switch's name from the user's name template, or None without one.

    Variables: name (the label, or the plate when it has none), label (the name
    saved with the plate in ParkStart, may be empty), plate and account (the
    config entry's title).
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
        sw_version=VERSION,
        entry_type=DeviceEntryType.SERVICE,
        configuration_url=entry.data.get("portal_url"),
    )


def plate_key(plate: Plate) -> str:
    """A guest's key: the permit id and the plate (a plate can be on two permits)."""
    return f"{plate.permit_id}_{plate.plate}"


def guest_entity_id(
    domain: str, entry: ParkStartConfigEntry, plate: Plate, suffix: str = ""
) -> str:
    """The entity id a guest's new entity gets: the account's and the plate, never
    the guest's name (names change, a plate doesn't)."""
    return f"{domain}.{slugify(' '.join(filter(None, (entry.title, plate.plate, suffix))))}"


def guest_of_device(hass: HomeAssistant, device: dr.DeviceEntry) -> tuple[str, str] | None:
    """The account (config entry id) and plate of a guest's device, if it is one."""
    for domain, ident in device.identifiers:
        if domain != DOMAIN or "_guest_" not in ident:
            continue
        entry_id, key = ident.split("_guest_", 1)
        if hass.config_entries.async_get_entry(entry_id):
            return entry_id, key.rsplit("_", 1)[-1]
    return None


def guest_device_id(entry: ParkStartConfigEntry, key: str) -> str:
    """The identifier of a guest's device, by the guest's key (permit id and plate)."""
    return f"{entry.entry_id}_guest_{key}"


def guest_device_info(
    hass: HomeAssistant, entry: ParkStartConfigEntry, key: str, plate: Plate | None
) -> DeviceInfo:
    """A guest's own device, under the account's. Its model is the licence plate, so
    the plate shows wherever the device does, HomeKit's accessory details included.
    Its name is the guest's, from the name template if there is one."""
    plate_text = plate.plate if plate else key.split("_", 1)[-1]
    name = (
        guest_name(hass, entry.options.get(CONF_NAME_TEMPLATE), plate, entry.title)
        if plate
        else None
    ) or f"{entry.title} {plate.name if plate else plate_text}"
    return DeviceInfo(
        identifiers={(DOMAIN, guest_device_id(entry, key))},
        name=name,
        manufacturer="ParkStart",
        model=plate_text,
        sw_version=VERSION,
        entry_type=DeviceEntryType.SERVICE,
        via_device=(DOMAIN, entry.entry_id),
    )


@callback
def remove_stale_guest_devices(
    hass: HomeAssistant, entry: ParkStartConfigEntry, keys: Iterable[str]
) -> None:
    """Take the account off the devices of guests that are gone."""
    wanted = {guest_device_id(entry, key) for key in keys}
    prefix = guest_device_id(entry, "")
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        idents = {i for d, i in device.identifiers if d == DOMAIN and i.startswith(prefix)}
        if idents and not idents & wanted:
            registry.async_update_device(device.id, remove_config_entry_id=entry.entry_id)


class GuestEntity(CoordinatorEntity[ParkStartCoordinator]):
    """An entity on a guest's own device, following that guest's plate."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ParkStartCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_device_info = guest_device_info(
            coordinator.hass, coordinator.config_entry, key, self._plate
        )

    @property
    def _plate(self) -> Plate | None:
        if self.coordinator.data is None:
            return None
        return next(
            (p for p in self.coordinator.data.all_plates() if plate_key(p) == self._key),
            None,
        )

    @property
    def available(self) -> bool:
        return super().available and self._plate is not None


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
