"""Guest settings, and parking that follows a guest's devices.

A guest can have arrival entities, such as the device trackers of their phones
on the home Wi-Fi. Each has an arrival mode:

- start and stop (the default): when it comes home, parking starts. Once all of
  the guest's devices have been away for the leave delay, parking that arrival
  started stops again. Parking started any other way (a switch, a schedule, the
  app) is never stopped by such a departure.
- stop only: for someone who doesn't always come by car. Arriving starts
  nothing, but when it left while the car was parked, and all of the guest's
  devices have been away for the leave delay, whatever parking the guest has
  running stops: leaving while parked means leaving by car.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_HOME, STATE_NOT_HOME, STATE_OFF, STATE_ON
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import normalize_plate
from .const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import ParkStartCoordinator

_LOGGER = logging.getLogger(__name__)

ARRIVED_STATES = {STATE_HOME, STATE_ON}
AWAY_STATES = {STATE_NOT_HOME, STATE_OFF}
DEFAULT_LEAVE_DELAY_MINUTES = 30


# Domains whose entities can tell that someone is home.
ARRIVAL_DOMAINS = ("device_tracker", "person", "binary_sensor")
# A device switched off by its integration counts as new this long after it
# was first seen; older ones are still listed, apart.
NEW_DEVICE_AGE = timedelta(days=30)


def switched_off_devices(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Device trackers their integration switched off, newest first: some routers
    add every new client like that, such as a guest's phone that just joined the
    Wi-Fi. Home Assistant can't tell whether they are online (they have no
    state), so each says only whether it is new. Picking one as an arrival device
    switches it on. Trackers switched off by hand are left out."""
    since = dt_util.utcnow() - NEW_DEVICE_AGE
    found = [
        entry
        for entry in er.async_get(hass).entities.values()
        if entry.domain == "device_tracker"
        and entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    ]
    found.sort(key=lambda entry: entry.created_at, reverse=True)
    devices = dr.async_get(hass)
    result = []
    for entry in found:
        device = devices.async_get(entry.device_id) if entry.device_id else None
        result.append(
            {
                "entity_id": entry.entity_id,
                # A router's client often has no entity name, only a device name.
                "name": entry.name
                or entry.original_name
                or (device and (device.name_by_user or device.name))
                or "",
                "mac": _mac(device),
                "created_at": entry.created_at.isoformat(),
                "new": entry.created_at >= since,
            }
        )
    return result


def _mac(device: dr.DeviceEntry | None) -> str:
    """A device's network (Wi-Fi) address, as its integration registered it."""
    if device is None:
        return ""
    return next(
        (value for kind, value in device.connections if kind == dr.CONNECTION_NETWORK_MAC), ""
    )


class ArrivalMode(StrEnum):
    """What one arrival device does."""

    # Arriving starts parking; leaving stops parking that the arrival started.
    START_AND_STOP = "start_and_stop"
    # Arriving starts nothing; leaving while parked stops the guest's parking.
    STOP_ONLY = "stop_only"


def _modes(data: Any, entities: tuple[str, ...]) -> dict[str, ArrivalMode]:
    """Each device's arrival mode, keeping only devices of the guest and only
    modes other than the default."""
    modes: dict[str, ArrivalMode] = {}
    for entity_id, mode in (data or {}).items():
        try:
            mode = ArrivalMode(mode)
        except ValueError:
            continue
        if entity_id in entities and mode is not ArrivalMode.START_AND_STOP:
            modes[entity_id] = mode
    return modes


@dataclass(slots=True)
class GuestSettings:
    """What Home Assistant keeps about a guest besides what ParkStart stores."""

    arrival_entities: tuple[str, ...] = ()
    leave_delay: int = DEFAULT_LEAVE_DELAY_MINUTES
    # Devices whose mode isn't the default (start and stop).
    arrival_modes: dict[str, ArrivalMode] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.arrival_entities = tuple(dict.fromkeys(self.arrival_entities))
        self.arrival_modes = _modes(self.arrival_modes, self.arrival_entities)

    def mode(self, entity_id: str) -> ArrivalMode:
        return self.arrival_modes.get(entity_id, ArrivalMode.START_AND_STOP)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GuestSettings:
        return cls(
            arrival_entities=tuple(data.get("arrival_entities") or ()),
            leave_delay=int(data.get("leave_delay", DEFAULT_LEAVE_DELAY_MINUTES)),
            arrival_modes=data.get("arrival_modes") or {},
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "arrival_entities": list(self.arrival_entities),
            "leave_delay": self.leave_delay,
            "arrival_modes": {e: str(m) for e, m in self.arrival_modes.items()},
        }


