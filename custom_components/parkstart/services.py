"""Actions of the ParkStart integration."""

from __future__ import annotations

from datetime import datetime, timedelta

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.target import TargetSelection, async_extract_referenced_entity_ids
from homeassistant.util import dt as dt_util

from .api import normalize_plate
from .arrival import ArrivalMode, GuestSettings
from .const import (
    ATTR_ARRIVAL_ENTITIES,
    ATTR_CONFIG_ENTRY_ID,
    ATTR_DURATION,
    ATTR_END_TIME,
    ATTR_LEAVE_DELAY,
    ATTR_LICENSE_PLATE,
    ATTR_NAME,
    ATTR_PERMIT_ID,
    ATTR_STOP_ONLY_ENTITIES,
    DOMAIN,
    SERVICE_ACKNOWLEDGE_LIMIT_ALERT,
    SERVICE_ADD_GUEST,
    SERVICE_GET_HISTORY,
    SERVICE_REMOVE_GUEST,
    SERVICE_SET_GUEST,
    SERVICE_START_PARKING,
    SERVICE_STOP_PARKING,
)
from .coordinator import ParkStartCoordinator

_PLATE_OR_ENTITY = {
    **cv.TARGET_SERVICE_FIELDS,
    vol.Optional(ATTR_LICENSE_PLATE): cv.string,
    vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
    vol.Optional(ATTR_PERMIT_ID): vol.Coerce(int),
}

_TARGET_KEYS = (*cv.TARGET_SERVICE_FIELDS, ATTR_LICENSE_PLATE)
START_SCHEMA = vol.All(
    vol.Schema(
        {
            **_PLATE_OR_ENTITY,
            vol.Exclusive(ATTR_END_TIME, "end"): cv.datetime,
            vol.Exclusive(ATTR_DURATION, "end"): cv.positive_time_period,
        }
    ),
    cv.has_at_least_one_key(*_TARGET_KEYS),
)
STOP_SCHEMA = vol.All(
    vol.Schema(_PLATE_OR_ENTITY),
    cv.has_at_least_one_key(*_TARGET_KEYS),
)
REMOVE_SCHEMA = STOP_SCHEMA
SET_GUEST_SCHEMA = vol.All(
    vol.Schema(
        {
            **_PLATE_OR_ENTITY,
            vol.Optional(ATTR_ARRIVAL_ENTITIES): vol.Any(None, "", cv.entity_ids),
            vol.Optional(ATTR_LEAVE_DELAY): vol.All(vol.Coerce(int), vol.Range(min=0, max=1440)),
            vol.Optional(ATTR_STOP_ONLY_ENTITIES): vol.Any(None, cv.entity_ids),
        }
    ),
    cv.has_at_least_one_key(*_TARGET_KEYS),
)
ADD_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_LICENSE_PLATE): cv.string,
        vol.Required(ATTR_NAME): cv.string,
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(ATTR_PERMIT_ID): vol.Coerce(int),
    }
)


HISTORY_SCHEMA = vol.Schema(
    {
        **_PLATE_OR_ENTITY,
        vol.Optional("since"): cv.datetime,
        vol.Optional("until"): cv.datetime,
        vol.Optional("limit", default=50): vol.All(vol.Coerce(int), vol.Range(min=1, max=1000)),
    }
)


ACKNOWLEDGE_SCHEMA = vol.Schema(
    {
        vol.Optional("session_id"): vol.Coerce(int),
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
    }
)


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return dt_util.as_utc(value if value.tzinfo else dt_util.as_local(value))


def _stop_only(entity_ids: list[str] | None) -> dict[str, ArrivalMode]:
    """The arrival modes for a set_guest call's stop_only_entities."""
    return dict.fromkeys(entity_ids or (), ArrivalMode.STOP_ONLY)


def _coordinator(hass: HomeAssistant, entry_id: str | None) -> ParkStartCoordinator:
    entries = [
        e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED
    ]
    if entry_id is not None:
        entries = [e for e in entries if e.entry_id == entry_id]
        if not entries:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="entry_not_loaded"
            )
    if not entries:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="entry_not_loaded")
    if len(entries) > 1:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="choose_entry")
    return entries[0].runtime_data


def _targets(
    hass: HomeAssistant, call: ServiceCall
) -> list[tuple[ParkStartCoordinator, str, int | None]]:
    """Resolve the call to (account, plate, permit) for each guest it names."""
    targets: list[tuple[ParkStartCoordinator, str, int | None]] = []
    registry = er.async_get(hass)
    selected = async_extract_referenced_entity_ids(hass, TargetSelection(call.data))
    for entity_id in sorted(selected.referenced | selected.indirectly_referenced):
        reg = registry.async_get(entity_id)
        state = hass.states.get(entity_id)
        is_guest = (
            reg is not None
            and reg.platform == DOMAIN
            and state is not None
            and ATTR_LICENSE_PLATE in state.attributes
        )
        if not is_guest:
            if entity_id in selected.referenced:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="not_a_guest",
                    translation_placeholders={"entity_id": entity_id},
                )
            continue
        targets.append(
            (
                _coordinator(hass, reg.config_entry_id),
                state.attributes[ATTR_LICENSE_PLATE],
                state.attributes.get(ATTR_PERMIT_ID),
            )
        )
    if plate := call.data.get(ATTR_LICENSE_PLATE):
        if not normalize_plate(plate):
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="invalid_plate")
        targets.append(
            (
                _coordinator(hass, call.data.get(ATTR_CONFIG_ENTRY_ID)),
                plate,
                call.data.get(ATTR_PERMIT_ID),
            )
        )
    return targets


