"""Tests of starting and stopping parking on a guest's arrival and departure."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.parkstart.const import DOMAIN

from .fake_portal import PortalState

PHONE = "device_tracker.guest_phone"
PHONE_2 = "device_tracker.guest_partner_phone"


async def _set_arrival(hass: HomeAssistant) -> None:
    hass.states.async_set(PHONE, "not_home")
    hass.states.async_set(PHONE_2, "not_home")
    await hass.services.async_call(
        DOMAIN,
        "set_guest",
        {
            "entity_id": "switch.parking_xx000x",
            "arrival_entities": [PHONE, PHONE_2],
            "leave_delay": 10,
        },
        blocking=True,
    )
    await hass.async_block_till_done()


async def test_arrival_and_departure(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    portal_state: PortalState,
) -> None:
    await _set_arrival(hass)
    assert hass.states.get("switch.parking_xx000x").attributes["arrival_entities"] == [
        PHONE,
        PHONE_2,
    ]

    hass.states.async_set(PHONE, "home")
    await hass.async_block_till_done()
    assert len(portal_state.starts) == 1
    assert hass.states.get("switch.parking_xx000x").state == "on"

    timers: list[tuple[timedelta, object]] = []

    def fake_call_later(_hass, delay, action):
        timers.append((delay, action))
        return lambda: timers.remove((delay, action))

    with patch("custom_components.parkstart.arrival.async_call_later", fake_call_later):
        hass.states.async_set(PHONE, "not_home")
        await hass.async_block_till_done()
        assert [delay for delay, _ in timers] == [timedelta(minutes=10)]
        # The page counts down to the stop.
        guests = entry.runtime_data.guests
        stop_at = guests.leave_stop_at("XX000X")
        assert stop_at is not None
        assert timedelta(minutes=9) < stop_at - dt_util.utcnow() <= timedelta(minutes=10)
        # Coming back within the delay keeps parking going.
        hass.states.async_set(PHONE, "home")
        await hass.async_block_till_done()
        assert timers == []
        assert len(portal_state.starts) == 1
        assert guests.leave_stop_at("XX000X") is None

        # The second phone arrives and the first leaves: still here.
        hass.states.async_set(PHONE_2, "home")
        hass.states.async_set(PHONE, "not_home")
        await hass.async_block_till_done()
        assert timers == []
        hass.states.async_set(PHONE_2, "not_home")
        await hass.async_block_till_done()
        _, stop = timers[0]
        await stop(None)
        await hass.async_block_till_done()
    assert len(portal_state.stops) == 1
    assert hass.states.get("switch.parking_xx000x").state == "off"
    assert guests.leave_stop_at("XX000X") is None


async def test_departure_leaves_other_parking_alone(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """Parking started by hand is not stopped when the guest's phone leaves."""
    hass.states.async_set(PHONE, "home")
    await _set_arrival(hass)  # sets the phone to not_home first
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.parking_xx000x"}, blocking=True
    )
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=16))
    await hass.async_block_till_done()
    hass.states.async_set(PHONE, "home")
    await hass.async_block_till_done()
    assert len(portal_state.starts) == 1  # already parked: no second start
    hass.states.async_set(PHONE, "not_home")
    await hass.async_block_till_done()
    assert entry.runtime_data.guests._leave_timers == {}
    assert entry.runtime_data.guests.leave_stop_at("XX000X") is None


async def test_restart_does_not_start_parking(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    await _set_arrival(hass)
    hass.states.async_set(PHONE, "unavailable")
    await hass.async_block_till_done()
    hass.states.async_set(PHONE, "home")
    await hass.async_block_till_done()
    assert portal_state.starts == []


async def test_stop_only_device(
    hass: HomeAssistant, entry: MockConfigEntry, portal_state: PortalState
) -> None:
    """A stop-only device (someone who doesn't always come by car) starts nothing,
    but leaving while parked stops the parking, however it started. The guest's
    other device still starts parking."""
    await _set_arrival(hass)
    await hass.services.async_call(
        DOMAIN,
        "set_guest",
        {"entity_id": "switch.parking_xx000x", "stop_only_entities": [PHONE]},
        blocking=True,
    )
    guests = entry.runtime_data.guests
    settings = guests.get("XX000X")
    assert settings.mode(PHONE) == "stop_only"
    assert settings.mode(PHONE_2) == "start_and_stop"
    assert settings.arrival_entities == (PHONE, PHONE_2)

    hass.states.async_set(PHONE, "home")
    await hass.async_block_till_done()
    assert portal_state.starts == []

    # Leaving while not parked does nothing.
    hass.states.async_set(PHONE, "not_home")
    await hass.async_block_till_done()
    assert guests._leave_timers == {}

    # Parked by hand, then the phone comes and goes: parking stops after the delay.
    hass.states.async_set(PHONE, "home")
    await hass.async_block_till_done()
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.parking_xx000x"}, blocking=True
    )
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=16))
    await hass.async_block_till_done()
    assert len(portal_state.starts) == 1

    timers: list[tuple[timedelta, object]] = []

    def fake_call_later(_hass, delay, action):
        timers.append((delay, action))
        return lambda: timers.remove((delay, action))

    with patch("custom_components.parkstart.arrival.async_call_later", fake_call_later):
        hass.states.async_set(PHONE, "not_home")
        await hass.async_block_till_done()
        assert [delay for delay, _ in timers] == [timedelta(minutes=10)]
        _, stop = timers[0]
        await stop(None)
        await hass.async_block_till_done()
    assert len(portal_state.stops) == 1
    assert hass.states.get("switch.parking_xx000x").state == "off"

    # The other phone still starts parking.
    hass.states.async_set(PHONE_2, "home")
    await hass.async_block_till_done()
    assert len(portal_state.starts) == 2

    # Dropping a device from the guest drops its mode too.
    await hass.services.async_call(
        DOMAIN,
        "set_guest",
        {"entity_id": "switch.parking_xx000x", "arrival_entities": [PHONE_2]},
        blocking=True,
    )
    assert guests.get("XX000X").arrival_modes == {}