class GuestManager:
    """Keeps guest settings and acts on arrivals and departures."""

    def __init__(self, hass: HomeAssistant, coordinator: ParkStartCoordinator) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self._store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}.{coordinator.config_entry.entry_id}.guests"
        )
        self.settings: dict[str, GuestSettings] = {}
        # Plate -> id of the session an arrival started.
        self._arrival_sessions: dict[str, int] = {}
        self._unsub_track: CALLBACK_TYPE | None = None
        self._leave_timers: dict[str, CALLBACK_TYPE] = {}
        # Plate -> when the leave timer stops parking, and whether it stops
        # whatever runs (a stop-only device left) or only the arrival's session.
        self._leave_due: dict[str, tuple[datetime, bool]] = {}

    async def async_setup(self) -> None:
        stored = await self._store.async_load() or {}
        self.settings = {
            plate: GuestSettings.from_dict(data) for plate, data in stored.get("guests", {}).items()
        }
        self._arrival_sessions = {
            plate: int(session_id)
            for plate, session_id in (stored.get("arrival_sessions") or {}).items()
        }
        self._track()

    @callback
    def async_unload(self) -> None:
        if self._unsub_track:
            self._unsub_track()
            self._unsub_track = None
        for cancel in self._leave_timers.values():
            cancel()
        self._leave_timers.clear()
        self._leave_due.clear()

    def leave_stop_at(self, plate: str) -> datetime | None:
        """When parking stops because the guest left, if it is going to."""
        plate = normalize_plate(plate)
        if (due := self._leave_due.get(plate)) is None:
            return None
        at, stop_any = due
        running = self.coordinator.running_session(plate)
        if running is None:
            return None
        if not stop_any and running.session_id != self._arrival_sessions.get(plate):
            return None
        return at

    @callback
    def _cancel_leave(self, plate: str) -> None:
        if cancel := self._leave_timers.pop(plate, None):
            cancel()
        if self._leave_due.pop(plate, None) is not None:
            self.coordinator.async_update_listeners()

    def get(self, plate: str) -> GuestSettings:
        return self.settings.get(normalize_plate(plate), GuestSettings())

    async def async_set(self, plate: str, settings: GuestSettings) -> None:
        """Change a guest's settings. A picked device that its integration added
        switched off (as some routers do with new clients) is switched on."""
        registry = er.async_get(self.hass)
        for entity_id in settings.arrival_entities:
            if self.hass.states.get(entity_id) is not None:
                continue
            entry = registry.async_get(entity_id)
            if entry is None or entry.disabled_by is None:
                raise HomeAssistantError(f"{entity_id} does not exist")
            _LOGGER.info("Switching on %s, picked as an arrival device", entity_id)
            registry.async_update_entity(entity_id, disabled_by=None)
        key = normalize_plate(plate)
        if settings == GuestSettings():
            self.settings.pop(key, None)
        else:
            self.settings[key] = settings
        self._save()
        self._track()

    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {
                "guests": {plate: s.to_dict() for plate, s in self.settings.items()},
                "arrival_sessions": self._arrival_sessions,
            },
            1,
        )

    def _track(self) -> None:
        if self._unsub_track:
            self._unsub_track()
            self._unsub_track = None
        entities = sorted({e for s in self.settings.values() for e in s.arrival_entities})
        if entities:
            self._unsub_track = async_track_state_change_event(
                self.hass, entities, self._async_state_changed
            )

    async def _async_state_changed(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if old is None or new is None:
            return
        entity_id = event.data["entity_id"]
        plates = [p for p, s in self.settings.items() if entity_id in s.arrival_entities]
        # Only a real move counts: coming back from unknown or unavailable (a
        # restart, a reconnect) must not start a paid session.
        if old.state in AWAY_STATES and new.state in ARRIVED_STATES:
            for plate in plates:
                await self._async_arrived(plate, entity_id)
        elif old.state in ARRIVED_STATES and new.state in AWAY_STATES:
            for plate in plates:
                if not self._any_home(plate):
                    self._left(plate)

    def _any_home(self, plate: str) -> bool:
        """Whether any of the guest's arrival devices is home."""
        for entity_id in self.get(plate).arrival_entities:
            state = self.hass.states.get(entity_id)
            if state is not None and state.state in ARRIVED_STATES:
                return True
        return False

    def _left_while_parked(self, plate: str) -> bool:
        """Whether a stop-only device of the guest left while the car was parked."""
        running = self.coordinator.running_session(plate)
        if running is None:
            return False
        settings = self.get(plate)
        for entity_id in settings.arrival_entities:
            if settings.mode(entity_id) is not ArrivalMode.STOP_ONLY:
                continue
            state = self.hass.states.get(entity_id)
            if state is None or state.state not in AWAY_STATES:
                continue
            if state.last_changed > running.start:
                return True
        return False

    async def _async_arrived(self, plate: str, entity_id: str) -> None:
        self._cancel_leave(plate)
        if self.get(plate).mode(entity_id) is ArrivalMode.STOP_ONLY:
            return
        if self.coordinator.running_session(plate) is not None:
            return
        saved = self.coordinator.find_plate(plate)
        _LOGGER.info("%s arrived, starting parking", saved.name if saved else plate)
        try:
            await self.coordinator.async_start(
                plate,
                self.coordinator.default_end(),
                saved.permit_id if saved else None,
                automatic=True,
            )
        except HomeAssistantError as err:
            _LOGGER.error("Could not start parking on arrival of %s: %s", plate, err)
            return
        if session := self.coordinator.running_session(plate):
            self._arrival_sessions[plate] = session.session_id
            self._save()

    @callback
    def _left(self, plate: str) -> None:
        # A stop-only device that left while parked: the guest left by car.
        stop_any = self._left_while_parked(plate)
        if not stop_any and plate not in self._arrival_sessions:
            return
        self._cancel_leave(plate)
        delay = timedelta(minutes=self.get(plate).leave_delay)

        async def stop(_now: Any) -> None:
            self._leave_timers.pop(plate, None)
            self._leave_due.pop(plate, None)
            self.coordinator.async_update_listeners()
            session_id = self._arrival_sessions.pop(plate, None)
            self._save()
            running = self.coordinator.running_session(plate)
            if running is None:
                return
            # Start and stop: stop only the session the arrival started, never a
            # later one. Stop only: whatever is running, however it started.
            if not stop_any and running.session_id != session_id:
                return
            _LOGGER.info("%s left, stopping parking", plate)
            try:
                await self.coordinator.async_stop(plate)
            except HomeAssistantError as err:
                _LOGGER.error("Could not stop parking for %s: %s", plate, err)

        self._leave_timers[plate] = async_call_later(self.hass, delay, stop)
        self._leave_due[plate] = (dt_util.utcnow() + delay, stop_any)
        self.coordinator.async_update_listeners()
