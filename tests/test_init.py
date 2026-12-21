"""End-to-end tests of the integration against the fake portal."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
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


async def test_max_duration(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    from homeassistant.exceptions import HomeAssistantError

    with pytest.raises(HomeAssistantError, match="maximum"):
        await hass.services.async_call(
            DOMAIN,
            "start_parking",
            {"license_plate": "XX000X", "duration": {"hours": 30}},
            blocking=True,
        )
    assert portal_state.starts == []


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
