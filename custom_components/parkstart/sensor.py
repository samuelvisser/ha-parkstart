"""Sensor: the number of active and planned parking sessions."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import ParkStartConfigEntry, ParkStartCoordinator
from .entity import ParkStartEntity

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
        running = sum(
            s.cost or 0.0 for s in self.coordinator.data.sessions if s.is_running(now)
        )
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
