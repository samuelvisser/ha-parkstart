"""The automation blueprints that ship with the integration."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_mock_service

BLUEPRINTS = Path(__file__).parent.parent / "blueprints" / "automation" / "parkstart"


@pytest.fixture
def blueprints(hass: HomeAssistant) -> None:
    target = Path(hass.config.path("blueprints/automation/parkstart"))
    target.mkdir(parents=True, exist_ok=True)
    for path in BLUEPRINTS.glob("*.yaml"):
        shutil.copy(path, target / path.name)


async def _automation(hass: HomeAssistant, blueprint: str, inputs: dict[str, Any]) -> None:
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "alias": blueprint,
                "use_blueprint": {"path": f"parkstart/{blueprint}.yaml", "input": inputs},
            }
        },
    )
    await hass.async_block_till_done()


async def _settle() -> None:
    import asyncio

    for _ in range(20):
        await asyncio.sleep(0)


def _session(**extra: Any) -> dict[str, Any]:
    now = dt_util.utcnow()
    return {
        "config_entry_id": "x",
        "session_id": 7,
        "license_plate": "XX000X",
        "name": "Visitor A",
        "start": now.isoformat(),
        "end": now.isoformat(),
        "source": "home_assistant",
        "started_by": "manual",
        "guest": True,
        **extra,
    }


@pytest.mark.usefixtures("blueprints")
async def test_parking_notifications(hass: HomeAssistant) -> None:
    calls = async_mock_service(hass, "notify", "phone")
    await _automation(
        hass,
        "parking_notifications",
        {"notify_services": ["notify.phone"], "started_by": ["automatic"]},
    )
    hass.bus.async_fire("parkstart_session_started", _session(started_by="automatic"))
    hass.bus.async_fire("parkstart_session_started", _session(started_by="manual"))
    hass.bus.async_fire("parkstart_session_ended", _session(started_by="automatic", guest=False))
    await hass.async_block_till_done()
    assert len(calls) == 1
    assert calls[0].data["message"].startswith("Parking started for Visitor A (XX000X) until")


@pytest.mark.usefixtures("blueprints")
async def test_limit_alert_repeats_until_acknowledged(hass: HomeAssistant) -> None:
    from datetime import timedelta

    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    calls = async_mock_service(hass, "notify", "phone")
    acks = async_mock_service(hass, "parkstart", "acknowledge_limit_alert")
    await _automation(
        hass, "limit_alert", {"notify_services": ["notify.phone"], "repeat_minutes": 10}
    )
    # The run keeps waiting for the tap, so don't wait for it to finish.
    hass.bus.async_fire("parkstart_limit_reached", _session(limit_hours=24))
    await _settle()
    assert len(calls) == 1
    assert calls[0].data["data"]["push"]["interruption-level"] == "critical"
    assert "after 24.0 hours" in calls[0].data["message"]

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=11))
    await _settle()
    assert len(calls) == 2

    action = calls[0].data["data"]["actions"][0]["action"]
    hass.bus.async_fire("mobile_app_notification_action", {"action": action})
    await _settle()
    assert calls[-1].data["message"] == "clear_notification"
    assert [c.data for c in acks] == [{"session_id": 7, "config_entry_id": "x"}]
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=30))
    await _settle()
    assert len(calls) == 3

    # After a restart the integration fires the open alert again: it starts over.
    hass.bus.async_fire("parkstart_limit_alert_open", _session(limit_hours=24))
    await _settle()
    assert len(calls) == 4
    assert calls[-1].data["data"]["push"]["interruption-level"] == "critical"


@pytest.mark.usefixtures("blueprints")
async def test_long_parking_reminder(hass: HomeAssistant, freezer: Any) -> None:
    from datetime import timedelta

    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    calls = async_mock_service(hass, "notify", "phone")
    registry = er.async_get(hass)
    now = dt_util.utcnow().replace(second=0, microsecond=0)
    tick = now + timedelta(minutes=5 - now.minute % 5)
    start = tick - timedelta(hours=10, minutes=2)
    end = tick + timedelta(hours=2)
    for object_id, plate, guest, until in (
        ("parking_visitor_a", "XX000X", True, end),
        ("parking_own_car", "ZZ999Z", False, end + timedelta(days=300)),
    ):
        entity = registry.async_get_or_create(
            "switch", "parkstart", plate, suggested_object_id=object_id
        )
        hass.states.async_set(
            entity.entity_id,
            "on",
            {
                "friendly_name": object_id.replace("_", " ").capitalize(),
                "license_plate": plate,
                "session_start": start.isoformat(),
                "session_end": until.isoformat(),
                "guest_parking": guest,
            },
        )
    await _automation(
        hass,
        "long_parking_reminder",
        {"notify_services": ["notify.phone"], "after_hours": 10, "repeat_hours": 5},
    )
    freezer.move_to(tick)
    async_fire_time_changed(hass, tick)
    await hass.async_block_till_done()
    assert len(calls) == 1
    assert calls[0].data["message"].startswith("Parking visitor a (XX000X): 10 hours, until")

    # Not again on the next tick, but again five hours later.
    for later, expected in ((timedelta(minutes=5), 1), (timedelta(hours=5), 2)):
        freezer.move_to(tick + later)
        async_fire_time_changed(hass, tick + later)
        await hass.async_block_till_done()
        assert len(calls) == expected


@pytest.mark.usefixtures("blueprints")
async def test_long_parking_reminder_quiet_hours(hass: HomeAssistant, freezer: Any) -> None:
    from datetime import timedelta

    calls = async_mock_service(hass, "notify", "phone")
    # 03:00 local: inside quiet hours 01:00-07:00.
    local = dt_util.now().replace(hour=3, minute=0, second=0, microsecond=0)
    freezer.move_to(local)
    hass.states.async_set(
        "switch.parking_xx000x",
        "on",
        {
            "friendly_name": "Parking visitor a",
            "license_plate": "XX000X",
            "session_start": (local - timedelta(hours=10)).isoformat(),
            "session_end": (local + timedelta(hours=8)).isoformat(),
            "guest_parking": True,
        },
    )
    await _automation(
        hass,
        "long_parking_reminder",
        {
            "notify_services": ["notify.phone"],
            "use_quiet_hours": True,
            "quiet_start": "01:00:00",
            "quiet_end": "07:00:00",
        },
    )
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    async_fire_time_changed(hass, local)
    await hass.async_block_till_done()
    assert calls == []

    # At 07:00 the held reminder goes out.
    seven = local.replace(hour=7)
    freezer.move_to(seven)
    async_fire_time_changed(hass, seven)
    await hass.async_block_till_done()
    assert len(calls) == 1
    assert "14 hours" in calls[0].data["message"]


@pytest.mark.usefixtures("blueprints")
async def test_parking_notifications_in_dutch(hass: HomeAssistant) -> None:
    calls = async_mock_service(hass, "notify", "phone")
    await _automation(
        hass, "parking_notifications", {"notify_services": ["notify.phone"], "language": "nl"}
    )
    hass.bus.async_fire("parkstart_session_ended", _session())
    await hass.async_block_till_done()
    assert calls[0].data["title"] == "Parkeren"
    assert calls[0].data["message"] == "Parkeren voor Visitor A (XX000X) is gestopt."
