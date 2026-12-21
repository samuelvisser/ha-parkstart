"""Reminders about guest cars that have been parked for a long time.

Once a guest session has lasted the configured number of hours, a notification
goes to the reminder services, and then again after every repeat interval for
as long as the session runs. Subscriptions (such as a resident's own car) are
never reminded about. Sent reminders survive a restart, so none is repeated
early.
"""

from __future__ import annotations

import contextlib
import logging
from datetime import datetime, time, timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import ParkingSession
from .const import (
    CONF_REMIND_AFTER_HOURS,
    CONF_REMIND_QUIET_END,
    CONF_REMIND_QUIET_START,
    CONF_REMIND_REPEAT_HOURS,
    CONF_REMIND_SERVICES,
    DEFAULT_REMIND_AFTER_HOURS,
    DEFAULT_REMIND_REPEAT_HOURS,
    DOMAIN,
    EVENT_LONG_PARKING,
)
from .coordinator import ParkStartConfigEntry, ParkStartCoordinator

_LOGGER = logging.getLogger(__name__)

CHECK_INTERVAL = timedelta(minutes=1)

TEXT = {
    "en": {
        "title": "Still parked",
        "message": "{name} ({plate}) has been parked for {hours} hours, until {end}.",
    },
    "nl": {
        "title": "Nog steeds geparkeerd",
        "message": "{name} ({plate}) staat al {hours} uur geparkeerd, tot {end}.",
    },
}


def _parse_time(value: object) -> time | None:
    if isinstance(value, time):
        return value
    if not value:
        return None
    return dt_util.parse_time(str(value))


def in_quiet_hours(now: time, start: time | None, end: time | None) -> bool:
    """Whether a local time falls in the quiet hours, which may span midnight."""
    if start is None or end is None or start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end


def reminders_due(
    session: ParkingSession, now: datetime, after: timedelta, repeat: timedelta
) -> int:
    """How many reminders a session should have had by now (0 before `after`)."""
    if not session.is_running(now):
        return 0
    elapsed = now - session.start
    if elapsed < after:
        return 0
    if repeat <= timedelta(0):
        return 1
    return 1 + int((elapsed - after) / repeat)


class ReminderManager:
    """Sends the long-parking reminders of one account."""

    def __init__(self, hass: HomeAssistant, coordinator: ParkStartCoordinator) -> None:
        self.hass = hass
        self.coordinator = coordinator
        entry: ParkStartConfigEntry = coordinator.config_entry
        options = entry.options
        self.entry = entry
        self._services: list[str] = list(options.get(CONF_REMIND_SERVICES, []))
        self._after = timedelta(
            hours=float(options.get(CONF_REMIND_AFTER_HOURS, DEFAULT_REMIND_AFTER_HOURS))
        )
        self._repeat = timedelta(
            hours=float(options.get(CONF_REMIND_REPEAT_HOURS, DEFAULT_REMIND_REPEAT_HOURS))
        )
        self._quiet_start = _parse_time(options.get(CONF_REMIND_QUIET_START))
        self._quiet_end = _parse_time(options.get(CONF_REMIND_QUIET_END))
        self._store: Store[dict[str, int]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.reminders")
        # Session id -> reminders sent so far.
        self.sent: dict[int, int] = {}
        self._unsub: CALLBACK_TYPE | None = None

    async def async_setup(self) -> None:
        stored = await self._store.async_load() or {}
        self.sent = {int(k): int(v) for k, v in stored.items()}
        if self._after > timedelta(0):
            self._unsub = async_track_time_interval(self.hass, self.async_check, CHECK_INTERVAL)

    @callback
    def async_unload(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {str(k): v for k, v in self.sent.items()}, 1)

    async def async_check(self, _now: datetime | None = None) -> None:
        """Send every reminder that is due. In quiet hours they wait; once the
        quiet hours are over, one reminder goes out for each car still parked."""
        now = dt_util.utcnow()
        quiet = in_quiet_hours(dt_util.as_local(now).time(), self._quiet_start, self._quiet_end)
        sessions = self.coordinator.guest_sessions()
        running = {s.session_id for s in sessions if s.is_running(now)}
        changed = False
        for session_id in [k for k in self.sent if k not in running]:
            del self.sent[session_id]
            changed = True
        for session in sessions:
            due = reminders_due(session, now, self._after, self._repeat)
            if quiet or due <= self.sent.get(session.session_id, 0):
                continue
            self.sent[session.session_id] = due
            changed = True
            await self._async_remind(session, now)
        if changed:
            self._save()

    async def _async_remind(self, session: ParkingSession, now: datetime) -> None:
        plate = self.coordinator.find_plate(session.plate, session.permit_id)
        name = plate.name if plate else session.label or session.plate
        hours = int((now - session.start).total_seconds() // 3600)
        self.hass.bus.async_fire(
            EVENT_LONG_PARKING,
            {
                "config_entry_id": self.entry.entry_id,
                "session_id": session.session_id,
                "license_plate": session.plate,
                "name": name,
                "permit_id": session.permit_id,
                "start": session.start.isoformat(),
                "end": session.end.isoformat(),
                "hours": hours,
            },
        )
        if not self._services:
            return
        text = TEXT.get(self.hass.config.language.split("-")[0], TEXT["en"])
        end = dt_util.as_local(session.end)
        end_text = end.strftime("%H:%M" if end.date() == dt_util.now().date() else "%d-%m %H:%M")
        payload: dict[str, Any] = {
            "title": text["title"],
            "message": text["message"].format(
                name=name, plate=session.plate, hours=hours, end=end_text
            ),
            "data": {"tag": f"parkstart_long_{session.session_id}", "group": "parkstart"},
        }
        for service in self._services:
            domain, _, service_name = service.partition(".")
            if not service_name:
                domain, service_name = "notify", domain
            with contextlib.suppress(HomeAssistantError):
                await self.hass.services.async_call(domain, service_name, payload, blocking=False)