def _end_time(coordinator: ParkStartCoordinator, call: ServiceCall) -> datetime:
    if (end := call.data.get(ATTR_END_TIME)) is not None:
        return dt_util.as_utc(end if end.tzinfo else dt_util.as_local(end))
    duration: timedelta | None = call.data.get(ATTR_DURATION)
    if duration is not None:
        return dt_util.utcnow() + duration
    return dt_util.as_utc(coordinator.default_end())


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's actions."""

    async def start_parking(call: ServiceCall) -> None:
        for coordinator, plate, permit_id in _targets(hass, call):
            await coordinator.async_start(plate, _end_time(coordinator, call), permit_id)

    async def stop_parking(call: ServiceCall) -> None:
        for coordinator, plate, permit_id in _targets(hass, call):
            await coordinator.async_stop(plate, permit_id)

    async def add_guest(call: ServiceCall) -> None:
        plate = call.data[ATTR_LICENSE_PLATE]
        if not normalize_plate(plate):
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="invalid_plate")
        coordinator = _coordinator(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
        await coordinator.async_add_guest(
            plate, call.data[ATTR_NAME].strip(), call.data.get(ATTR_PERMIT_ID)
        )

    async def remove_guest(call: ServiceCall) -> None:
        for coordinator, plate, permit_id in _targets(hass, call):
            await coordinator.async_remove_guest(plate, permit_id)

    async def set_guest(call: ServiceCall) -> None:
        for coordinator, plate, _permit_id in _targets(hass, call):
            assert coordinator.guests is not None
            current = coordinator.guests.get(plate)
            await coordinator.guests.async_set(
                plate,
                GuestSettings(
                    arrival_entities=tuple(
                        call.data.get(ATTR_ARRIVAL_ENTITIES, current.arrival_entities) or ()
                    ),
                    leave_delay=call.data.get(ATTR_LEAVE_DELAY, current.leave_delay),
                    arrival_modes=_stop_only(call.data[ATTR_STOP_ONLY_ENTITIES])
                    if ATTR_STOP_ONLY_ENTITIES in call.data
                    else current.arrival_modes,
                ),
            )
            coordinator.async_update_listeners()

    async def get_history(call: ServiceCall) -> ServiceResponse:
        """Past sessions, newest first: of the named guests, or of every guest."""
        if any(call.data.get(key) for key in _TARGET_KEYS):
            wanted = [(c, normalize_plate(p)) for c, p, _permit in _targets(hass, call)]
        else:
            entry_id = call.data.get(ATTR_CONFIG_ENTRY_ID)
            coordinators = (
                [_coordinator(hass, entry_id)]
                if entry_id
                else [
                    e.runtime_data
                    for e in hass.config_entries.async_entries(DOMAIN)
                    if e.state is ConfigEntryState.LOADED
                ]
            )
            wanted = [(c, None) for c in coordinators]
        since, until = _utc(call.data.get("since")), _utc(call.data.get("until"))
        found = {
            (c.config_entry.entry_id, s.session_id): (c, s)
            for c, plate in wanted
            for s in c.history.sessions(plate=plate, since=since, until=until)
        }
        sessions = sorted(found.values(), key=lambda pair: pair[1].start, reverse=True)
        sessions = sessions[: call.data["limit"]]
        return {
            "sessions": [
                {
                    **s.to_dict(),
                    "permit_type": c.permit_type(s.permit_id),
                    ATTR_CONFIG_ENTRY_ID: c.config_entry.entry_id,
                }
                for c, s in sessions
            ],
            "count": len(sessions),
            "total_cost": round(sum(s.cost or 0.0 for _c, s in sessions), 2),
        }

    async def acknowledge_limit_alert(call: ServiceCall) -> None:
        """Stop a time-limit alert (all, without a session id) from coming back."""
        entry_id = call.data.get(ATTR_CONFIG_ENTRY_ID)
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.state is ConfigEntryState.LOADED and entry_id in (None, entry.entry_id):
                entry.runtime_data.limit_alerts.acknowledge(call.data.get("session_id"))

    hass.services.async_register(DOMAIN, SERVICE_SET_GUEST, set_guest, SET_GUEST_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_ACKNOWLEDGE_LIMIT_ALERT, acknowledge_limit_alert, ACKNOWLEDGE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_HISTORY,
        get_history,
        HISTORY_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(DOMAIN, SERVICE_START_PARKING, start_parking, START_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_STOP_PARKING, stop_parking, STOP_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_ADD_GUEST, add_guest, ADD_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_REMOVE_GUEST, remove_guest, REMOVE_SCHEMA)
