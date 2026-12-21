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
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.parkstart.config_flow import portal_url
from custom_components.parkstart.const import (
    CONF_PORTAL,
    CONF_PORTAL_URL,
    DOMAIN,
)

from .fake_portal import EMAIL, PASSWORD, PortalState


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
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_PORTAL_URL] == url


async def test_guest_switches(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    state = hass.states.get("switch.parking_visitor_a")
    assert state is not None
    assert state.state == "off"
    assert state.attributes["license_plate"] == "XX000X"
    assert hass.states.get("switch.parking_yy111y") is not None
    assert hass.states.get("sensor.parking_balance").state == "12.5"

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.parking_visitor_a"}, blocking=True
    )
    body = portal_state.starts[0]
    assert body["lp"] == "XX000X"
    # Ends at local midnight by default.
    end = dt_util.parse_datetime(body["timeEnd"].replace(".000Z", "+00:00"))
    assert dt_util.as_local(end) == dt_util.start_of_local_day() + timedelta(days=1)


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
    assert hass.states.get("switch.parking_visitor_a").state == "on"
    assert hass.states.get("sensor.parking_parked_cars").state == "1"

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.parking_visitor_a"}, blocking=True
    )
    assert portal_state.stops == [42]
    assert hass.states.get("switch.parking_visitor_a").state == "off"


