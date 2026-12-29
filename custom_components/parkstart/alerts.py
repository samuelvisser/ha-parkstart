"""Time-limit alerts that wait for someone to acknowledge them.

When a time limit stops parking, the limit_reached event starts the alert
(the time limit alert blueprint repeats it until someone taps "Got it"). An
automation's repeat doesn't survive a restart, so the alert is kept here until
it is acknowledged, and fired again as limit_alert_open once Home Assistant has
started.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, EVENT_LIMIT_ALERT_OPEN

# An alert nobody acknowledged is dropped after this long.
KEEP_FOR = timedelta(hours=24)


class LimitAlerts:
    """An account's unacknowledged time-limit alerts, by session id."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.limit_alerts")
        self._alerts: dict[str, dict[str, Any]] = {}

    async def async_load(self) -> None:
        stored = await self._store.async_load() or {}
        self._alerts = dict(stored.get("alerts", {}))
        self._drop_old()

    @property
    def open(self) -> list[dict[str, Any]]:
        """The event data of every alert waiting to be acknowledged."""
        return list(self._alerts.values())

    @callback
    def add(self, data: dict[str, Any]) -> None:
        """Keep an alert until it is acknowledged."""
        self._alerts[str(data["session_id"])] = {**data, "alerted_at": dt_util.utcnow().isoformat()}
        self._save()

    @callback
    def acknowledge(self, session_id: int | None = None) -> bool:
        """Acknowledge one alert, or all with no session id. Whether any was open."""
        if session_id is None:
            had = bool(self._alerts)
            self._alerts.clear()
        else:
            had = self._alerts.pop(str(session_id), None) is not None
        if had:
            self._save()
        return had

    @callback
    def fire_open(self) -> None:
        """Start again the alerts a restart cut off."""
        self._drop_old()
        for data in self._alerts.values():
            self.hass.bus.async_fire(EVENT_LIMIT_ALERT_OPEN, data)

    def _drop_old(self) -> None:
        oldest = dt_util.utcnow() - KEEP_FOR
        stale = [
            key
            for key, data in self._alerts.items()
            if (at := _parse(data.get("alerted_at"))) is None or at < oldest
        ]
        for key in stale:
            del self._alerts[key]
        if stale:
            self._save()

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"alerts": self._alerts}, 1)


def _parse(value: Any) -> datetime | None:
    return dt_util.parse_datetime(value) if isinstance(value, str) else None
