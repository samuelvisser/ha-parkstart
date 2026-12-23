"""Guest parking schedules, read from Home Assistant calendars.

Each calendar event is a visit. Its title names the guest: the label of a plate
saved in ParkStart, or a licence plate. A plate in the description works too.
When a visit starts, parking starts for that guest until the visit ends.

Every recurring event (series) also gets a switch for its next visit. Turning it
off skips only that one visit; the series itself stays as it is.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.components import persistent_notification
from homeassistant.components.calendar import CalendarEvent
from homeassistant.components.calendar.const import DATA_COMPONENT
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import normalize_plate
from .const import (
    CONF_CALENDARS,
    CONF_LOOKAHEAD_DAYS,
    DEFAULT_LOOKAHEAD_DAYS,
    DOMAIN,
    EVENT_SCHEDULE_FAILED,
    SCHEDULE_REFRESH_INTERVAL,
)

if TYPE_CHECKING:
    from .coordinator import ParkStartCoordinator

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
# Dutch plates are 6 characters; allow some room for other countries.
_PLATE_TOKEN_RE = re.compile(r"\b[A-Za-z0-9][A-Za-z0-9-]{3,9}\b")
# Visits that ended longer ago than this are forgotten.
HANDLED_RETENTION = timedelta(days=2)


@dataclass(frozen=True, slots=True)
class Visit:
    """One occurrence of a calendar event."""

    calendar: str
    series_key: str
    summary: str
    description: str
    start: datetime
    end: datetime
    recurring: bool
    uid: str | None = None
    rrule: str | None = None

    @property
    def key(self) -> str:
        return f"{self.series_key}|{self.start.isoformat()}"


def _as_utc(value: date | datetime) -> datetime:
    """Turn an event bound into an aware UTC time. All-day events cover whole days."""
    if isinstance(value, datetime):
        return dt_util.as_utc(value if value.tzinfo else dt_util.as_local(value))
    return dt_util.as_utc(datetime.combine(value, time.min, dt_util.get_default_time_zone()))


def _series_key(calendar: str, event: CalendarEvent) -> str:
    return f"{calendar}|{event.uid or event.summary.strip().casefold()}"


def plate_candidates(text: str) -> list[str]:
    """Licence plates that might be in a text: tokens with both letters and digits."""
    found: list[str] = []
    for token in _PLATE_TOKEN_RE.findall(text or ""):
        plate = normalize_plate(token)
        if (
            4 <= len(plate) <= 8
            and any(c.isdigit() for c in plate)
            and any(c.isalpha() for c in plate)
            and plate not in found
        ):
            found.append(plate)
    return found


class ScheduleManager:
    """Starts parking for calendar visits and keeps the skip state of next visits."""

    def __init__(self, hass: HomeAssistant, coordinator: ParkStartCoordinator) -> None:
        self.hass = hass
        self.coordinator = coordinator
        entry = coordinator.config_entry
        self._calendars: list[str] = list(entry.options.get(CONF_CALENDARS, []))
        self._lookahead = timedelta(
            days=entry.options.get(CONF_LOOKAHEAD_DAYS, DEFAULT_LOOKAHEAD_DAYS)
        )
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.schedule"
        )
        self._skipped: dict[str, str] = {}
        self._handled: dict[str, str] = {}
        self.next_visits: dict[str, Visit] = {}
        self._ongoing: list[Visit] = []
        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[CALLBACK_TYPE] = []
        self._timer: CALLBACK_TYPE | None = None

    # -- lifecycle -----------------------------------------------------------

    async def async_setup(self) -> None:
        stored = await self._store.async_load() or {}
        self._skipped = dict(stored.get("skipped", {}))
        self._handled = dict(stored.get("handled", {}))
        if not self._calendars:
            return
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._async_interval_refresh, SCHEDULE_REFRESH_INTERVAL
            )
        )
        self._unsubs.append(
            async_track_state_change_event(self.hass, self._calendars, self._async_calendar_changed)
        )

    @callback
    def async_unload(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._timer:
            self._timer()
            self._timer = None

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        self._listeners.append(listener)

        @callback
        def remove() -> None:
            self._listeners.remove(listener)

        return remove

    async def _async_interval_refresh(self, _now: datetime) -> None:
        await self.async_refresh()

    async def _async_calendar_changed(self, _event: Any) -> None:
        await self.async_refresh()

    # -- reading the calendars -------------------------------------------------

    async def _async_read_visits(self) -> list[Visit]:
        component = self.hass.data.get(DATA_COMPONENT)
        if component is None:
            return []
        now = dt_util.utcnow()
        visits: list[Visit] = []
        for calendar in self._calendars:
            entity = component.get_entity(calendar)
            if entity is None:
                _LOGGER.debug("Calendar %s is not available", calendar)
                continue
            try:
                events = await entity.async_get_events(
                    self.hass, now - timedelta(days=1), now + self._lookahead
                )
            except HomeAssistantError as err:
                _LOGGER.warning("Could not read calendar %s: %s", calendar, err)
                continue
            for event in events:
                start = _as_utc(event.start)
                end = _as_utc(event.end)
                if end <= now or not event.summary:
                    continue
                visits.append(
                    Visit(
                        calendar=calendar,
                        series_key=_series_key(calendar, event),
                        summary=event.summary.strip(),
                        description=event.description or "",
                        start=start,
                        end=end,
                        recurring=bool(event.rrule or event.recurrence_id),
                        uid=event.uid,
                        rrule=event.rrule,
                    )
                )
        return sorted(visits, key=lambda v: v.start)

    async def async_refresh(self) -> None:
        """Read the calendars, start parking for visits under way, plan the next."""
        if not self._calendars:
            return
        visits = await self._async_read_visits()
        now = dt_util.utcnow()

        next_visits: dict[str, Visit] = {}
        for visit in visits:
            if visit.start > now and visit.series_key not in next_visits:
                next_visits[visit.series_key] = visit
        self.next_visits = next_visits
        self._ongoing = [v for v in visits if v.start <= now < v.end]
        self._prune(now)

        for listener in list(self._listeners):
            listener()

        for visit in self._ongoing:
            if visit.key not in self._handled:
                await self._async_run(visit)
        self._plan_timer()

    def _prune(self, now: datetime) -> None:
        """Forget skips of visits that are over and visits handled long ago."""
        changed = False
        for series_key, start in list(self._skipped.items()):
            parsed = dt_util.parse_datetime(start)
            if parsed is None or parsed < now - HANDLED_RETENTION:
                del self._skipped[series_key]
                changed = True
        for key, end in list(self._handled.items()):
            parsed = dt_util.parse_datetime(end)
            if parsed is None or parsed < now - HANDLED_RETENTION:
                del self._handled[key]
                changed = True
        if changed:
            self._save()

    def _plan_timer(self) -> None:
        if self._timer:
            self._timer()
            self._timer = None
        starts = [v.start for v in self.next_visits.values()]
        if starts:
            self._timer = async_track_point_in_utc_time(
                self.hass, self._async_timer_fired, min(starts)
            )

    async def _async_timer_fired(self, _now: datetime) -> None:
        self._timer = None
        await self.async_refresh()

    # -- running a visit -------------------------------------------------------

    async def _async_run(self, visit: Visit) -> None:
        self._handled[visit.key] = visit.end.isoformat()
        self._save()
        if self._skipped.get(visit.series_key) == visit.start.isoformat():
            _LOGGER.info("Skipping parking for %s at %s", visit.summary, visit.start)
            return

        guest = self.coordinator.find_guest(visit.summary)
        plate = guest.plate if guest else None
        permit_id = guest.permit_id if guest else None
        if plate is None:
            for candidate in plate_candidates(f"{visit.summary} {visit.description}"):
                saved = self.coordinator.find_plate(candidate)
                plate = candidate
                permit_id = saved.permit_id if saved else None
                if saved:
                    break
        if plate is None:
            self._fail(
                visit,
                f'No saved guest is called "{visit.summary}" and the event has no plate',
            )
            return
        try:
            await self.coordinator.async_start(plate, visit.end, permit_id, automatic=True)
        except HomeAssistantError as err:
            # The coordinator already told about the failed start (start_failed).
            self._fail(visit, str(err), plate, start_failed=True)
            return
        if self.coordinator.running_session(plate, permit_id) is None:
            self._fail(visit, "The portal does not show the session", plate)

    def _fail(
        self,
        visit: Visit,
        reason: str,
        plate: str | None = None,
        *,
        start_failed: bool = False,
    ) -> None:
        """Tell about a visit that could not start. start_failed: the start itself
        failed, which the start_failed event and its notification already tell."""
        if not start_failed:
            _LOGGER.error("Parking for %s failed: %s", visit.summary, reason)
        self.hass.bus.async_fire(
            EVENT_SCHEDULE_FAILED,
            {
                **(self.coordinator.guest_ids(plate, None) if plate else {}),
                "config_entry_id": self.coordinator.config_entry.entry_id,
                "calendar": visit.calendar,
                "name": visit.summary,
                "license_plate": plate,
                "start": visit.start.isoformat(),
                "end": visit.end.isoformat(),
                "reason": reason,
                "start_failed": start_failed,
            },
        )
        if start_failed:
            return
        local_end = dt_util.as_local(visit.end).strftime("%H:%M")
        persistent_notification.async_create(
            self.hass,
            f"Parking for **{visit.summary}** (until {local_end}) could not be "
            f"started: {reason}. Start it in the ParkStart app.",
            title="ParkStart: parking not started",
            notification_id=f"{DOMAIN}_{visit.key}",
        )

    # -- skipping the next visit -----------------------------------------------

    def is_next_enabled(self, series_key: str) -> bool:
        visit = self.next_visits.get(series_key)
        if visit is None:
            return False
        return self._skipped.get(series_key) != visit.start.isoformat()

    def set_next_enabled(self, series_key: str, enabled: bool) -> None:
        visit = self.next_visits.get(series_key)
        if visit is None:
            raise HomeAssistantError("This schedule has no upcoming visit")
        if enabled:
            self._skipped.pop(series_key, None)
        else:
            self._skipped[series_key] = visit.start.isoformat()
        self._save()
        for listener in list(self._listeners):
            listener()

    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {"skipped": self._skipped, "handled": self._handled}, 1
        )
