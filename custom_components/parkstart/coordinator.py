"""Data coordinator for a ParkStart account."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later, async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .alerts import LimitAlerts
from .api import (
    Balance,
    ParkingSession,
    ParkStartAuthError,
    ParkStartBlockedError,
    ParkStartClient,
    ParkStartConnectionError,
    ParkStartError,
    Permit,
    Plate,
    normalize_plate,
)
from .const import (
    CONF_DEFAULT_DURATION,
    CONF_DEFAULT_END,
    CONF_MAX_AUTOMATIC_HOURS,
    CONF_MAX_MANUAL_HOURS,
    CONF_PERMIT_TYPES,
    CONF_SCAN_INTERVAL,
    CONF_START_DELAY,
    DEFAULT_DURATION_HOURS,
    DEFAULT_END_DURATION,
    DEFAULT_END_END_OF_DAY,
    DEFAULT_MAX_AUTOMATIC_HOURS,
    DEFAULT_MAX_MANUAL_HOURS,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DEFAULT_START_DELAY_SECONDS,
    DOMAIN,
    EVENT_LIMIT_REACHED,
    EVENT_SESSION_ENDED,
    EVENT_SESSION_STARTED,
    EVENT_START_FAILED,
    KIND_AUTOMATIC,
    KIND_MANUAL,
    PERMIT_TYPE_GUEST,
    PERMIT_TYPE_RESIDENT,
)
from .history import KEEP_FOR, ParkingHistory, PastSession

if TYPE_CHECKING:
    from .arrival import GuestManager
    from .schedule import ScheduleManager

_LOGGER = logging.getLogger(__name__)

# A session planned for longer than this is a subscription, not a guest.
SUBSCRIPTION_SPAN = timedelta(days=31)

# Common product names. Visitor names win: "Bezoeker bewoner" is a guest permit.
_GUEST_PRODUCT = re.compile(r"bezoek|visit|gast|guest|dagkaart|day ?pass", re.IGNORECASE)
_RESIDENT_PRODUCT = re.compile(
    r"bewoner|resident|abonnement|subscription|bedrijf|business|werknemer|employee",
    re.IGNORECASE,
)


def guess_permit_type(permit: Permit, long_running: bool = False) -> str | None:
    """Guess a parking product's type from common product names; without a
    known name, a session planned for months means a resident permit."""
    if _GUEST_PRODUCT.search(permit.product):
        return PERMIT_TYPE_GUEST
    if _RESIDENT_PRODUCT.search(permit.product):
        return PERMIT_TYPE_RESIDENT
    return PERMIT_TYPE_RESIDENT if long_running else None


type ParkStartConfigEntry = ConfigEntry[ParkStartCoordinator]

# Reading the portal's history: first a while after setup, again after a session
# ended (for its final cost) and every few hours; overlapping the last read.
HISTORY_FIRST_READ = timedelta(minutes=1)
# How often to try while the portal's firewall blocks every request.
BLOCKED_INTERVAL = timedelta(minutes=30)
HISTORY_AFTER_END = timedelta(minutes=2)
HISTORY_READ_EVERY = timedelta(hours=6)
HISTORY_RETRY = timedelta(minutes=30)
HISTORY_OVERLAP = timedelta(days=2)

SOURCE_HOME_ASSISTANT = "home_assistant"
SOURCE_EXTERNAL = "external"


@dataclass(slots=True)
class ParkStartData:
    """Everything read from the portal in one update."""

    permits: dict[int, Permit] = field(default_factory=dict)
    plates: dict[int, list[Plate]] = field(default_factory=dict)
    sessions: list[ParkingSession] = field(default_factory=list)
    balances: dict[int, Balance] = field(default_factory=dict)

    def all_plates(self) -> list[Plate]:
        return [plate for plates in self.plates.values() for plate in plates]


@dataclass(slots=True)
class PendingStart:
    """A start from a switch that waits out the start delay."""

    due: datetime
    cancel: CALLBACK_TYPE


class ParkStartCoordinator(DataUpdateCoordinator[ParkStartData]):
    """Polls one ParkStart account and carries out its actions."""

    config_entry: ParkStartConfigEntry
    schedule: ScheduleManager | None = None
    guests: GuestManager | None = None

    def __init__(
        self, hass: HomeAssistant, entry: ParkStartConfigEntry, client: ParkStartClient
    ) -> None:
        minutes = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=minutes),
        )
        self.client = client
        self._normal_interval = timedelta(minutes=minutes)
        self.blocked = False
        self._end_timer: CALLBACK_TYPE | None = None
        self._pending_source: dict[str, str] = {}
        self._cost_store: Store[dict[str, float | str]] = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.costs"
        )
        self._kind_store: Store[dict[str, str]] = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.session_kinds"
        )
        self.history = ParkingHistory(hass, entry.entry_id)
        self.limit_alerts = LimitAlerts(hass, entry.entry_id)
        self._history_timer: CALLBACK_TYPE | None = None
        # Session id -> how it was started (manual or automatic), for its limit.
        self.session_kinds: dict[int, str] = {}
        self._pending_kind: dict[str, str] = {}
        self._limit_timer: CALLBACK_TYPE | None = None
        # Plate -> a start that waits out the start delay, so it can still be undone.
        self.pending_starts: dict[str, PendingStart] = {}
        self.cost_month: str = dt_util.now().strftime("%Y-%m")
        self.cost_total: float = 0.0

    async def async_load_costs(self) -> None:
        """Load the running total of this month's parking costs, and session kinds."""
        stored = await self._cost_store.async_load() or {}
        if stored.get("month") == self.cost_month:
            self.cost_total = float(stored.get("total", 0.0))
        kinds = await self._kind_store.async_load() or {}
        self.session_kinds = {int(k): v for k, v in kinds.items()}
        await self.history.async_load()
        await self.limit_alerts.async_load()

    def _save_kinds(self) -> None:
        self._kind_store.async_delay_save(
            lambda: {str(k): v for k, v in self.session_kinds.items()}, 1
        )

    # -- guest parking ---------------------------------------------------------

    def permit_type(self, permit_id: int) -> str | None:
        """A product's type as set in the options, else guessed from its name."""
        chosen = self.config_entry.options.get(CONF_PERMIT_TYPES) or {}
        if (kind := chosen.get(str(permit_id))) is not None:
            return kind
        permit = self.data.permits.get(permit_id) if self.data else None
        return guess_permit_type(permit) if permit else None

    def guest_plates(self) -> list[Plate]:
        """The plates shown as guests: every saved plate but those on a resident permit
        (a resident's own car), which gets no switch, device or row on the page."""
        if self.data is None:
            return []
        return [
            plate
            for plate in self.data.all_plates()
            if self.permit_type(plate.permit_id) != PERMIT_TYPE_RESIDENT
        ]

    def is_guest_session(self, session: ParkingSession) -> bool:
        """Whether a session is guest parking, not a resident permit's car that
        is parked all the time. Without a known type, a session planned for
        longer than a month counts as a resident's."""
        kind = self.permit_type(session.permit_id)
        if kind is not None:
            return kind == PERMIT_TYPE_GUEST
        return session.end - session.start <= SUBSCRIPTION_SPAN

    def guest_sessions(self, data: ParkStartData | None = None) -> list[ParkingSession]:
        """Running and planned guest sessions, without subscriptions."""
        data = data or self.data
        if data is None:
            return []
        return [s for s in data.sessions if self.is_guest_session(s)]

    # -- time limits -----------------------------------------------------------

    def limit_for(self, kind: str) -> timedelta:
        """How long a session of this kind may last."""
        options = self.config_entry.options
        if kind == KIND_AUTOMATIC:
            hours = options.get(CONF_MAX_AUTOMATIC_HOURS, DEFAULT_MAX_AUTOMATIC_HOURS)
        else:
            hours = options.get(CONF_MAX_MANUAL_HOURS, DEFAULT_MAX_MANUAL_HOURS)
        return timedelta(hours=hours)

    def started_by(self, session: ParkingSession) -> str:
        """How a session was started: manual (by hand: a switch, the panel, an
        action, the ParkStart app or website) or automatic (a schedule or an
        arrival)."""
        return self.session_kinds.get(session.session_id, KIND_MANUAL)

    def deadline(self, session: ParkingSession) -> datetime:
        """When the session must stop at the latest. Sessions started in the app
        or website count as manual."""
        return session.start + self.limit_for(self.started_by(session))

    def _schedule_limit_timer(self, data: ParkStartData) -> None:
        if self._limit_timer:
            self._limit_timer()
            self._limit_timer = None
        due = [self.deadline(s) for s in self.guest_sessions(data) if s.end > self.deadline(s)]
        if due:
            self._limit_timer = async_track_point_in_utc_time(
                self.hass, self._async_enforce_limits, max(min(due), dt_util.utcnow())
            )

    async def _async_enforce_limits(self, _now: datetime | None = None) -> None:
        """Stop every session that has passed its time limit."""
        self._limit_timer = None
        if self.data is None:
            return
        now = dt_util.utcnow()
        stopped = False
        for session in self.guest_sessions():
            deadline = self.deadline(session)
            if session.end <= deadline or now < deadline:
                continue
            kind = self.started_by(session)
            self._pending_source[f"stop:{session.session_id}"] = SOURCE_HOME_ASSISTANT
            try:
                await self.client.async_stop_session(session.session_id)
            except ParkStartError as err:
                _LOGGER.error("Could not stop parking that passed its limit: %s", err)
                continue
            stopped = True
            _LOGGER.warning("Stopped parking for %s: it passed the %s limit", session.plate, kind)
            alert = {
                **self._event_data(session, SOURCE_HOME_ASSISTANT),
                "limit_hours": self.limit_for(kind).total_seconds() / 3600,
            }
            # Kept until acknowledged, so the alert carries on after a restart.
            self.limit_alerts.add(alert)
            self.hass.bus.async_fire(EVENT_LIMIT_REACHED, alert)
        if stopped:
            await self.async_request_refresh()

    def _add_cost(self, session: ParkingSession) -> None:
        """Count an ended session's last known cost towards its month."""
        month = dt_util.as_local(session.end).strftime("%Y-%m")
        current = dt_util.now().strftime("%Y-%m")
        if current != self.cost_month:
            self.cost_month, self.cost_total = current, 0.0
        if month == self.cost_month and session.cost:
            self.cost_total = round(self.cost_total + session.cost, 2)
        self._cost_store.async_delay_save(
            lambda: {"month": self.cost_month, "total": self.cost_total}, 1
        )

    @callback
    def _set_blocked(self, blocked: bool) -> None:
        """While the portal's firewall blocks us, say so in Repairs and ask less
        often: every request is refused anyway, and many may keep the block."""
        issue_id = f"portal_blocked_{self.config_entry.entry_id}"
        if blocked == self.blocked:
            return
        self.blocked = blocked
        if blocked:
            _LOGGER.warning("The ParkStart portal's firewall blocks Home Assistant")
            self.update_interval = BLOCKED_INTERVAL
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="portal_blocked",
                translation_placeholders={"portal": self.client.base_url},
            )
        else:
            _LOGGER.info("The ParkStart portal answers again")
            self.update_interval = self._normal_interval
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    @callback
    def schedule_history_read(self, delay: timedelta = HISTORY_FIRST_READ) -> None:
        """Read the portal's history after a while; an earlier planned read moves."""
        if self._history_timer:
            self._history_timer()

        @callback
        def read(_now: datetime) -> None:
            self._history_timer = None
            # A task of the entry: unloading it cancels a read under way.
            self.config_entry.async_create_background_task(
                self.hass, self._async_read_history(), f"{DOMAIN} history"
            )

        self._history_timer = async_call_later(self.hass, delay, read)

    async def _async_read_history(self) -> None:
        """Take in the portal's history since the last read: final costs, and
        sessions that started and ended between two updates. A read like any
        other, so it never logs in during the sign-in pause."""
        since = self.history.newest_confirmed_end()
        since = since - HISTORY_OVERLAP if since else dt_util.utcnow() - KEEP_FOR
        try:
            items = await self.client.async_get_history(since)
        except ParkStartAuthError as err:
            # A failed login: never try again on our own (the portal asks for a
            # captcha); the next update reports it.
            _LOGGER.debug("Not reading the parking history: %s", err)
            return
        except ParkStartError as err:
            _LOGGER.debug("Could not read the parking history yet: %s", err)
            self.schedule_history_read(HISTORY_RETRY)
            return
        plates = self.data.all_plates() if self.data else []
        names = {(p.permit_id, p.plate): p.name for p in plates}
        if self.history.merge(
            PastSession.from_history(item, name=names.get((item.permit_id, item.plate), ""))
            for item in items
        ):
            self.async_update_listeners()
        self.schedule_history_read(HISTORY_READ_EVERY)

    def _record_past(self, session: ParkingSession) -> None:
        """Keep an ended session in the history; a session stopped early ended now."""
        plate = self.find_plate(session.plate, session.permit_id)
        self.history.record(
            PastSession.from_session(
                session,
                name=plate.name if plate else "",
                end=min(session.end, dt_util.utcnow()),
                started_by=self.started_by(session),
            )
        )

    # -- polling ---------------------------------------------------------------

    async def _async_update_data(self) -> ParkStartData:
        try:
            permits = await self.client.async_get_permits()
            plates = {p.permit_id: await self.client.async_get_plates(p) for p in permits}
            sessions = await self.client.async_get_sessions({p.customer_id for p in permits})
            balances: dict[int, Balance] = {}
            for permit in permits:
                try:
                    balances[permit.permit_id] = await self.client.async_get_balance(permit)
                except ParkStartConnectionError as err:
                    # Not every portal or permit has a balance; parking works without.
                    _LOGGER.debug("No balance for permit %s: %s", permit.permit_id, err)
        except ParkStartAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except ParkStartBlockedError as err:
            self._set_blocked(True)
            raise UpdateFailed(str(err)) from err
        except ParkStartError as err:
            raise UpdateFailed(str(err)) from err
        self._set_blocked(False)

        now = dt_util.utcnow()
        sessions = [s for s in sessions if s.end > now]
        data = ParkStartData(
            permits={p.permit_id: p for p in permits},
            plates=plates,
            sessions=sessions,
            balances=balances,
        )
        self._fire_session_events(self.data, data)
        self._schedule_end_timer(data)
        self._schedule_limit_timer(data)
        return data

    def _fire_session_events(self, old: ParkStartData | None, new: ParkStartData) -> None:
        if old is None:
            return
        old_ids = {s.session_id: s for s in old.sessions}
        new_ids = {s.session_id: s for s in new.sessions}
        for session_id, session in new_ids.items():
            if session_id not in old_ids:
                source = self._pending_source.pop(session.plate, SOURCE_EXTERNAL)
                kind = self._pending_kind.pop(session.plate, KIND_MANUAL)
                self.session_kinds.setdefault(session_id, kind)
                self._save_kinds()
                self.hass.bus.async_fire(EVENT_SESSION_STARTED, self._event_data(session, source))
        for session_id, session in old_ids.items():
            if session_id not in new_ids:
                source = self._pending_source.pop(f"stop:{session_id}", SOURCE_EXTERNAL)
                self._add_cost(session)
                self._record_past(session)
                # The portal's history soon has its final cost.
                self.schedule_history_read(HISTORY_AFTER_END)
                if self.session_kinds.pop(session_id, None) is not None:
                    self._save_kinds()
                self.hass.bus.async_fire(EVENT_SESSION_ENDED, self._event_data(session, source))

    def guest_ids(self, plate: str, permit_id: int | None) -> dict[str, str]:
        """The guest's device id and switch entity id, for events: Home Assistant shows
        an event with a device_id in that device's activity log."""
        found = self.find_plate(plate, permit_id)
        if found is None:
            return {}
        key = f"{self.config_entry.entry_id}_guest_{found.permit_id}_{found.plate}"
        ids: dict[str, str] = {}
        if device := dr.async_get(self.hass).async_get_device(identifiers={(DOMAIN, key)}):
            ids["device_id"] = device.id
        if entity_id := er.async_get(self.hass).async_get_entity_id("switch", DOMAIN, key):
            ids["entity_id"] = entity_id
        return ids

    def _event_data(self, session: ParkingSession, source: str) -> dict[str, object]:
        plate = self.find_plate(session.plate, session.permit_id)
        return {
            **self.guest_ids(session.plate, session.permit_id),
            "config_entry_id": self.config_entry.entry_id,
            "session_id": session.session_id,
            "license_plate": session.plate,
            "name": plate.name if plate else session.label or session.plate,
            "permit_id": session.permit_id,
            "start": session.start.isoformat(),
            "end": session.end.isoformat(),
            "cost": session.cost,
            "source": source,
            "started_by": self.started_by(session),
            "guest": self.is_guest_session(session),
            "limit_end": self.deadline(session).isoformat()
            if self.is_guest_session(session)
            else None,
        }

    def _schedule_end_timer(self, data: ParkStartData) -> None:
        """Refresh right after the next session ends, so its switch turns off on time."""
        if self._end_timer:
            self._end_timer()
            self._end_timer = None
        ends = [s.end for s in data.sessions]
        if not ends:
            return
        self._end_timer = async_track_point_in_utc_time(
            self.hass, self._on_session_end, min(ends) + timedelta(seconds=30)
        )

    async def _on_session_end(self, _now: datetime) -> None:
        self._end_timer = None
        await self.async_request_refresh()

    @callback
    def async_shutdown_timers(self) -> None:
        for timer in (self._end_timer, self._limit_timer, self._history_timer):
            if timer:
                timer()
        self._end_timer = self._limit_timer = self._history_timer = None
        for pending in self.pending_starts.values():
            pending.cancel()
        self.pending_starts.clear()

    @property
    def start_delay(self) -> timedelta:
        """How long a start from a switch waits before it really starts parking."""
        seconds = self.config_entry.options.get(CONF_START_DELAY, DEFAULT_START_DELAY_SECONDS)
        return timedelta(seconds=seconds)

    def pending_start(self, plate: str) -> PendingStart | None:
        """The start that is waiting for the plate, if any."""
        return self.pending_starts.get(normalize_plate(plate))

    def default_end(self, now: datetime | None = None) -> datetime:
        """When parking ends if nobody says: end of the day, or after a fixed duration."""
        now = now or dt_util.now()
        options = self.config_entry.options
        if options.get(CONF_DEFAULT_END, DEFAULT_END_END_OF_DAY) == DEFAULT_END_DURATION:
            hours = options.get(CONF_DEFAULT_DURATION, DEFAULT_DURATION_HOURS)
            return now + timedelta(hours=hours)
        return dt_util.start_of_local_day(now) + timedelta(days=1)

    # -- lookups -------------------------------------------------------------

    def find_plate(self, plate: str, permit_id: int | None = None) -> Plate | None:
        """Find a saved plate by its licence plate."""
        if self.data is None:
            return None
        wanted = normalize_plate(plate)
        for saved in self.data.all_plates():
            if saved.plate == wanted and permit_id in (None, saved.permit_id):
                return saved
        return None

    def find_guest(self, name: str) -> Plate | None:
        """Find a saved plate by its label (case-insensitive) or by the plate itself."""
        if self.data is None:
            return None
        wanted = name.strip().casefold()
        for saved in self.data.all_plates():
            if saved.label and saved.label.casefold() == wanted:
                return saved
        return self.find_plate(name) if normalize_plate(name) else None

    def sessions_for(
        self,
        plate: str,
        permit_id: int | None = None,
        sessions: list[ParkingSession] | None = None,
    ) -> list[ParkingSession]:
        """Sessions of a plate, soonest first: from the given sessions, else the
        last poll's."""
        if sessions is None:
            sessions = self.data.sessions if self.data else []
        wanted = normalize_plate(plate)
        return sorted(
            (s for s in sessions if s.plate == wanted and permit_id in (None, s.permit_id)),
            key=lambda s: s.start,
        )

    def running_session(
        self,
        plate: str,
        permit_id: int | None = None,
        sessions: list[ParkingSession] | None = None,
    ) -> ParkingSession | None:
        """The session the plate parks under right now, if any."""
        now = dt_util.utcnow()
        return next(
            (s for s in self.sessions_for(plate, permit_id, sessions) if s.is_running(now)),
            None,
        )

    def permit_for(self, permit_id: int | None) -> Permit:
        """The given permit, or the only one when none is given."""
        if self.data is None or not self.data.permits:
            raise HomeAssistantError("ParkStart has not loaded the permits yet")
        if permit_id is not None:
            if permit_id not in self.data.permits:
                raise HomeAssistantError(f"Unknown permit {permit_id}")
            return self.data.permits[permit_id]
        if len(self.data.permits) > 1:
            raise HomeAssistantError(
                "This account has more than one permit; say which permit to use"
            )
        return next(iter(self.data.permits.values()))

    # -- actions ---------------------------------------------------------------

    async def async_start(
        self,
        plate: str,
        end: datetime,
        permit_id: int | None = None,
        *,
        automatic: bool = False,
    ) -> None:
        """Start parking for a plate now, until the given end time.

        Automatic starts (schedules, arrivals) get the automatic time limit,
        everything else the manual one. A session that passes its limit is
        stopped, and the limit_reached event fires. A start that fails fires the
        start_failed event and leaves a notification, whatever started it.
        """
        try:
            await self._async_start(plate, end, permit_id, automatic=automatic)
        except HomeAssistantError as err:
            self._start_failed(plate, end, permit_id, automatic=automatic, reason=str(err))
            raise
        persistent_notification.async_dismiss(self.hass, self._failure_id(plate))

    def _failure_id(self, plate: str) -> str:
        return f"{DOMAIN}_{self.config_entry.entry_id}_start_failed_{normalize_plate(plate)}"

    def _start_failed(
        self,
        plate: str,
        end: datetime,
        permit_id: int | None,
        *,
        automatic: bool,
        reason: str,
    ) -> None:
        """Tell about a start that failed: an event (for notifications and the
        guest's activity) and a notification in Home Assistant."""
        saved = self.find_plate(plate, permit_id)
        name = saved.name if saved else normalize_plate(plate)
        permit = saved.permit_id if saved else permit_id
        _LOGGER.error("Could not start parking for %s: %s", name, reason)
        self.hass.bus.async_fire(
            EVENT_START_FAILED,
            {
                **self.guest_ids(plate, permit),
                "config_entry_id": self.config_entry.entry_id,
                "license_plate": normalize_plate(plate),
                "name": name,
                "permit_id": permit,
                "end": end.isoformat(),
                "started_by": KIND_AUTOMATIC if automatic else KIND_MANUAL,
                "guest": permit is None or self.permit_type(permit) != PERMIT_TYPE_RESIDENT,
                "reason": reason,
            },
        )
        persistent_notification.async_create(
            self.hass,
            f"Parking for **{name}** could not be started: {reason}. "
            "Check the ParkStart app and start it there if it isn't running.",
            title="ParkStart: parking not started",
            notification_id=self._failure_id(plate),
        )

    async def _async_read_sessions(self) -> list[ParkingSession]:
        """Read the sessions afresh before paying for one, so a session started
        elsewhere (the app, the website) is never started twice. The next poll
        still reports it as new, with its started event."""
        if self.data is None:
            return []
        customer_ids = {p.customer_id for p in self.data.permits.values()}
        try:
            sessions = await self.client.async_get_sessions(customer_ids, urgent=True)
        except ParkStartAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(f"ParkStart login failed: {err}") from err
        except ParkStartError as err:
            raise HomeAssistantError(f"Could not check the running sessions: {err}") from err
        return sessions

    async def _async_start(
        self,
        plate: str,
        end: datetime,
        permit_id: int | None,
        *,
        automatic: bool,
    ) -> None:
        saved = self.find_plate(plate, permit_id)
        permit = self.permit_for(saved.permit_id if saved else permit_id)
        start = dt_util.utcnow()
        if end <= start + timedelta(minutes=1):
            raise HomeAssistantError("The end time must be in the future")
        fresh = await self._async_read_sessions()
        running = self.running_session(plate, permit.permit_id, fresh)
        if running and running.end >= end:
            if self.running_session(plate, permit.permit_id) is None:
                # Started elsewhere since the last update: show it now.
                await self.async_refresh()
            return
        if running:
            # Never stop a running session to extend it: if the new start failed,
            # the car would be left without parking. Plan the extra time after it.
            start = running.end
        self._pending_source[normalize_plate(plate)] = SOURCE_HOME_ASSISTANT
        self._pending_kind[normalize_plate(plate)] = KIND_AUTOMATIC if automatic else KIND_MANUAL
        try:
            await self.client.async_start_session(permit, plate, start, end)
        except ParkStartAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(f"ParkStart login failed: {err}") from err
        except ParkStartError as err:
            raise HomeAssistantError(f"Could not start parking: {err}") from err
        finally:
            await self.async_refresh()

    async def async_start_delayed(
        self, plate: str, end: datetime, permit_id: int | None = None
    ) -> None:
        """Start parking after the start delay, unless it is called off before.

        For switches: one turned on by mistake can be turned off again within
        the delay, and no session (and no cost) is made.
        """
        delay = self.start_delay
        key = normalize_plate(plate)
        if delay <= timedelta(0):
            await self.async_start(plate, end, permit_id)
            return
        if key in self.pending_starts:
            return

        async def start(_now: datetime) -> None:
            if self.pending_starts.get(key) is not pending:
                return
            try:
                await self.async_start(plate, end, permit_id)
            except HomeAssistantError:
                pass  # async_start already told about it
            finally:
                self.pending_starts.pop(key, None)
                self.async_update_listeners()

        pending = PendingStart(
            due=dt_util.utcnow() + delay,
            cancel=async_call_later(self.hass, delay, start),
        )
        self.pending_starts[key] = pending
        self.async_update_listeners()

    def async_cancel_pending_start(self, plate: str) -> bool:
        """Call off a start that is still waiting. True if there was one."""
        pending = self.pending_starts.pop(normalize_plate(plate), None)
        if pending is None:
            return False
        pending.cancel()
        self.async_update_listeners()
        return True

    async def async_stop(self, plate: str, permit_id: int | None = None) -> None:
        """Stop the plate's running session, or call off its start if it still waits."""
        if self.async_cancel_pending_start(plate):
            _LOGGER.debug("Parking for %s called off before it started", plate)
        running = self.running_session(plate, permit_id)
        if running is None:
            return
        self._pending_source[f"stop:{running.session_id}"] = SOURCE_HOME_ASSISTANT
        try:
            await self.client.async_stop_session(running.session_id)
        except ParkStartError as err:
            raise HomeAssistantError(f"Could not stop parking: {err}") from err
        finally:
            await self.async_refresh()

    async def async_add_guest(self, plate: str, name: str, permit_id: int | None = None) -> None:
        """Save a plate with a name on the permit, in the portal itself."""
        permit = self.permit_for(permit_id)
        existing = self.find_plate(plate, permit.permit_id)
        if existing:
            raise HomeAssistantError(f"{existing.plate} is already saved as {existing.name}")
        try:
            await self.client.async_add_plate(permit, plate, name)
        except ParkStartError as err:
            raise HomeAssistantError(f"Could not add the guest: {err}") from err
        finally:
            await self.async_refresh()

    async def async_remove_guest(self, plate: str, permit_id: int | None = None) -> None:
        """Remove a saved plate from the portal."""
        saved = self.find_plate(plate, permit_id)
        if saved is None:
            raise HomeAssistantError(f"{normalize_plate(plate)} is not a saved plate")
        try:
            await self.client.async_remove_plate(saved)
        except ParkStartError as err:
            raise HomeAssistantError(f"Could not remove the guest: {err}") from err
        finally:
            await self.async_refresh()
