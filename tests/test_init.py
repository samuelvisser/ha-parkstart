"""End-to-end tests of the integration against the fake portal."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from aiohttp.test_utils import TestServer
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    async_get_persistent_notifications,
)

from custom_components.parkstart.config_flow import portal_url
from custom_components.parkstart.const import (
    CONF_PORTAL,
    CONF_PORTAL_URL,
    DEFAULT_NAME_TEMPLATE,
    DOMAIN,
    VERSION,
)

from .fake_portal import EMAIL, PASSWORD, PortalState, history_row


def test_portal_url() -> None:
    assert portal_url("Gouda") == "https://parkstart-gouda.parkpermit.eu"
    assert portal_url("Alphen aan den Rijn") == ("https://parkstart-alphenaandenrijn.parkpermit.eu")
    assert portal_url("https://parkstart-x.parkpermit.eu/Customer") == (
        "https://parkstart-x.parkpermit.eu"
    )
    assert portal_url("parkstart-y.parkpermit.eu") == "https://parkstart-y.parkpermit.eu"


async def test_config_flow(hass: HomeAssistant, portal: TestServer) -> None:
    url = str(portal.make_url("")).rstrip("/")
    with patch("custom_components.parkstart.config_flow.portal_url", return_value=url):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PORTAL: "x", CONF_EMAIL: EMAIL, CONF_PASSWORD: "wrong"}
        )
        assert result["errors"] == {"base": "invalid_auth"}
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PORTAL: "x", CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD}
        )
        assert result["step_id"] == "products"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"Bezoeker bewoner (Sector 1 (Example)) · 10001": "guest"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_PORTAL_URL] == url
    assert result["options"] == {"permit_types": {"10001": "guest"}}


async def test_guest_switches(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    state = hass.states.get("switch.parking_xx000x")
    assert state is not None
    assert state.state == "off"
    assert state.attributes["license_plate"] == "XX000X"
    assert hass.states.get("switch.parking_yy111y") is not None
    assert hass.states.get("sensor.parking_balance").state == "12.5"

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.parking_xx000x"}, blocking=True
    )
    # The switch waits out the undo time before it really starts parking.
    state = hass.states.get("switch.parking_xx000x")
    assert state.state == "on"
    assert state.attributes["start_pending_until"] is not None
    assert portal_state.starts == []
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=16))
    await hass.async_block_till_done()
    body = portal_state.starts[0]
    assert body["lp"] == "XX000X"
    # Ends at local midnight by default.
    end = dt_util.parse_datetime(body["timeEnd"].replace(".000Z", "+00:00"))
    assert dt_util.as_local(end) == dt_util.start_of_local_day() + timedelta(days=1)


async def test_switch_turned_off_within_undo_time_starts_nothing(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.parking_xx000x"}, blocking=True
    )
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.parking_xx000x"}, blocking=True
    )
    assert hass.states.get("switch.parking_xx000x").state == "off"
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=60))
    await hass.async_block_till_done()
    assert portal_state.starts == []
    assert portal_state.stops == []


async def test_undo_time_zero_starts_at_once(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    hass.config_entries.async_update_entry(entry, options={**entry.options, "start_delay": 0})
    await hass.async_block_till_done()
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.parking_xx000x"}, blocking=True
    )
    assert len(portal_state.starts) == 1


async def test_turn_off_stops_running_session(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    now = dt_util.now().astimezone(dt_util.get_time_zone("Europe/Amsterdam"))
    portal_state.sessions = [
        {
            "id": 42,
            "permitId": 10001,
            "lp": "XX000X",
            "lpDescription": "Visitor A",
            "timeStartUtc": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:00"),
            "timeEndUtc": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:00"),
            "costMoney": 1.0,
            "isActive": True,
        }
    ]
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("switch.parking_xx000x").state == "on"
    assert hass.states.get("sensor.parking_parked_cars").state == "1"

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.parking_xx000x"}, blocking=True
    )
    assert portal_state.stops == [42]
    assert hass.states.get("switch.parking_xx000x").state == "off"


async def test_add_and_remove_guest(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    await hass.services.async_call(
        DOMAIN, "add_guest", {"license_plate": "ab-123-c", "name": "Cleaner"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get("switch.parking_ab123c") is not None
    await hass.services.async_call(
        DOMAIN, "remove_guest", {"entity_id": "switch.parking_ab123c"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get("switch.parking_ab123c") is None

    # Saved again under a new plate with the same name: the entity id follows the plate.
    await hass.services.async_call(
        DOMAIN, "add_guest", {"license_plate": "cd-456-e", "name": "Cleaner"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get("switch.parking_cd456e") is not None
    assert hass.states.get("switch.parking_ab123c") is None


def _portal_session(
    state: PortalState, start: timedelta, end: timedelta, plate: str = "XX000X"
) -> int:
    """Put a session in the portal that started `start` ago and ends `end` from now."""
    from zoneinfo import ZoneInfo

    now = dt_util.now(ZoneInfo("Europe/Amsterdam"))
    state.next_session_id += 1
    state.sessions.append(
        {
            "id": state.next_session_id,
            "permitId": 10001,
            "lp": plate,
            "lpDescription": "",
            "timeStartUtc": (now - start).strftime("%Y-%m-%dT%H:%M:%S"),
            "timeEndUtc": (now + end).strftime("%Y-%m-%dT%H:%M:%S"),
            "costMoney": 0.0,
            "isActive": True,
        }
    )
    return state.next_session_id


async def _reload_with(hass: HomeAssistant, entry: MockConfigEntry, **options: object) -> None:
    hass.config_entries.async_update_entry(entry, options={**entry.options, **options})
    await hass.async_block_till_done()
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_limit_stops_parking(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    from pytest_homeassistant_custom_component.common import async_capture_events

    events = async_capture_events(hass, "parkstart_limit_reached")
    session_id = _portal_session(portal_state, timedelta(hours=3), timedelta(hours=2))
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get("switch.parking_xx000x")
    assert state.attributes["started_by"] == "manual"
    assert state.attributes["guest_parking"] is True
    assert state.attributes["limit_end"] is not None
    # Lowering the limit below the session's age stops it right away.
    await _reload_with(hass, entry, max_manual_hours=2)
    assert portal_state.stops == [session_id]
    assert events[0].data["started_by"] == "manual"
    assert events[0].data["limit_hours"] == 2
    assert events[0].data["guest"] is True


async def test_subscription_is_left_alone(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    from pytest_homeassistant_custom_component.common import async_capture_events

    started = async_capture_events(hass, "parkstart_session_started")
    # An unknown product name: a session planned for a year is a resident's car.
    portal_state.permit_product = "Parkeervergunning"
    await entry.runtime_data.async_refresh()
    _portal_session(portal_state, timedelta(days=60), timedelta(days=300), plate="ZZ999Z")
    coordinator = entry.runtime_data
    await coordinator.async_refresh()
    await coordinator._async_enforce_limits()
    await hass.async_block_till_done()
    assert portal_state.stops == []
    assert started[0].data["guest"] is False
    assert started[0].data["limit_end"] is None


async def test_permit_types_option(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    session_id = _portal_session(portal_state, timedelta(hours=3), timedelta(hours=2))
    await _reload_with(hass, entry, permit_types={"10001": "resident"}, max_manual_hours=2)
    await entry.runtime_data._async_enforce_limits()
    assert portal_state.stops == []
    await _reload_with(hass, entry, permit_types={"10001": "guest"})
    await entry.runtime_data._async_enforce_limits()
    assert portal_state.stops == [session_id]


async def test_options_flow(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "default_end": "end_of_day",
            "default_duration": 4,
            "max_manual_hours": 168,
            "max_automatic_hours": 24,
            "lookahead_days": 60,
            "scan_interval": 5,
            "start_delay": 30,
            "sign_in_pause": 15,
        },
    )
    assert result["step_id"] == "products"
    product = next(iter(result["data_schema"].schema))
    assert str(product).endswith("· 10001")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {str(product): "resident"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["max_automatic_hours"] == 24
    assert entry.options["start_delay"] == 30
    assert entry.options["permit_types"] == {"10001": "resident"}


async def test_name_template(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    values = {
        "default_end": "end_of_day",
        "default_duration": 4,
        "max_manual_hours": 168,
        "max_automatic_hours": 24,
        "lookahead_days": 60,
        "scan_interval": 5,
        "start_delay": 15,
        "sign_in_pause": 15,
    }
    assert hass.states.get("switch.parking_xx000x").name == "Parking Visitor A"
    result = await hass.config_entries.options.async_init(entry.entry_id)
    # The empty field suggests the default, which names guests as an empty one does.
    field = next(k for k in result["data_schema"].schema if str(k) == "name_template")
    assert field.description["suggested_value"] == DEFAULT_NAME_TEMPLATE
    from custom_components.parkstart.entity import guest_name

    plate = entry.runtime_data.find_plate("XX000X")
    assert guest_name(hass, DEFAULT_NAME_TEMPLATE, plate, entry.title) == "Parking Visitor A"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**values, "name_template": "{{ '' }}"}
    )
    assert result["errors"] == {"name_template": "invalid_template"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**values, "name_template": "{{ name }} parks ({{ plate }})"}
    )
    product = next(iter(result["data_schema"].schema))
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {str(product): "guest"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["name_template"] == "{{ name }} parks ({{ plate }})"
    # The guest's device (and so its switch) is named by the template; the entity id stays.
    state = hass.states.get("switch.parking_xx000x")
    assert state.name == "Visitor A parks (XX000X)"


async def test_guest_devices(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """Each guest has a device under the account's, with the plate as its model."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    ent = er.async_get(hass).async_get("switch.parking_xx000x")
    devices = dr.async_get(hass)
    device = devices.async_get(ent.device_id)
    account = devices.async_get_device(identifiers={(DOMAIN, entry.entry_id)})
    assert device.name == "Parking Visitor A"
    assert device.model == "XX000X"
    assert device.sw_version == VERSION
    assert account.sw_version == VERSION
    assert device.via_device_id == account.id
    assert hass.states.get("switch.parking_xx000x").name == "Parking Visitor A"

    # A guest that is gone from ParkStart loses its device too.
    portal_state.plates[:] = [p for p in portal_state.plates if p["lp"] != "XX000X"]
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert devices.async_get(device.id) is None


