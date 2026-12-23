"""Describe ParkStart events for the logbook, so each guest's device shows its sessions."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.logbook import (
    LOGBOOK_ENTRY_ENTITY_ID,
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
)
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    EVENT_LIMIT_REACHED,
    EVENT_SCHEDULE_FAILED,
    EVENT_SESSION_ENDED,
    EVENT_SESSION_STARTED,
    EVENT_START_FAILED,
    KIND_AUTOMATIC,
)


def _time(value: object) -> str | None:
    """A timestamp from event data as a local time, with the date when it isn't today."""
    if not isinstance(value, str) or (moment := dt_util.parse_datetime(value)) is None:
        return None
    local = dt_util.as_local(moment)
    if local.date() == dt_util.now().date():
        return local.strftime("%H:%M")
    return local.strftime("%d %b %H:%M")


def _started(data: dict[str, Any]) -> str:
    message = "started parking"
    if end := _time(data.get("end")):
        message += f" until {end}"
    if data.get("started_by") == KIND_AUTOMATIC:
        message += " (automatic)"
    return message


def _ended(data: dict[str, Any]) -> str:
    message = "stopped parking"
    if isinstance(cost := data.get("cost"), int | float):
        message += f", cost {cost:.2f}"
    return message


def _limit_reached(data: dict[str, Any]) -> str:
    hours = data.get("limit_hours")
    if isinstance(hours, int | float):
        return f"parking stopped at its {hours:g} hour limit"
    return "parking stopped at its time limit"


def _schedule_failed(data: dict[str, Any]) -> str:
    return f"scheduled parking could not start: {data.get('reason', 'unknown reason')}"


def _start_failed(data: dict[str, Any]) -> str:
    message = "parking could not start"
    if data.get("started_by") == KIND_AUTOMATIC:
        message += " (automatic)"
    return f"{message}: {data.get('reason', 'unknown reason')}"


# Each event type with how its message reads. A new event only needs an entry here.
MESSAGES: dict[str, Callable[[dict[str, Any]], str]] = {
    EVENT_SESSION_STARTED: _started,
    EVENT_SESSION_ENDED: _ended,
    EVENT_LIMIT_REACHED: _limit_reached,
    EVENT_SCHEDULE_FAILED: _schedule_failed,
    EVENT_START_FAILED: _start_failed,
}


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[[str, str, Callable[[Event], dict[str, str]]], None],
) -> None:
    """Describe the integration's events. An event with the guest's device_id shows up
    in that device's activity, and with its entity_id in the switch's history."""
    for event_type, message in MESSAGES.items():

        @callback
        def describe(
            event: Event, message: Callable[[dict[str, Any]], str] = message
        ) -> dict[str, str]:
            data = event.data
            entry = {
                LOGBOOK_ENTRY_NAME: str(
                    data.get("name") or data.get("license_plate") or "ParkStart"
                ),
                LOGBOOK_ENTRY_MESSAGE: message(data),
            }
            if entity_id := data.get("entity_id"):
                entry[LOGBOOK_ENTRY_ENTITY_ID] = entity_id
            return entry

        async_describe_event(DOMAIN, event_type, describe)
