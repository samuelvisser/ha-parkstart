"""Tests of calendar schedules and the next-visit switches."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from aiohttp.test_utils import TestServer
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.components.calendar.const import DATA_COMPONENT
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.parkstart.const import CONF_CALENDARS, CONF_PORTAL_URL, DOMAIN
from custom_components.parkstart.schedule import plate_candidates

from .fake_portal import EMAIL, PASSWORD, PortalState

START = datetime(2027, 1, 4, 10, 0)


class FakeCalendar(CalendarEntity):
    """A calendar with a visit every other Monday 10:00–15:00."""

    _attr_name = "Guest parking"

    def __init__(self, summary: str, description: str = "") -> None:
        self.summary = summary
        self.description = description

    @property
    def event(self) -> CalendarEvent | None:
        return None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        events = []
        first = dt_util.as_utc(START.replace(tzinfo=dt_util.get_default_time_zone()))
        for week in range(0, 20, 2):
            start = first + timedelta(weeks=week)
            end = start + timedelta(hours=5)
            if end > start_date and start < end_date:
                events.append(
                    CalendarEvent(
                        start=start,
                        end=end,
                        summary=self.summary,
                        description=self.description,
                        uid="series-1",
                        recurrence_id=start.strftime("%Y%m%dT%H%M%S"),
                        rrule="FREQ=WEEKLY;INTERVAL=2;BYDAY=MO",
                    )
                )
        return events


async def _visit_time(hass: HomeAssistant) -> None:
    """Let the schedule look at the calendars at the (frozen) current time.

    Firing the time-changed event would also fire the test server's own timers,
    so the schedule is refreshed directly, as its timer would.
    """
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await entry.runtime_data.schedule.async_refresh()
    await hass.async_block_till_done()


def test_plate_candidates() -> None:
    assert plate_candidates("Cleaner AB-123-C, back at 3") == ["AB123C"]
    assert plate_candidates("Visitor B") == []


async def _setup(hass: HomeAssistant, portal: TestServer, summary: str, description: str = ""):
    await async_setup_component(hass, "calendar", {})
    calendar = FakeCalendar(summary, description)
    await hass.data[DATA_COMPONENT].async_add_entities([calendar])
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Parking",
        data={
            CONF_PORTAL_URL: str(portal.make_url("")).rstrip("/"),
            CONF_EMAIL: EMAIL,
            CONF_PASSWORD: PASSWORD,
        },
        options={CONF_CALENDARS: [calendar.entity_id]},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
def before_first_visit(freezer: FrozenDateTimeFactory) -> FrozenDateTimeFactory:
    freezer.move_to(
        dt_util.as_utc(datetime(2027, 1, 3, 12, 0, tzinfo=dt_util.get_default_time_zone()))
    )
    return freezer


async def test_visit_starts_parking(
    hass: HomeAssistant,
    portal: TestServer,
    portal_state: PortalState,
    before_first_visit: FrozenDateTimeFactory,
) -> None:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    await _setup(hass, portal, "visitor a")
    switch = hass.states.get("switch.parking_xx000x_next_visit")
    assert switch is not None
    assert switch.state == "on"
    assert switch.attributes["start"].startswith("2027-01-04T09:00:00")
    # A saved guest's visit switch sits on that guest's device.
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    assert (
        registry.async_get("switch.parking_xx000x_next_visit").device_id
        == registry.async_get("switch.parking_xx000x").device_id
    )

    before_first_visit.move_to("2027-01-04T09:00:01+00:00")
    await _visit_time(hass)
    await hass.async_block_till_done()
    assert len(portal_state.starts) == 1
    body = portal_state.starts[0]
    assert body["lp"] == "XX000X"
    assert body["timeEnd"] == "2027-01-04T14:00:00.000Z"
    # The switch now shows the visit after this one.
    switch = hass.states.get("switch.parking_xx000x_next_visit")
    assert switch.attributes["start"].startswith("2027-01-18T09:00:00")
    guest = hass.states.get("switch.parking_xx000x")
    assert guest.state == "on"
    assert guest.attributes["started_by"] == "automatic"


async def test_skip_next_visit_only(
    hass: HomeAssistant,
    portal: TestServer,
    portal_state: PortalState,
    before_first_visit: FrozenDateTimeFactory,
) -> None:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    await _setup(hass, portal, "Visitor A")
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.parking_xx000x_next_visit"}, blocking=True
    )
    assert hass.states.get("switch.parking_xx000x_next_visit").state == "off"

    before_first_visit.move_to("2027-01-04T09:00:01+00:00")
    await _visit_time(hass)
    await hass.async_block_till_done()
    assert portal_state.starts == []
    # The following visit is on again by itself.
    assert hass.states.get("switch.parking_xx000x_next_visit").state == "on"

    before_first_visit.move_to("2027-01-18T09:00:01+00:00")
    await _visit_time(hass)
    await hass.async_block_till_done()
    assert len(portal_state.starts) == 1


async def test_plate_in_description(
    hass: HomeAssistant,
    portal: TestServer,
    portal_state: PortalState,
    before_first_visit: FrozenDateTimeFactory,
) -> None:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    await _setup(hass, portal, "Plumber", "Van AB-12-CD")
    before_first_visit.move_to("2027-01-04T09:00:01+00:00")
    await _visit_time(hass)
    await hass.async_block_till_done()
    assert portal_state.starts[0]["lp"] == "AB12CD"


async def test_unknown_guest_notifies(
    hass: HomeAssistant,
    portal: TestServer,
    portal_state: PortalState,
    before_first_visit: FrozenDateTimeFactory,
) -> None:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    events = []
    hass.bus.async_listen("parkstart_schedule_failed", events.append)
    await _setup(hass, portal, "Nobody")
    before_first_visit.move_to("2027-01-04T09:00:01+00:00")
    await _visit_time(hass)
    await hass.async_block_till_done()
    assert portal_state.starts == []
    assert len(events) == 1
    assert "Nobody" in events[0].data["reason"]
