"""Push notifications about parking, to the notify services picked in the options."""

from __future__ import annotations

import logging
from functools import partial
from typing import Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .const import (
    CONF_NOTIFY_EVENTS,
    CONF_NOTIFY_SERVICES,
    EVENT_SCHEDULE_FAILED,
    EVENT_SESSION_ENDED,
    EVENT_SESSION_STARTED,
    NOTIFY_EVENT_TYPES,
)
from .coordinator import ParkStartConfigEntry

_LOGGER = logging.getLogger(__name__)

EVENT_TYPES = {
    "started": EVENT_SESSION_STARTED,
    "ended": EVENT_SESSION_ENDED,
    "failed": EVENT_SCHEDULE_FAILED,
}

MESSAGES = {
    "en": {
        "started": "Parking started for {name} ({plate}) until {end}.",
        "ended": "Parking for {name} ({plate}) has ended.",
        "failed": "Parking for {name} could not start: {reason}. Start it in the ParkStart app.",
    },
    "nl": {
        "started": "Parkeren gestart voor {name} ({plate}) tot {end}.",
        "ended": "Parkeren voor {name} ({plate}) is gestopt.",
        "failed": "Parkeren voor {name} kon niet starten: {reason}. Start het in de ParkStart-app.",
    },
}


def _time(value: str | None) -> str:
    parsed = dt_util.parse_datetime(value or "")
    if parsed is None:
        return ""
    local = dt_util.as_local(parsed)
    if local.date() == dt_util.now().date():
        return local.strftime("%H:%M")
    return local.strftime("%d-%m %H:%M")


@callback
def async_setup_notifications(hass: HomeAssistant, entry: ParkStartConfigEntry) -> CALLBACK_TYPE:
    """Listen to the account's parking events and push them to the chosen services."""
    services: list[str] = list(entry.options.get(CONF_NOTIFY_SERVICES, []))
    kinds: list[str] = list(entry.options.get(CONF_NOTIFY_EVENTS, NOTIFY_EVENT_TYPES))
    if not services or not kinds:
        return lambda: None

    async def notify(kind: str, event: Event[dict[str, Any]]) -> None:
        data = event.data
        if data.get("config_entry_id") != entry.entry_id:
            return
        if data.get("guest") is False:
            # A subscription, such as the resident's own car: no news.
            return
        language = hass.config.language.split("-")[0]
        template = MESSAGES.get(language, MESSAGES["en"])[kind]
        message = template.format(
            name=data.get("name") or data.get("license_plate") or "?",
            plate=data.get("license_plate") or "",
            end=_time(data.get("end")),
            reason=data.get("reason") or "",
        )
        for service in services:
            domain, _, name = service.partition(".")
            if not name:
                domain, name = "notify", domain
            try:
                await hass.services.async_call(
                    domain, name, {"title": entry.title, "message": message}, blocking=False
                )
            except HomeAssistantError as err:
                _LOGGER.warning("Could not notify %s: %s", service, err)

    unsubs = [
        hass.bus.async_listen(EVENT_TYPES[kind], partial(notify, kind))
        for kind in kinds
        if kind in EVENT_TYPES
    ]

    @callback
    def unsubscribe() -> None:
        for unsub in unsubs:
            unsub()

    return unsubscribe
