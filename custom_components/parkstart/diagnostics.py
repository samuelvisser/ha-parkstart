"""Diagnostics for ParkStart, with personal data redacted."""

from __future__ import annotations

import re
from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from .coordinator import ParkStartConfigEntry

TO_REDACT = {CONF_EMAIL, CONF_PASSWORD, "plate", "label", "raw", "email"}

# Fields of the portal's own data that can hold personal details.
_PERSONAL_KEY = re.compile(
    r"lp|plate|kenteken|name|naam|descr|comment|email|mail|address|adres|street|"
    r"phone|tel|iban|user|customer|klant|initial|city|zip|postal|house",
    re.IGNORECASE,
)


def _portal_fields(value: Any) -> Any:
    """The portal's raw data with every possibly personal field blanked, so the
    field names and kinds can be seen in bug reports."""
    if isinstance(value, dict):
        return {
            key: REDACTED if _PERSONAL_KEY.search(str(key)) else _portal_fields(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_portal_fields(item) for item in value]
    return value


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ParkStartConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    data = coordinator.data
    schedule = coordinator.schedule
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
        "permits": async_redact_data([asdict(p) for p in data.permits.values()], {"raw"}),
        "plates": async_redact_data([asdict(p) for p in data.all_plates()], TO_REDACT),
        "sessions": async_redact_data([asdict(s) for s in data.sessions], TO_REDACT),
        "portal_permits": [_portal_fields(p.raw) for p in data.permits.values()],
        "portal_sessions": [_portal_fields(s.raw) for s in data.sessions],
        "schedules": len(schedule.next_visits) if schedule else 0,
    }