async def test_add_and_remove_guest(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    await hass.services.async_call(
        DOMAIN, "add_guest", {"license_plate": "ab-123-c", "name": "Cleaner"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get("switch.parking_cleaner") is not None
    await hass.services.async_call(
        DOMAIN, "remove_guest", {"entity_id": "switch.parking_cleaner"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get("switch.parking_cleaner") is None


async def test_notifications(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    from pytest_homeassistant_custom_component.common import async_mock_service

    calls = async_mock_service(hass, "notify", "mobile_app_phone")
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "notify_services": ["notify.mobile_app_phone"]}
    )
    await hass.async_block_till_done()
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.parking_visitor_a"}, blocking=True
    )
    await hass.async_block_till_done()
    assert len(calls) == 1
    assert calls[0].data["message"].startswith("Parking started for Visitor A (XX000X)")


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


async def test_limit_stops_parking_and_alerts(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    from pytest_homeassistant_custom_component.common import async_mock_service

    calls = async_mock_service(hass, "notify", "mobile_app_phone")
    session_id = _portal_session(portal_state, timedelta(hours=3), timedelta(hours=2))
    await _reload_with(hass, entry, notify_services=["notify.mobile_app_phone"], max_manual_hours=2)
    coordinator = entry.runtime_data
    await coordinator._async_enforce_limits()
    await hass.async_block_till_done()
    assert portal_state.stops == [session_id]
    alert = next(c for c in calls if c.data.get("title") == "Parking stopped")
    assert alert.data["data"]["push"]["interruption-level"] == "critical"
    action = alert.data["data"]["actions"][0]["action"]

    hass.bus.async_fire("mobile_app_notification_action", {"action": action})
    await hass.async_block_till_done()
    assert calls[-1].data["message"] == "clear_notification"


async def test_subscription_is_left_alone(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    from pytest_homeassistant_custom_component.common import async_mock_service

    calls = async_mock_service(hass, "notify", "mobile_app_phone")
    await _reload_with(
        hass,
        entry,
        notify_services=["notify.mobile_app_phone"],
        remind_services=["notify.mobile_app_phone"],
    )
    # The resident's own car: parked for months, planned for a year.
    _portal_session(portal_state, timedelta(days=60), timedelta(days=300), plate="ZZ999Z")
    coordinator = entry.runtime_data
    await coordinator.async_refresh()
    await coordinator._async_enforce_limits()
    await coordinator.reminders.async_check()
    await hass.async_block_till_done()
    assert portal_state.stops == []
    assert calls == []


async def test_guest_permits_option(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    session_id = _portal_session(portal_state, timedelta(hours=3), timedelta(hours=2))
    await _reload_with(hass, entry, guest_permits=["424242"], max_manual_hours=2)
    coordinator = entry.runtime_data
    await coordinator._async_enforce_limits()
    assert portal_state.stops == []
    await _reload_with(hass, entry, guest_permits=["10001"])
    await entry.runtime_data._async_enforce_limits()
    assert portal_state.stops == [session_id]


async def test_long_parking_reminder(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    from pytest_homeassistant_custom_component.common import async_mock_service

    calls = async_mock_service(hass, "notify", "mobile_app_phone")
    _portal_session(portal_state, timedelta(hours=11), timedelta(hours=2))
    await _reload_with(hass, entry, remind_services=["notify.mobile_app_phone"])
    reminders = entry.runtime_data.reminders
    await reminders.async_check()
    await reminders.async_check()
    await hass.async_block_till_done()
    sent = [c for c in calls if c.data.get("title") == "Still parked"]
    assert len(sent) == 1
    assert sent[0].data["message"].startswith("Visitor A (XX000X) has been parked for 11 hours")


def test_reminders_due() -> None:
    from datetime import datetime

    from custom_components.parkstart.api import ParkingSession
    from custom_components.parkstart.reminders import reminders_due

    start = datetime(2027, 1, 4, 8, tzinfo=dt_util.UTC)
    session = ParkingSession(
        session_id=1,
        permit_id=1,
        plate="XX000X",
        label="",
        start=start,
        end=start + timedelta(days=2),
        cost=0.0,
        is_active=True,
        zone="",
    )
    after, repeat = timedelta(hours=10), timedelta(hours=5)
    assert reminders_due(session, start + timedelta(hours=9), after, repeat) == 0
    assert reminders_due(session, start + timedelta(hours=10), after, repeat) == 1
    assert reminders_due(session, start + timedelta(hours=14), after, repeat) == 1
    assert reminders_due(session, start + timedelta(hours=15), after, repeat) == 2
    assert reminders_due(session, start + timedelta(hours=21), after, repeat) == 3


async def test_options_flow(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    schema = result["data_schema"].schema
    permits = next(v for k, v in schema.items() if k == "guest_permits")
    assert permits.config["options"][0]["value"] == "10001"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "default_end": "end_of_day",
            "default_duration": 4,
            "max_manual_hours": 168,
            "max_automatic_hours": 24,
            "alert_repeat_minutes": 10,
            "guest_permits": ["10001"],
            "remind_after_hours": 10,
            "remind_repeat_hours": 5,
            "remind_services": [],
            "remind_quiet_start": "01:00:00",
            "remind_quiet_end": "07:00:00",
            "lookahead_days": 60,
            "scan_interval": 5,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["remind_after_hours"] == 10


def test_quiet_hours() -> None:
    from datetime import time

    from custom_components.parkstart.reminders import in_quiet_hours

    start, end = time(1), time(7)
    assert in_quiet_hours(time(3), start, end)
    assert not in_quiet_hours(time(7), start, end)
    assert not in_quiet_hours(time(0, 59), start, end)
    assert in_quiet_hours(time(23, 30), time(23), time(6))
    assert in_quiet_hours(time(2), time(23), time(6))
    assert not in_quiet_hours(time(12), time(23), time(6))
    assert not in_quiet_hours(time(3), None, end)


async def test_reminder_waits_for_quiet_hours(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    from pytest_homeassistant_custom_component.common import async_mock_service

    calls = async_mock_service(hass, "notify", "mobile_app_phone")
    _portal_session(portal_state, timedelta(hours=11), timedelta(hours=2))
    now = dt_util.now()
    await _reload_with(
        hass,
        entry,
        remind_services=["notify.mobile_app_phone"],
        remind_quiet_start=(now - timedelta(minutes=30)).strftime("%H:%M:%S"),
        remind_quiet_end=(now + timedelta(minutes=30)).strftime("%H:%M:%S"),
    )
    await entry.runtime_data.reminders.async_check()
    await hass.async_block_till_done()
    assert [c for c in calls if c.data.get("title") == "Still parked"] == []
