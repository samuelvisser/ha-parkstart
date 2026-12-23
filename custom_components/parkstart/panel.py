"""The ParkStart page in the sidebar, and the websocket commands it uses."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from . import homekit
from .api import Plate, normalize_plate
from .arrival import ArrivalMode, GuestSettings, switched_off_devices
from .const import CONF_CALENDARS, CONF_HOMEKIT_BRIDGE, DOMAIN, PERMIT_TYPE_RESIDENT
from .coordinator import ParkStartCoordinator

PANEL_URL_PATH = "parkstart"
PANEL_ELEMENT = "parkstart-panel"
PANEL_DIR = Path(__file__).parent / "panel"
STATIC_URL = "/parkstart_static"
_DATA_PANEL = f"{DOMAIN}_panel"


def _coordinators(hass: HomeAssistant) -> list[ParkStartCoordinator]:
    return [
        entry.runtime_data
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]


def _coordinator(hass: HomeAssistant, entry_id: str) -> ParkStartCoordinator:
    for coordinator in _coordinators(hass):
        if coordinator.config_entry.entry_id == entry_id:
            return coordinator
    raise HomeAssistantError("Unknown ParkStart account")


def _account(hass: HomeAssistant, coordinator: ParkStartCoordinator) -> dict[str, Any]:
    """Everything the page shows about one account."""
    entry = coordinator.config_entry
    data = coordinator.data
    registry = er.async_get(hass)
    now = dt_util.utcnow()
    bridge = homekit.bridge(hass, entry.options.get(CONF_HOMEKIT_BRIDGE))
    guests = []
    for plate in sorted(
        coordinator.guest_plates(), key=lambda p: _guest_order(coordinator, p, now)
    ):
        running = coordinator.running_session(plate.plate, plate.permit_id)
        pending = coordinator.pending_start(plate.plate)
        group, _ = _guest_order(coordinator, plate, now)
        settings = coordinator.guests.get(plate.plate) if coordinator.guests else GuestSettings()
        leave_at = coordinator.guests.leave_stop_at(plate.plate) if coordinator.guests else None
        guests.append(
            {
                "plate": plate.plate,
                "name": plate.name,
                "label": plate.label,
                "permit_id": plate.permit_id,
                # Parked now, or about to be (within the undo time): the page lists
                # these in a section of their own.
                "parked": group == GROUP_PARKED,
                "vehicle": plate.vehicle,
                "color": plate.color,
                "removable": plate.plate_id is not None,
                "entity_id": registry.async_get_entity_id(
                    "switch", DOMAIN, f"{entry.entry_id}_guest_{plate.permit_id}_{plate.plate}"
                ),
                "session": {
                    "start": running.start.isoformat(),
                    "end": running.end.isoformat(),
                    "cost": running.cost,
                }
                if running
                else None,
                # A start that waits out the undo time: the page counts down to it.
                "start_pending_until": pending.due.isoformat() if pending else None,
                # The guest left: when that stops the parking, for a countdown.
                "leave_stop_at": leave_at.isoformat() if leave_at else None,
                "planned": [
                    {"start": s.start.isoformat(), "end": s.end.isoformat()}
                    for s in coordinator.sessions_for(plate.plate, plate.permit_id)
                    if s.start > now
                ],
                "arrival_entities": list(settings.arrival_entities),
                "leave_delay": settings.leave_delay,
                "arrival_modes": {e: str(m) for e, m in settings.arrival_modes.items()},
                "permit_type": coordinator.permit_type(plate.permit_id),
                "in_homekit": homekit.shows_all(bridge, _guest_entities(hass, coordinator, plate))
                if bridge
                else None,
            }
        )
    schedules = []
    if coordinator.schedule:
        for series_key, visit in coordinator.schedule.next_visits.items():
            guest = coordinator.find_guest(visit.summary)
            schedules.append(
                {
                    "series_key": series_key,
                    "calendar": visit.calendar,
                    "uid": visit.uid,
                    "rrule": visit.rrule,
                    "summary": visit.summary,
                    "description": visit.description,
                    "guest_plate": guest.plate if guest else None,
                    "start": visit.start.isoformat(),
                    "end": visit.end.isoformat(),
                    "recurring": visit.recurring,
                    "enabled": coordinator.schedule.is_next_enabled(series_key),
                    "entity_id": registry.async_get_entity_id(
                        "switch", DOMAIN, f"{entry.entry_id}_visit_{series_key}"
                    ),
                }
            )
        schedules.sort(key=lambda s: s["start"])
    return {
        "entry_id": entry.entry_id,
        "title": entry.title,
        "portal_url": entry.data.get("portal_url"),
        "permits": [
            {
                "permit_id": p.permit_id,
                "title": p.title,
                "balance": data.balances[p.permit_id].amount
                if p.permit_id in data.balances
                else None,
            }
            for p in data.permits.values()
        ],
        "cost_this_month": coordinator.cost_total
        + sum(s.cost or 0.0 for s in data.sessions if s.is_running(now)),
        "calendars": list(entry.options.get(CONF_CALENDARS, [])),
        "default_end": coordinator.default_end().isoformat(),
        "guests": guests,
        "schedules": schedules,
        # Past guest sessions, newest first; the page shows them in pages.
        "history": [
            {
                **s.to_dict(),
                "name": (
                    found.name if (found := coordinator.find_plate(s.plate, s.permit_id)) else ""
                )
                or s.name,
            }
            for s in coordinator.history.sessions()
            if coordinator.permit_type(s.permit_id) != PERMIT_TYPE_RESIDENT
        ][:HISTORY_ON_PAGE],
        "homekit_bridge": bridge.title if bridge else None,
        "last_update_success": coordinator.last_update_success,
    }


# The page's guest groups, in the order it lists them.
GROUP_PARKED, GROUP_PLANNED, GROUP_OTHER = range(3)
# How many past sessions the page gets; it shows them a page at a time.
HISTORY_ON_PAGE = 200


def _guest_order(coordinator: ParkStartCoordinator, plate: Plate, now: datetime) -> tuple[int, str]:
    """Parked cars first (or about to be), then cars with parking planned, then the rest;
    by name within each group."""
    if coordinator.running_session(plate.plate, plate.permit_id) or coordinator.pending_start(
        plate.plate
    ):
        group = GROUP_PARKED
    elif any(s.start > now for s in coordinator.sessions_for(plate.plate, plate.permit_id)):
        group = GROUP_PLANNED
    else:
        group = GROUP_OTHER
    return group, plate.name.casefold()


def _guest_entities(
    hass: HomeAssistant, coordinator: ParkStartCoordinator, plate: Plate
) -> list[str]:
    """A guest's switch, and the next-visit switches of the guest's schedules."""
    registry = er.async_get(hass)
    entry_id = coordinator.config_entry.entry_id
    ids = [
        registry.async_get_entity_id(
            "switch", DOMAIN, f"{entry_id}_guest_{plate.permit_id}_{plate.plate}"
        )
    ]
    if coordinator.schedule:
        for series_key, visit in coordinator.schedule.next_visits.items():
            guest = coordinator.find_guest(visit.summary)
            if guest and guest.plate == plate.plate:
                ids.append(
                    registry.async_get_entity_id("switch", DOMAIN, f"{entry_id}_visit_{series_key}")
                )
    return [entity_id for entity_id in ids if entity_id]


def _overview(hass: HomeAssistant) -> dict[str, Any]:
    return {
        "accounts": [_account(hass, c) for c in _coordinators(hass)],
        "switched_off_devices": switched_off_devices(hass),
    }


@websocket_api.websocket_command({vol.Required("type"): "parkstart/subscribe"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send the overview now and after every change."""
    unsubs: list[Any] = []

    @callback
    def send() -> None:
        connection.send_message(websocket_api.event_message(msg["id"], _overview(hass)))

    @callback
    def resubscribe() -> None:
        for unsub in unsubs:
            unsub()
        unsubs.clear()
        for coordinator in _coordinators(hass):
            unsubs.append(coordinator.async_add_listener(send))
            if coordinator.schedule:
                unsubs.append(coordinator.schedule.async_add_listener(send))

    resubscribe()
    unsubs_entries = hass.bus.async_listen(
        "parkstart_accounts_changed", lambda _e: (resubscribe(), send())
    )

    @callback
    def unsubscribe() -> None:
        for unsub in unsubs:
            unsub()
        unsubs_entries()

    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])
    send()


