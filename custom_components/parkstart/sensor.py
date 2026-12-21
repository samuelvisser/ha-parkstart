"""Sensor: the number of active and planned parking sessions."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import ParkStartConfigEntry, ParkStartCoordinator
from .entity import (
    GuestEntity,
    ParkStartEntity,
    guest_entity_id,
    plate_key,
    sync_dynamic_entities,
)

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ParkStartConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        ActiveSessionsSensor(coordinator),
        MonthCostSensor(coordinator),
    ]
    entities.extend(
        BalanceSensor(coordinator, permit_id) for permit_id in coordinator.data.balances
    )
    async_add_entities(entities)

    # Each guest's device gets one of each of these sensors.
    known: dict[type[GuestSensor], set[str]] = {cls: set() for cls in GUEST_SENSORS}

    @callback
    def sync_guests() -> None:
        if coordinator.data is None:
            return
        for cls in GUEST_SENSORS:
            sync_dynamic_entities(
                hass,
                entry,
                "sensor",
                f"{entry.entry_id}_{cls.key_name}_",
                lambda: (plate_key(p) for p in coordinator.data.all_plates()),
                lambda key, cls=cls: cls(coordinator, key),
                async_add_entities,
                known[cls],
            )

    sync_guests()
    entry.async_on_unload(coordinator.async_add_listener(sync_guests))


class ActiveSessionsSensor(ParkStartEntity, SensorEntity):
    """How many cars park right now, with every active and planned session listed."""

    _attr_translation_key = "active_sessions"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: ParkStartCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_active_sessions"

    @property
    def native_value(self) -> int:
        now = dt_util.utcnow()
        return sum(1 for s in self.coordinator.data.sessions if s.is_running(now))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        sessions = []
        for session in sorted(self.coordinator.data.sessions, key=lambda s: s.start):
            plate = self.coordinator.find_plate(session.plate, session.permit_id)
            sessions.append(
                {
                    "name": plate.name if plate else session.label or session.plate,
                    "license_plate": session.plate,
                    "start": session.start.isoformat(),
                    "end": session.end.isoformat(),
                    "cost": session.cost,
                    "zone": session.zone,
                }
            )
        return {"sessions": sessions}


class MonthCostSensor(ParkStartEntity, SensorEntity):
    """What parking cost this month, counted from sessions Home Assistant saw end.

    The portal lists only active and planned sessions, so a session that starts
    and ends between two updates is not counted.
    """

    _attr_translation_key = "month_cost"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "EUR"

    def __init__(self, coordinator: ParkStartCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_month_cost"

    @property
    def native_value(self) -> float:
        now = dt_util.utcnow()
        running = sum(s.cost or 0.0 for s in self.coordinator.data.sessions if s.is_running(now))
        return round(self.coordinator.cost_total + running, 2)

    @property
    def last_reset(self) -> datetime | None:
        return dt_util.start_of_local_day(
            dt_util.parse_datetime(f"{self.coordinator.cost_month}-01T00:00:00")
        )


class BalanceSensor(ParkStartEntity, SensorEntity):
    """The money left on a permit."""

    _attr_translation_key = "balance"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = "EUR"

    def __init__(self, coordinator: ParkStartCoordinator, permit_id: int) -> None:
        super().__init__(coordinator)
        self._permit_id = permit_id
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_balance_{permit_id}"
        permits = coordinator.data.permits
        if len(permits) > 1 and permit_id in permits:
            self._attr_translation_key = "balance_permit"
            self._attr_translation_placeholders = {"permit": permits[permit_id].title}

    @property
    def available(self) -> bool:
        return super().available and self._permit_id in self.coordinator.data.balances

    @property
    def native_value(self) -> float | None:
        balance = self.coordinator.data.balances.get(self._permit_id)
        return balance.amount if balance else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        balance = self.coordinator.data.balances.get(self._permit_id)
        permit = self.coordinator.data.permits.get(self._permit_id)
        return {
            "permit": permit.title if permit else None,
            "resets_at": balance.resets_at if balance else None,
        }


class GuestSensor(GuestEntity, SensorEntity):
    """A sensor on a guest's device. key_name is its translation key and the middle of
    its unique id; the entity id is the plate plus that name, never the guest's name."""

    key_name: str

    def __init__(self, coordinator: ParkStartCoordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._attr_translation_key = self.key_name
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{self.key_name}_{key}"
        if plate := self._plate:
            self.entity_id = guest_entity_id(
                "sensor", coordinator.config_entry, plate, self.key_name.replace("_", " ")
            )


class ParkedUntilSensor(GuestSensor):
    """When the guest's parking ends; unknown while the car isn't parked."""

    key_name = "parked_until"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        plate = self._plate
        if plate is None:
            return None
        running = self.coordinator.running_session(plate.plate, plate.permit_id)
        return running.end if running else None


class LicensePlateSensor(GuestSensor):
    """The guest's licence plate, in the device's Diagnostic section."""

    key_name = "license_plate"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str | None:
        plate = self._plate
        return plate.plate if plate else None


GUEST_SENSORS: tuple[type[GuestSensor], ...] = (ParkedUntilSensor, LicensePlateSensor)
