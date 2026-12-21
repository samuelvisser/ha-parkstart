"""Switches: one per saved guest (parking on/off) and one per schedule's next visit."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import slugify

from .api import Plate, normalize_plate
from .coordinator import ParkStartConfigEntry, ParkStartCoordinator
from .entity import (
    ParkStartEntity,
    device_info,
    guest_device_info,
    remove_stale_guest_devices,
    sync_dynamic_entities,
)
from .schedule import ScheduleManager

PARALLEL_UPDATES = 1


def _plate_key(plate: Plate) -> str:
    return f"{plate.permit_id}_{plate.plate}"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ParkStartConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    guest_prefix = f"{entry.entry_id}_guest_"
    known_guests: set[str] = set()

    @callback
    def sync_guests() -> None:
        if coordinator.data is None:
            return
        sync_dynamic_entities(
            hass,
            entry,
            "switch",
            guest_prefix,
            lambda: (_plate_key(p) for p in coordinator.data.all_plates()),
            lambda key: GuestParkingSwitch(coordinator, key),
            async_add_entities,
            known_guests,
        )
        remove_stale_guest_devices(
            hass, entry, (_plate_key(p) for p in coordinator.data.all_plates())
        )

    sync_guests()
    entry.async_on_unload(coordinator.async_add_listener(sync_guests))

    schedule = coordinator.schedule
    if schedule is None:
        return
    visit_prefix = f"{entry.entry_id}_visit_"
    known_series: set[str] = set()

    @callback
    def sync_series() -> None:
        sync_dynamic_entities(
            hass,
            entry,
            "switch",
            visit_prefix,
            lambda: schedule.next_visits.keys(),
            lambda key: NextVisitSwitch(coordinator, key),
            async_add_entities,
            known_series,
        )

    sync_series()
    entry.async_on_unload(schedule.async_add_listener(sync_series))


class GuestParkingSwitch(ParkStartEntity, SwitchEntity):
    """On while the guest's car may park; turning it on starts paid parking."""

    def __init__(self, coordinator: ParkStartCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_guest_{key}"
        # Each guest has a device of its own, named after the guest; the switch is
        # its main feature, so it goes by the device's name.
        self._attr_name = None
        plate = self._plate
        entry = coordinator.config_entry
        self._attr_device_info = guest_device_info(coordinator.hass, entry, key, plate)
        # The plate is part of a new switch's entity id: a guest saved again under a
        # new plate (and the same name) gets a new entity id, not the old one's.
        # Entities already registered keep theirs.
        if plate:
            parts = [entry.title, plate.name]
            if normalize_plate(plate.name) != plate.plate:
                parts.append(plate.plate)
            self.entity_id = f"switch.{slugify(' '.join(parts))}"

    @property
    def _plate(self) -> Plate | None:
        if self.coordinator.data is None:
            return None
        return next(
            (p for p in self.coordinator.data.all_plates() if _plate_key(p) == self._key),
            None,
        )

    @property
    def available(self) -> bool:
        return super().available and self._plate is not None

    @property
    def is_on(self) -> bool:
        plate = self._plate
        return bool(
            plate
            and (
                self.coordinator.running_session(plate.plate, plate.permit_id)
                or self.coordinator.pending_start(plate.plate)
            )
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        plate = self._plate
        if plate is None:
            return {}
        running = self.coordinator.running_session(plate.plate, plate.permit_id)
        planned = [
            s
            for s in self.coordinator.sessions_for(plate.plate, plate.permit_id)
            if s is not running
        ]
        pending = self.coordinator.pending_start(plate.plate)
        return {
            "license_plate": plate.plate,
            "start_pending_until": pending.due.isoformat() if pending else None,
            "permit_id": plate.permit_id,
            "vehicle": plate.vehicle or None,
            "color": plate.color or None,
            "session_start": running.start.isoformat() if running else None,
            "session_end": running.end.isoformat() if running else None,
            "cost": running.cost if running else None,
            "started_by": self.coordinator.started_by(running) if running else None,
            "guest_parking": self.coordinator.is_guest_session(running) if running else None,
            "limit_end": self.coordinator.deadline(running).isoformat()
            if running and self.coordinator.is_guest_session(running)
            else None,
            "arrival_entities": list(self.coordinator.guests.get(plate.plate).arrival_entities)
            if self.coordinator.guests
            else [],
            "planned_sessions": [
                {"start": s.start.isoformat(), "end": s.end.isoformat()} for s in planned
            ],
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        plate = self._plate
        if plate and self._attr_name != plate.name:
            self._attr_name = plate.name
        super()._handle_coordinator_update()

    async def async_turn_on(self, **kwargs: Any) -> None:
        plate = self._plate
        if plate is None:
            return
        # Waits out the start delay, so a switch turned on by mistake costs nothing.
        await self.coordinator.async_start_delayed(
            plate.plate, self.coordinator.default_end(), plate.permit_id
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        plate = self._plate
        if plate is None:
            return
        await self.coordinator.async_stop(plate.plate, plate.permit_id)


class NextVisitSwitch(SwitchEntity):
    """On when the schedule's next visit gets parking; off skips only that visit."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "next_visit"

    def __init__(self, coordinator: ParkStartCoordinator, series_key: str) -> None:
        self._coordinator = coordinator
        self._series_key = series_key
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_visit_{series_key}"
        self._attr_device_info = device_info(entry)
        visit = self._schedule.next_visits.get(series_key)
        self._attr_translation_placeholders = {
            "name": visit.summary if visit else series_key.rsplit("|", 1)[-1]
        }

    @property
    def _schedule(self) -> ScheduleManager:
        schedule = self._coordinator.schedule
        assert schedule is not None  # these switches only exist with a schedule
        return schedule

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._schedule.async_add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._series_key in self._schedule.next_visits

    @property
    def is_on(self) -> bool:
        return self._schedule.is_next_enabled(self._series_key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        visit = self._schedule.next_visits.get(self._series_key)
        if visit is None:
            return {}
        return {
            "guest": visit.summary,
            "start": visit.start.isoformat(),
            "end": visit.end.isoformat(),
            "calendar": visit.calendar,
            "recurring": visit.recurring,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._schedule.set_next_enabled(self._series_key, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._schedule.set_next_enabled(self._series_key, False)
