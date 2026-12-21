"""Critical alerts when a time limit stopped parking.

The alert goes to every notify service picked in the options, as a critical
notification (it breaks through Do Not Disturb in the Home Assistant app). It
repeats until someone taps its "Got it" action on any phone; then it is
cleared on all of them. Active alerts survive a restart.
"""

from __future__ import annotations

import contextlib
import logging
from datetime import timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ALERT_REPEAT_MINUTES,
    CONF_NOTIFY_SERVICES,
    DEFAULT_ALERT_REPEAT_MINUTES,
    DOMAIN,
    EVENT_LIMIT_REACHED,
)
from .coordinator import ParkStartConfigEntry

_LOGGER = logging.getLogger(__name__)

ACTION_PREFIX = "PARKSTART_ACK_"
EVENT_NOTIFICATION_ACTION = "mobile_app_notification_action"

TEXT = {
    "en": {
        "title": "Parking stopped",
        "message": (
            "Parking for {name} ({plate}) was stopped after {hours:g} hours, the limit for "
            "{kind} parking. Start it again if the car is still there."
        ),
        "manual": "manual",
        "automatic": "automatic",
        "ack": "Got it",
    },
    "nl": {
        "title": "Parkeren gestopt",
        "message": (
            "Parkeren voor {name} ({plate}) is gestopt na {hours:g} uur, de limiet voor "
            "{kind} parkeren. Start het opnieuw als de auto er nog staat."
        ),
        "manual": "handmatig",
        "automatic": "automatisch",
        "ack": "Begrepen",
    },
}


def _send_tasks(hass: HomeAssistant, services: list[str], payload: dict[str, Any]) -> list[Any]:
    calls = []
    for service in services:
        domain, _, name = service.partition(".")
        if not name:
            domain, name = "notify", domain
        calls.append(hass.services.async_call(domain, name, payload, blocking=False))
    return calls


class AlertManager:
    """Repeats limit alerts until they are acknowledged."""

    def __init__(self, hass: HomeAssistant, entry: ParkStartConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._services: list[str] = list(entry.options.get(CONF_NOTIFY_SERVICES, []))
        self._repeat = timedelta(
            minutes=entry.options.get(CONF_ALERT_REPEAT_MINUTES, DEFAULT_ALERT_REPEAT_MINUTES)
        )
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.alerts")
        # Alert id -> the event data it is about.
        self.active: dict[str, dict[str, Any]] = {}
        self._unsubs: list[CALLBACK_TYPE] = []
        self._repeat_unsub: CALLBACK_TYPE | None = None

    async def async_setup(self) -> None:
        self.active = (await self._store.async_load() or {}).get("active", {})
        self._unsubs.append(self.hass.bus.async_listen(EVENT_LIMIT_REACHED, self._async_limit))
        self._unsubs.append(
            self.hass.bus.async_listen(EVENT_NOTIFICATION_ACTION, self._async_action)
        )
        self._plan_repeat()

    @callback
    def async_unload(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._repeat_unsub:
            self._repeat_unsub()
            self._repeat_unsub = None

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"active": self.active}, 1)

    def _plan_repeat(self) -> None:
        if self.active and self._repeat_unsub is None:
            self._repeat_unsub = async_track_time_interval(
                self.hass, self._async_repeat, self._repeat
            )
        elif not self.active and self._repeat_unsub is not None:
            self._repeat_unsub()
            self._repeat_unsub = None

    async def _async_limit(self, event: Event[dict[str, Any]]) -> None:
        data = event.data
        if data.get("config_entry_id") != self.entry.entry_id:
            return
        alert_id = f"{data.get('session_id')}_{int(dt_util.utcnow().timestamp())}"
        self.active[alert_id] = dict(data)
        self._save()
        self._plan_repeat()
        await self._async_send(alert_id)

    async def _async_repeat(self, _now: Any) -> None:
        for alert_id in list(self.active):
            await self._async_send(alert_id)

    async def _async_send(self, alert_id: str) -> None:
        data = self.active.get(alert_id)
        if data is None or not self._services:
            if data is not None:
                _LOGGER.warning("Parking was stopped by its limit, but no phone is set to notify")
            return
        text = TEXT.get(self.hass.config.language.split("-")[0], TEXT["en"])
        message = text["message"].format(
            name=data.get("name") or data.get("license_plate") or "?",
            plate=data.get("license_plate") or "",
            hours=round(float(data.get("limit_hours") or 0), 1),
            kind=text.get(data.get("kind", "manual"), data.get("kind", "")),
        )
        payload = {
            "title": text["title"],
            "message": message,
            "data": {
                "tag": f"parkstart_{alert_id}",
                "group": "parkstart",
                # iOS: critical, breaks through Do Not Disturb.
                "push": {
                    "interruption-level": "critical",
                    "sound": {"name": "default", "critical": 1, "volume": 1.0},
                },
                # Android: high priority on the alarm stream.
                "ttl": 0,
                "priority": "high",
                "channel": "alarm_stream",
                "actions": [{"action": f"{ACTION_PREFIX}{alert_id}", "title": text["ack"]}],
            },
        }
        for call in _send_tasks(self.hass, self._services, payload):
            try:
                await call
            except HomeAssistantError as err:
                _LOGGER.warning("Could not send the parking alert: %s", err)

    async def _async_action(self, event: Event[dict[str, Any]]) -> None:
        action = str(event.data.get("action", ""))
        if not action.startswith(ACTION_PREFIX):
            return
        alert_id = action.removeprefix(ACTION_PREFIX)
        if self.active.pop(alert_id, None) is None:
            return
        self._save()
        self._plan_repeat()
        # Clear it on the other phones too.
        for call in _send_tasks(
            self.hass,
            self._services,
            {"message": "clear_notification", "data": {"tag": f"parkstart_{alert_id}"}},
        ):
            with contextlib.suppress(HomeAssistantError):
                await call