@websocket_api.websocket_command({vol.Required("type"): "parkstart/devices/switched_off"})
@websocket_api.require_admin
@callback
def ws_switched_off_devices(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The devices their integration switched off, for the page's refresh."""
    connection.send_result(msg["id"], switched_off_devices(hass))


def _command(schema: dict[Any, Any]):
    """A websocket command that runs an account action and answers when done."""

    def decorate(handler):
        @websocket_api.websocket_command(schema)
        @websocket_api.require_admin
        @websocket_api.async_response
        async def wrapper(
            hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
        ) -> None:
            try:
                coordinator = _coordinator(hass, msg["entry_id"])
                result = await handler(hass, coordinator, msg)
            except HomeAssistantError as err:
                connection.send_error(msg["id"], "failed", str(err))
                return
            connection.send_result(msg["id"], result)

        return wrapper

    return decorate


@_command(
    {
        vol.Required("type"): "parkstart/guest/add",
        vol.Required("entry_id"): str,
        vol.Required("plate"): str,
        vol.Required("name"): str,
        vol.Optional("permit_id"): int,
    }
)
async def ws_add_guest(
    hass: HomeAssistant, coordinator: ParkStartCoordinator, msg: dict[str, Any]
) -> None:
    if not normalize_plate(msg["plate"]):
        raise HomeAssistantError("This is not a licence plate")
    await coordinator.async_add_guest(msg["plate"], msg["name"].strip(), msg.get("permit_id"))


@_command(
    {
        vol.Required("type"): "parkstart/guest/remove",
        vol.Required("entry_id"): str,
        vol.Required("plate"): str,
        vol.Optional("permit_id"): int,
    }
)
async def ws_remove_guest(
    hass: HomeAssistant, coordinator: ParkStartCoordinator, msg: dict[str, Any]
) -> None:
    await coordinator.async_remove_guest(msg["plate"], msg.get("permit_id"))
    if coordinator.guests:
        await coordinator.guests.async_set(msg["plate"], GuestSettings())


@_command(
    {
        vol.Required("type"): "parkstart/guest/settings",
        vol.Required("entry_id"): str,
        vol.Required("plate"): str,
        # Sent by the page for a car that is parked or planned; arrival
        # settings belong to the plate, whatever permit it parks on.
        vol.Optional("permit_id"): vol.Any(None, int),
        vol.Optional("arrival_entities"): vol.Any(None, cv.entity_ids),
        vol.Optional("leave_delay"): vol.All(vol.Coerce(int), vol.Range(min=0, max=1440)),
        vol.Optional("arrival_modes"): {cv.entity_id: vol.Coerce(ArrivalMode)},
    }
)
async def ws_guest_settings(
    hass: HomeAssistant, coordinator: ParkStartCoordinator, msg: dict[str, Any]
) -> None:
    assert coordinator.guests is not None
    current = coordinator.guests.get(msg["plate"])
    await coordinator.guests.async_set(
        msg["plate"],
        GuestSettings(
            arrival_entities=tuple(msg.get("arrival_entities", current.arrival_entities) or ()),
            leave_delay=msg.get("leave_delay", current.leave_delay),
            arrival_modes=msg.get("arrival_modes", current.arrival_modes),
        ),
    )
    coordinator.async_update_listeners()


@_command(
    {
        vol.Required("type"): "parkstart/parking/start",
        vol.Required("entry_id"): str,
        vol.Required("plate"): str,
        vol.Optional("end"): cv.datetime,
        vol.Optional("permit_id"): int,
    }
)
async def ws_start(
    hass: HomeAssistant, coordinator: ParkStartCoordinator, msg: dict[str, Any]
) -> None:
    end = msg.get("end")
    end = dt_util.as_utc(end if end and end.tzinfo else dt_util.as_local(end)) if end else None
    await coordinator.async_start(
        msg["plate"], end or coordinator.default_end(), msg.get("permit_id")
    )


@_command(
    {
        vol.Required("type"): "parkstart/parking/undo",
        vol.Required("entry_id"): str,
        vol.Required("plate"): str,
    }
)
async def ws_undo(
    hass: HomeAssistant, coordinator: ParkStartCoordinator, msg: dict[str, Any]
) -> None:
    """Call off a start that still waits out the undo time."""
    if not coordinator.async_cancel_pending_start(msg["plate"]):
        raise HomeAssistantError("Parking has already started; stop it instead")


@_command(
    {
        vol.Required("type"): "parkstart/parking/stop",
        vol.Required("entry_id"): str,
        vol.Required("plate"): str,
        vol.Optional("permit_id"): int,
    }
)
async def ws_stop(
    hass: HomeAssistant, coordinator: ParkStartCoordinator, msg: dict[str, Any]
) -> None:
    await coordinator.async_stop(msg["plate"], msg.get("permit_id"))


@_command(
    {
        vol.Required("type"): "parkstart/guest/homekit",
        vol.Required("entry_id"): str,
        vol.Required("plate"): str,
        vol.Optional("permit_id"): int,
        vol.Required("enabled"): bool,
    }
)
async def ws_guest_homekit(
    hass: HomeAssistant, coordinator: ParkStartCoordinator, msg: dict[str, Any]
) -> None:
    bridge = homekit.bridge(hass, coordinator.config_entry.options.get(CONF_HOMEKIT_BRIDGE))
    if bridge is None:
        raise HomeAssistantError("Choose a HomeKit bridge in the ParkStart options first")
    plate = coordinator.find_plate(msg["plate"], msg.get("permit_id"))
    if plate is None:
        raise HomeAssistantError(f"{normalize_plate(msg['plate'])} is not a saved guest")
    homekit.async_set_shown(hass, bridge, _guest_entities(hass, coordinator, plate), msg["enabled"])
    # HomeKit's options are not ParkStart's: tell open pages to show the change.
    hass.bus.async_fire("parkstart_accounts_changed")


@_command(
    {
        vol.Required("type"): "parkstart/schedule/next",
        vol.Required("entry_id"): str,
        vol.Required("series_key"): str,
        vol.Required("enabled"): bool,
    }
)
async def ws_schedule_next(
    hass: HomeAssistant, coordinator: ParkStartCoordinator, msg: dict[str, Any]
) -> None:
    if coordinator.schedule is None:
        raise HomeAssistantError("This account has no schedules")
    coordinator.schedule.set_next_enabled(msg["series_key"], msg["enabled"])


@_command(
    {
        vol.Required("type"): "parkstart/schedule/refresh",
        vol.Required("entry_id"): str,
    }
)
async def ws_schedule_refresh(
    hass: HomeAssistant, coordinator: ParkStartCoordinator, msg: dict[str, Any]
) -> None:
    """Read the calendars again, right after the page changed one."""
    if coordinator.schedule:
        await coordinator.schedule.async_refresh()


@_command(
    {
        vol.Required("type"): "parkstart/calendar/create",
        vol.Required("entry_id"): str,
        vol.Optional("name", default="Guest parking"): str,
    }
)
async def ws_create_calendar(
    hass: HomeAssistant, coordinator: ParkStartCoordinator, msg: dict[str, Any]
) -> dict[str, str]:
    """Make a local calendar for schedules and use it for this account."""
    result = await hass.config_entries.flow.async_init(
        "local_calendar", context={"source": "user"}, data={"calendar_name": msg["name"]}
    )
    if result.get("type") != "create_entry":
        raise HomeAssistantError("Could not create the calendar")
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    entity_id = next(
        (
            e.entity_id
            for e in er.async_entries_for_config_entry(registry, result["result"].entry_id)
            if e.domain == "calendar"
        ),
        None,
    )
    if entity_id is None:
        raise HomeAssistantError("The calendar was created but has no entity")
    entry = coordinator.config_entry
    calendars = [*entry.options.get(CONF_CALENDARS, []), entity_id]
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_CALENDARS: calendars}
    )
    return {"entity_id": entity_id}


