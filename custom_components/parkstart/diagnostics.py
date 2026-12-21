"""Diagnostics for ParkStart, with personal data redacted."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from .coordinator import ParkStartConfigEntry

TO_REDACT = {CONF_EMAIL, CONF_PASSWORD, "plate", "label", "raw", "email"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ParkStartConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    data = coordinator.data
    schedule = coordinator.schedule
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
        "permits": [asdict(p) for p in data.permits.values()],
        "plates": async_redact_data(
            [asdict(p) for p in data.all_plates()], TO_REDACT
        ),
        "sessions": async_redact_data([asdict(s) for s in data.sessions], TO_REDACT),
        "schedules": len(schedule.next_visits) if schedule else 0,
    }
