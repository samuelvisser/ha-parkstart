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


async def test_residents_and_homekit_button(
    hass: HomeAssistant, hass_ws_client, entry: MockConfigEntry
) -> None:
    """Resident plates are marked; with a bridge chosen, a guest can be put on it."""
    bridge = MockConfigEntry(
        domain="homekit",
        title="Test Bridge",
        options={
            "mode": "bridge",
            "filter": {
                "include_domains": ["light"],
                "include_entities": ["sensor.outside"],
                "exclude_domains": [],
                "exclude_entities": [],
            },
        },
    )
    bridge.add_to_hass(hass)
    hass.states.async_set("sensor.outside", "1")
    hass.states.async_set("light.hall", "on")
    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.options,
            "permit_types": {"10001": "resident"},
            "homekit_bridge": bridge.entry_id,
        },
    )
    assert await async_setup_component(hass, "websocket_api", {})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": "parkstart/subscribe"})
    assert (await client.receive_json())["success"]
    account = (await client.receive_json())["event"]["accounts"][0]
    assert account["homekit_bridge"] == "Test Bridge"
    guest = account["guests"][0]
    assert guest["resident"] is True
    assert guest["in_homekit"] is False

    await client.send_json_auto_id(
        {
            "type": "parkstart/guest/homekit",
            "entry_id": entry.entry_id,
            "plate": "XX000X",
            "enabled": True,
        }
    )
    while (msg := await client.receive_json()).get("type") != "result":
        pass
    assert msg["success"], msg
    included = bridge.options["filter"]["include_entities"]
    assert included == ["sensor.outside", "switch.parking_visitor_a"]
    assert bridge.options["filter"]["include_domains"] == ["light"]
    # No name template: the switch keeps its own name.
    assert "switch.parking_visitor_a" not in (bridge.options.get("entity_config") or {})

    await client.send_json_auto_id(
        {
            "type": "parkstart/guest/homekit",
            "entry_id": entry.entry_id,
            "plate": "XX000X",
            "enabled": False,
        }
    )
    while (msg := await client.receive_json()).get("type") != "result":
        pass
    assert msg["success"], msg
    assert bridge.options["filter"]["include_entities"] == ["sensor.outside"]


async def test_homekit_on_a_bridge_in_exclude_mode(hass: HomeAssistant) -> None:
    """On a bridge that shows everything but some domains, only the guest's entities move."""
    from custom_components.parkstart import homekit

    bridge = MockConfigEntry(
        domain="homekit",
        options={"mode": "bridge", "filter": {"exclude_domains": ["sensor"]}},
    )
    bridge.add_to_hass(hass)
    hass.states.async_set("switch.other", "on")
    hass.states.async_set("sensor.x", "1")
    hass.states.async_set("switch.parking_a", "off")
    assert homekit.shows(bridge, "switch.parking_a")
    homekit.async_set_shown(hass, bridge, ["switch.parking_a"], False)
    assert bridge.options["filter"]["exclude_entities"] == ["switch.parking_a"]
    assert homekit.shows(bridge, "switch.other")
    homekit.async_set_shown(hass, bridge, ["switch.parking_a"], True)
    assert homekit.shows(bridge, "switch.parking_a")
    assert not homekit.shows(bridge, "sensor.x")
    # An excluded domain still lets one entity of it be shown, and nothing else moves.
    homekit.async_set_shown(hass, bridge, ["sensor.x"], True)
    assert homekit.shows(bridge, "sensor.x")
    assert homekit.shows(bridge, "switch.other")


async def test_homekit_name_template(
    hass: HomeAssistant, hass_ws_client, entry: MockConfigEntry
) -> None:
    """Guests put on the bridge get the templated name; a new template renames them."""
    bridge = MockConfigEntry(
        domain="homekit",
        title="Test Bridge",
        options={
            "mode": "bridge",
            "filter": {"include_entities": ["sensor.outside"]},
            "entity_config": {"sensor.outside": {"name": "Outside"}},
        },
    )
    bridge.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.options,
            "homekit_bridge": bridge.entry_id,
            "homekit_name": "Parking {{ name }} ({{ plate }})",
        },
    )
    assert await async_setup_component(hass, "websocket_api", {})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)

    async def set_shown(enabled: bool) -> None:
        await client.send_json_auto_id(
            {
                "type": "parkstart/guest/homekit",
                "entry_id": entry.entry_id,
                "plate": "XX000X",
                "enabled": enabled,
            }
        )
        msg = await client.receive_json()
        assert msg["success"], msg

    await set_shown(True)
    config = bridge.options["entity_config"]
    assert config["switch.parking_visitor_a"] == {"name": "Parking Visitor A (XX000X)"}
    assert config["sensor.outside"] == {"name": "Outside"}

    # A new template renames guests already on the bridge.
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "homekit_name": "{{ name }} parks"}
    )
    await hass.async_block_till_done()
    config = bridge.options["entity_config"]
    assert config["switch.parking_visitor_a"] == {"name": "Visitor A parks"}

    # Taken off the bridge, the name goes too.
    await set_shown(False)
    assert bridge.options["entity_config"] == {"sensor.outside": {"name": "Outside"}}
