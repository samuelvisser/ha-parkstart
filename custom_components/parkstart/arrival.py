"""Guest settings, and parking that follows a guest's devices.

A guest can have arrival entities, such as the device trackers of their phones
on the home Wi-Fi. What they do depends on the guest's arrival mode:

- start and stop (the default): when one of them comes home, parking starts.
  Once all of them have been away for the guest's leave delay, parking that
  arrival started stops again. Parking started any other way (a switch, a
  schedule, the app) is never stopped by a departure.
- stop only: for a guest who doesn't always come by car. Arriving starts
  nothing, but once all of them have been away for the leave delay, whatever
  parking the guest has running stops: leaving while parked means leaving by car.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_HOME, STATE_NOT_HOME, STATE_OFF, STATE_ON
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.storage import Store

from .api import normalize_plate
from .const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import ParkStartCoordinator

_LOGGER = logging.getLogger(__name__)

ARRIVED_STATES = {STATE_HOME, STATE_ON}
AWAY_STATES = {STATE_NOT_HOME, STATE_OFF}
DEFAULT_LEAVE_DELAY_MINUTES = 30


class ArrivalMode(StrEnum):
    """What a guest's arrival devices do."""

    # Arriving starts parking; leaving stops parking that the arrival started.
    START_AND_STOP = "start_and_stop"
    # Arriving starts nothing; leaving stops any parking the guest has running.
    STOP_ONLY = "stop_only"


@dataclass(slots=True)
class GuestSettings:
    """What Home Assistant keeps about a guest besides what ParkStart stores."""

    arrival_entities: tuple[str, ...] = ()
    leave_delay: int = DEFAULT_LEAVE_DELAY_MINUTES
    arrival_mode: ArrivalMode = ArrivalMode.START_AND_STOP

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GuestSettings:
        try:
            mode = ArrivalMode(data.get("arrival_mode", ArrivalMode.START_AND_STOP))
        except ValueError:
            mode = ArrivalMode.START_AND_STOP
        return cls(
            arrival_entities=tuple(dict.fromkeys(data.get("arrival_entities") or [])),
            leave_delay=int(data.get("leave_delay", DEFAULT_LEAVE_DELAY_MINUTES)),
            arrival_mode=mode,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "arrival_entities": list(self.arrival_entities),
            "leave_delay": self.leave_delay,
            "arrival_mode": str(self.arrival_mode),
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

    def get(self, plate: str) -> GuestSettings:
        return self.settings.get(normalize_plate(plate), GuestSettings())

    async def async_set(self, plate: str, settings: GuestSettings) -> None:
        """Change a guest's settings."""
        for entity_id in settings.arrival_entities:
            if self.hass.states.get(entity_id) is None:
                raise HomeAssistantError(f"{entity_id} does not exist")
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
                await self._async_arrived(plate)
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

    async def _async_arrived(self, plate: str) -> None:
        if cancel := self._leave_timers.pop(plate, None):
            cancel()
        if self.get(plate).arrival_mode is ArrivalMode.STOP_ONLY:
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
        stop_any = self.get(plate).arrival_mode is ArrivalMode.STOP_ONLY
        if stop_any and self.coordinator.running_session(plate) is None:
            return  # not parked, so not leaving by car
        if not stop_any and plate not in self._arrival_sessions:
            return
        if cancel := self._leave_timers.pop(plate, None):
            cancel()
        delay = timedelta(minutes=self.get(plate).leave_delay)

        async def stop(_now: Any) -> None:
            self._leave_timers.pop(plate, None)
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
