"""Tests of the sidebar page's websocket commands."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .fake_portal import PortalState


async def test_overview_and_actions(
    hass: HomeAssistant, hass_ws_client, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    # The commands register when the websocket API is there; reload to pick it up.
    assert await async_setup_component(hass, "websocket_api", {})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": "parkstart/subscribe"})
    assert (await client.receive_json())["success"]
    overview = (await client.receive_json())["event"]
    account = overview["accounts"][0]
    assert account["permits"][0]["balance"] == 12.5
    assert [g["name"] for g in account["guests"]] == ["Visitor A", "YY111Y"]
    assert account["guests"][0]["entity_id"] == "switch.parking_visitor_a"

    await client.send_json_auto_id(
        {
            "type": "parkstart/guest/add",
            "entry_id": entry.entry_id,
            "plate": "ab-123-c",
            "name": "Cleaner",
        }
    )
    while (msg := await client.receive_json()).get("type") != "result":
        pass
    assert msg["success"], msg
    assert any(p["lp"] == "AB123C" for p in portal_state.plates)

    hass.states.async_set("device_tracker.cleaner_phone", "not_home")
    await client.send_json_auto_id(
        {
            "type": "parkstart/guest/settings",
            "entry_id": entry.entry_id,
            "plate": "AB123C",
            "arrival_entities": ["device_tracker.cleaner_phone"],
            "leave_delay": 15,
        }
    )
    while (msg := await client.receive_json()).get("type") != "result":
        pass
    assert msg["success"], msg
    settings = entry.runtime_data.guests.get("AB123C")
    assert settings.arrival_entities == ("device_tracker.cleaner_phone",)
    assert settings.leave_delay == 15

    await client.send_json_auto_id(
        {"type": "parkstart/parking/start", "entry_id": entry.entry_id, "plate": "AB123C"}
    )
    while (msg := await client.receive_json()).get("type") != "result":
        pass
    assert msg["success"], msg
    assert portal_state.starts[-1]["lp"] == "AB123C"


async def test_sidebar_panel_without_panel_custom_component(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """The page shows when the frontend runs, even though panel_custom is not set up.

    panel_custom is only a component when configured in YAML, so the integration
    must not wait for it.
    """
    from homeassistant.components.frontend import DATA_PANELS

    assert await async_setup_component(hass, "http", {})
    hass.config.components.add("frontend")
    assert "panel_custom" not in hass.config.components
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert "parkstart" in hass.data.get(DATA_PANELS, {})

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert "parkstart" not in hass.data.get(DATA_PANELS, {})