async def test_guest_device_parked_until_and_triggers(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """A guest's device shows until when the car parks and has triggers of its own."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.parkstart.device_trigger import (
        _event_data,
        async_get_triggers,
    )

    assert hass.states.get("sensor.parking_xx000x_parked_until").state == "unknown"
    _portal_session(portal_state, timedelta(hours=1), timedelta(hours=2))
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.parking_xx000x_parked_until").state not in (
        "unknown",
        "unavailable",
    )

    guest_device = er.async_get(hass).async_get("switch.parking_xx000x").device_id
    assert await async_get_triggers(hass, guest_device)
    assert _event_data(hass, guest_device) == {
        "config_entry_id": entry.entry_id,
        "license_plate": "XX000X",
    }


async def test_guest_device_plate_and_activity(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """The device shows the plate, and its events land in the device's activity."""
    from homeassistant.const import EntityCategory
    from homeassistant.core import Event
    from homeassistant.helpers import entity_registry as er

    from custom_components.parkstart.const import EVENT_SESSION_ENDED, EVENT_SESSION_STARTED
    from custom_components.parkstart.logbook import async_describe_events

    plate_entity = er.async_get(hass).async_get("sensor.parking_xx000x_license_plate")
    assert plate_entity.entity_category is EntityCategory.DIAGNOSTIC
    assert hass.states.get("sensor.parking_xx000x_license_plate").state == "XX000X"

    switch = er.async_get(hass).async_get("switch.parking_xx000x")
    ids = entry.runtime_data.guest_ids("XX000X", None)
    assert ids == {"device_id": switch.device_id, "entity_id": "switch.parking_xx000x"}

    describers = {}
    async_describe_events(hass, lambda domain, event, fn: describers.__setitem__(event, fn))
    started = describers[EVENT_SESSION_STARTED](
        Event(
            EVENT_SESSION_STARTED,
            {
                **ids,
                "name": "Visitor A",
                "end": "2030-01-01T15:00:00+00:00",
                "started_by": "automatic",
            },
        )
    )
    assert started["name"] == "Visitor A"
    assert started["entity_id"] == "switch.parking_xx000x"
    assert started["message"].startswith("started parking until")
    assert started["message"].endswith("(automatic)")
    ended = describers[EVENT_SESSION_ENDED](Event(EVENT_SESSION_ENDED, {**ids, "cost": 1.5}))
    assert ended["message"] == "stopped parking, cost 1.50"


async def test_diagnostics_hide_personal_fields(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    from custom_components.parkstart.diagnostics import async_get_config_entry_diagnostics

    _portal_session(portal_state, timedelta(hours=1), timedelta(hours=1))
    await entry.runtime_data.async_refresh()
    result = await async_get_config_entry_diagnostics(hass, entry)
    session = result["portal_sessions"][0]
    assert session["lp"] == "**REDACTED**"
    assert session["lpDescription"] == "**REDACTED**"
    assert session["isActive"] is True
    assert result["portal_permits"][0]["permitProduct"] == "Bezoeker bewoner"
    assert result["portal_permits"][0]["customerId"] == "**REDACTED**"
    assert "XX000X" not in str(result)


def test_guess_permit_type() -> None:
    from custom_components.parkstart.api import Permit
    from custom_components.parkstart.coordinator import guess_permit_type

    def permit(product: str) -> Permit:
        return Permit(1, 0, product, "", "", "", True, None)

    assert guess_permit_type(permit("Bezoeker bewoner")) == "guest"
    assert guess_permit_type(permit("Bezoekersvergunning")) == "guest"
    assert guess_permit_type(permit("Visitor permit")) == "guest"
    assert guess_permit_type(permit("Bewoner 1e")) == "resident"
    assert guess_permit_type(permit("Resident permit")) == "resident"
    assert guess_permit_type(permit("Mantelzorg")) is None
    assert guess_permit_type(permit("Mantelzorg"), long_running=True) == "resident"


async def test_resident_permit_by_name(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    portal_state.permit_product = "Bewoner 1e"
    _portal_session(portal_state, timedelta(hours=3), timedelta(hours=2))
    await _reload_with(hass, entry, max_manual_hours=2)
    assert portal_state.stops == []
    # A resident's car gets no guest switch.
    assert hass.states.get("switch.parking_xx000x") is None


async def test_failed_start_tells(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """A switch whose start fails sends start_failed and leaves a notification."""
    events = async_capture_events(hass, "parkstart_start_failed")
    portal_state.start_answer = {"successful": False}
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.parking_xx000x"}, blocking=True
    )
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=16))
    await hass.async_block_till_done()
    assert len(events) == 1
    data = events[0].data
    assert data["license_plate"] == "XX000X"
    assert data["name"] == "Visitor A"
    assert data["started_by"] == "manual"
    assert data["guest"] is True
    assert "refused" in data["reason"]
    assert data["entity_id"] == "switch.parking_xx000x"
    notifications = async_get_persistent_notifications(hass)
    assert any("Visitor A" in n["message"] for n in notifications.values())
    assert hass.states.get("switch.parking_xx000x").state == "off"

    # A later start that works clears the notification.
    portal_state.start_answer = {"successful": True}
    await entry.runtime_data.async_start("XX000X", dt_util.utcnow() + timedelta(hours=2))
    assert not any("Visitor A" in n["message"] for n in notifications.values())


async def test_signed_out_start_logs_in(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """While signed out (a 403 here), entities are unavailable, so it shows that
    parking can't be done from Home Assistant now; a start still logs in at once."""
    portal_state.forbidden = True
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("switch.parking_xx000x").state == "unavailable"
    assert portal_state.logins == 1

    await entry.runtime_data.async_start("XX000X", dt_util.utcnow() + timedelta(hours=2))
    await hass.async_block_till_done()
    assert portal_state.logins == 2
    assert len(portal_state.starts) == 1
    assert hass.states.get("switch.parking_xx000x").state == "on"


async def test_start_checks_sessions_started_elsewhere(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """A session started in the app since the last update is not paid for twice."""
    now = dt_util.now().astimezone(dt_util.get_time_zone("Europe/Amsterdam"))
    portal_state.sessions = [
        {
            "id": 43,
            "permitId": 10001,
            "lp": "XX000X",
            "timeStartUtc": (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:00"),
            "timeEndUtc": (now + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:00"),
            "isActive": True,
        }
    ]
    started = async_capture_events(hass, "parkstart_session_started")
    await entry.runtime_data.async_start("XX000X", dt_util.utcnow() + timedelta(hours=2))
    await hass.async_block_till_done()
    assert portal_state.starts == []
    assert hass.states.get("switch.parking_xx000x").state == "on"
    assert len(started) == 1


async def test_history_keeps_ended_sessions(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """A session that ends goes into the history, which an action returns."""
    now = dt_util.now().astimezone(dt_util.get_time_zone("Europe/Amsterdam"))
    portal_state.sessions = [
        {
            "id": 42,
            "permitId": 10001,
            "lp": "XX000X",
            "lpDescription": "Visitor A",
            "timeStartUtc": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:00"),
            "timeEndUtc": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:00"),
            "costMoney": 1.25,
            "isActive": True,
        }
    ]
    await entry.runtime_data.async_refresh()
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.parking_xx000x"}, blocking=True
    )
    await hass.async_block_till_done()

    (past,) = entry.runtime_data.history.sessions()
    assert past.session_id == 42
    assert past.cost == 1.25
    assert past.end <= dt_util.utcnow()  # stopped early: it ended now, not as planned

    response = await hass.services.async_call(
        DOMAIN, "get_history", {"license_plate": "xx-000-x"}, blocking=True, return_response=True
    )
    assert response["count"] == 1
    assert response["total_cost"] == 1.25
    assert response["sessions"][0]["plate"] == "XX000X"
    assert response["sessions"][0]["minutes"] >= 59
    response = await hass.services.async_call(
        DOMAIN,
        "get_history",
        {"since": dt_util.utcnow() + timedelta(minutes=1)},
        blocking=True,
        return_response=True,
    )
    assert response == {"sessions": [], "count": 0, "total_cost": 0.0}

    # Kept across a reload.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await hass.async_block_till_done()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert [s.session_id for s in entry.runtime_data.history.sessions()] == [42]


async def test_history_read_from_portal(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """The portal's history is read a while after setup and after a session ends;
    it replaces what Home Assistant recorded itself, even under another id."""
    now = dt_util.now().astimezone(dt_util.get_time_zone("Europe/Amsterdam"))
    start = (now - timedelta(hours=1)).replace(second=0, microsecond=0)
    portal_state.sessions = [
        {
            "id": 42,
            "permitId": 10001,
            "lp": "XX000X",
            "lpDescription": "Visitor A",
            "timeStartUtc": start.strftime("%Y-%m-%dT%H:%M:00"),
            "timeEndUtc": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:00"),
            "costMoney": 0.5,
            "isActive": True,
        }
    ]
    await entry.runtime_data.async_refresh()
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.parking_xx000x"}, blocking=True
    )
    await hass.async_block_till_done()
    assert [s.confirmed for s in entry.runtime_data.history.sessions()] == [False]

    utc = "%Y-%m-%dT%H:%M:%SZ"
    portal_state.history = [
        history_row(
            4000042,
            "XX000X",
            dt_util.as_utc(start).strftime(utc),
            dt_util.utcnow().strftime(utc),
            0.51,
        ),
        history_row(4000007, "YY111Y", "2026-01-05T09:00:00Z", "2026-01-05T11:00:00Z", 0.8),
    ]
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=3))
    await hass.async_block_till_done(wait_background_tasks=True)

    history = entry.runtime_data.history.sessions()
    assert [s.session_id for s in history] == [4000042, 4000007]
    assert history[0].confirmed
    assert history[0].cost == 0.51
    assert history[0].name == "Visitor A"
    assert history[0].started_by == "manual"


async def test_firewall_block_is_reported(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """A firewall block shows in Repairs and slows the updates, until it is lifted."""
    from homeassistant.helpers import issue_registry as ir

    coordinator = entry.runtime_data
    normal = coordinator.update_interval
    portal_state.blocked = True
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("switch.parking_xx000x").state == "unavailable"
    issue_id = f"portal_blocked_{entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None
    assert coordinator.update_interval == timedelta(minutes=30)

    portal_state.blocked = False
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("switch.parking_xx000x").state == "off"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
    assert coordinator.update_interval == normal


async def test_limit_alert_survives_restart(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """A limit alert nobody acknowledged is fired again once Home Assistant has started."""
    coordinator = entry.runtime_data
    coordinator.limit_alerts.add({"session_id": 42, "license_plate": "XX000X"})
    opened = async_capture_events(hass, "parkstart_limit_alert_open")
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await hass.async_block_till_done()

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert [e.data["session_id"] for e in opened] == [42]

    await hass.services.async_call(
        DOMAIN, "acknowledge_limit_alert", {"session_id": 42}, blocking=True
    )
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=10))
    await hass.async_block_till_done()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(opened) == 1