COMMANDS = (
    ws_subscribe,
    ws_add_guest,
    ws_remove_guest,
    ws_guest_settings,
    ws_start,
    ws_stop,
    ws_undo,
    ws_switched_off_devices,
    ws_guest_homekit,
    ws_schedule_next,
    ws_schedule_refresh,
    ws_create_calendar,
)


async def async_register_panel(hass: HomeAssistant, version: str) -> None:
    """Add the page to the sidebar while at least one account is set up."""
    data = hass.data.setdefault(_DATA_PANEL, {"commands": False, "static": False, "panel": False})
    if not data["commands"] and "websocket_api" in hass.config.components:
        for command in COMMANDS:
            websocket_api.async_register_command(hass, command)
        data["commands"] = True
    hass.bus.async_fire("parkstart_accounts_changed")
    # panel_custom is a helper library here: it is never set up as a component
    # unless configured in YAML, so only the frontend and http must be loaded.
    if not {"frontend", "http"} <= hass.config.components:
        return  # no frontend (tests, headless setups): nothing to show it in
    if not data["static"]:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(PANEL_DIR), cache_headers=False)]
        )
        data["static"] = True
    if data["panel"]:
        return
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_ELEMENT,
        module_url=f"{STATIC_URL}/parkstart-panel.js?v={version}",
        sidebar_title="ParkStart",
        sidebar_icon="mdi:car-clock",
        require_admin=True,
        config={},
    )
    data["panel"] = True


@callback
def async_remove_panel_if_unused(hass: HomeAssistant) -> None:
    """Take the page out of the sidebar once no account is left."""
    data = hass.data.get(_DATA_PANEL)
    hass.bus.async_fire("parkstart_accounts_changed")
    if not data or not data["panel"]:
        return
    if any(e.state is ConfigEntryState.LOADED for e in hass.config_entries.async_entries(DOMAIN)):
        return
    frontend.async_remove_panel(hass, PANEL_URL_PATH)
    data["panel"] = False
