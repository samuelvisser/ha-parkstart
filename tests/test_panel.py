"""Tests of the sidebar page's websocket commands."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .fake_portal import PortalState
from .test_init import _portal_session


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
    assert account["guests"][0]["entity_id"] == "switch.parking_xx000x"
    assert account["history"] == []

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
            # The page sends the permit of a parked or planned car too.
            "permit_id": 1,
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


async def test_residents_hidden(
    hass: HomeAssistant, hass_ws_client, entry: MockConfigEntry
) -> None:
    """Plates on a resident permit get no row on the page, no switch and no device."""
    assert hass.states.get("switch.parking_xx000x") is not None
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "permit_types": {"10001": "resident"}}
    )
    assert await async_setup_component(hass, "websocket_api", {})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("switch.parking_xx000x") is None
    assert hass.states.get("sensor.parking_xx000x_license_plate") is None

    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "parkstart/subscribe"})
    assert (await client.receive_json())["success"]
    account = (await client.receive_json())["event"]["accounts"][0]
    assert account["guests"] == []


async def test_homekit_button(hass: HomeAssistant, hass_ws_client, entry: MockConfigEntry) -> None:
    """With a bridge chosen, a guest can be put on it and taken off again."""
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
    assert included == ["sensor.outside", "switch.parking_xx000x"]
    assert bridge.options["filter"]["include_domains"] == ["light"]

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


async def test_parked_guests_first(
    hass: HomeAssistant, hass_ws_client, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """A guest who is parked comes before the others, whatever the name."""
    from datetime import timedelta

    _portal_session(portal_state, timedelta(hours=1), timedelta(hours=1), plate="YY111Y")
    assert await async_setup_component(hass, "websocket_api", {})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "parkstart/subscribe"})
    assert (await client.receive_json())["success"]
    account = (await client.receive_json())["event"]["accounts"][0]
    assert [g["name"] for g in account["guests"]] == ["YY111Y", "Visitor A"]
    assert account["guests"][0]["session"] is not None
    # The page shows parked guests in a section of their own.
    assert [g["parked"] for g in account["guests"]] == [True, False]


async def test_undo_pending_start(
    hass: HomeAssistant, hass_ws_client, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """A switch start that waits out the undo time shows on the page with its due
    time, and the page can call it off."""
    from datetime import timedelta

    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    assert await async_setup_component(hass, "websocket_api", {})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.parking_xx000x"}, blocking=True
    )
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "parkstart/subscribe"})
    assert (await client.receive_json())["success"]
    account = (await client.receive_json())["event"]["accounts"][0]
    guest = next(g for g in account["guests"] if g["plate"] == "XX000X")
    assert guest["start_pending_until"] is not None
    assert guest["parked"] is True

    await client.send_json_auto_id(
        {"type": "parkstart/parking/undo", "entry_id": entry.entry_id, "plate": "XX000X"}
    )
    while (msg := await client.receive_json())["type"] == "event":
        pass
    assert msg["success"]
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=60))
    await hass.async_block_till_done()
    assert portal_state.starts == []
    assert hass.states.get("switch.parking_xx000x").state == "off"

    # Nothing left to undo: an error, not a silent no-op.
    await client.send_json_auto_id(
        {"type": "parkstart/parking/undo", "entry_id": entry.entry_id, "plate": "XX000X"}
    )
    while (msg := await client.receive_json())["type"] == "event":
        pass
    assert not msg["success"]


async def test_switched_off_devices_switched_on_when_picked(
    hass: HomeAssistant, hass_ws_client, entry: MockConfigEntry, freezer
) -> None:
    """Device trackers their integration switched off (a router's clients) are
    offered on the page, new ones marked, and switched on when picked."""
    from datetime import timedelta

    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util

    registry = er.async_get(hass)
    now = dt_util.utcnow()
    freezer.move_to(now - timedelta(days=40))
    from homeassistant.helpers import device_registry as dr

    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        connections={(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:00:00:03")},
        name="Phone",
    )
    old = registry.async_get_or_create(
        "device_tracker",
        "router_example",
        "aa:bb:cc:00:00:03",
        device_id=device.id,
        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
    )
    freezer.move_to(now)
    new = registry.async_get_or_create(
        "device_tracker",
        "router_example",
        "aa:bb:cc:00:00:01",
        original_name="New phone",
        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
    )
    registry.async_get_or_create(
        "device_tracker",
        "router_example",
        "aa:bb:cc:00:00:02",
        original_name="Turned off by hand",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    assert await async_setup_component(hass, "websocket_api", {})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "parkstart/devices/switched_off"})
    devices = (await client.receive_json())["result"]
    assert [d["entity_id"] for d in devices] == [new.entity_id, old.entity_id]
    assert devices[0]["name"] == "New phone"
    assert [d["new"] for d in devices] == [True, False]
    # Without an entity name, the device's name; and its Wi-Fi address.
    assert devices[1]["name"] == "Phone"
    assert devices[1]["mac"] == "aa:bb:cc:00:00:03"

    await client.send_json_auto_id(
        {
            "type": "parkstart/guest/settings",
            "entry_id": entry.entry_id,
            "plate": "XX000X",
            "arrival_entities": [old.entity_id],
        }
    )
    assert (await client.receive_json())["success"]
    assert registry.async_get(old.entity_id).disabled_by is None
    assert entry.runtime_data.guests.get("XX000X").arrival_entities == (old.entity_id,)
