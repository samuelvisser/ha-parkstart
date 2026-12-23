"""Device triggers for parking events: started, ended, failed, limits and reminders."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components.device_automation import DEVICE_TRIGGER_BASE_SCHEMA
from homeassistant.components.homeassistant.triggers import event as event_trigger
from homeassistant.const import CONF_DEVICE_ID, CONF_DOMAIN, CONF_PLATFORM, CONF_TYPE
from homeassistant.core import CALLBACK_TYPE, HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.trigger import TriggerActionType, TriggerInfo
from homeassistant.helpers.typing import ConfigType

from .const import (
    DOMAIN,
    EVENT_LIMIT_REACHED,
    EVENT_SCHEDULE_FAILED,
    EVENT_SESSION_ENDED,
    EVENT_SESSION_STARTED,
    EVENT_START_FAILED,
)
from .entity import guest_of_device

TRIGGER_EVENTS = {
    "session_started": EVENT_SESSION_STARTED,
    "session_ended": EVENT_SESSION_ENDED,
    "start_failed": EVENT_START_FAILED,
    "schedule_failed": EVENT_SCHEDULE_FAILED,
    "limit_reached": EVENT_LIMIT_REACHED,
}

TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend(
    {vol.Required(CONF_TYPE): vol.In(TRIGGER_EVENTS)}
)


def _target(hass: HomeAssistant, device_id: str) -> tuple[str, str | None] | None:
    """The account a device belongs to, and the guest's plate for a guest's device
    (whose triggers fire for that guest only)."""
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        return None
    if guest := guest_of_device(hass, device):
        return guest
    entry_id = next(
        (
            ident
            for domain, ident in device.identifiers
            if domain == DOMAIN and hass.config_entries.async_get_entry(ident)
        ),
        None,
    )
    return (entry_id, None) if entry_id else None


async def async_get_triggers(hass: HomeAssistant, device_id: str) -> list[dict[str, str]]:
    if _target(hass, device_id) is None:
        return []
    return [
        {
            CONF_PLATFORM: "device",
            CONF_DOMAIN: DOMAIN,
            CONF_DEVICE_ID: device_id,
            CONF_TYPE: trigger_type,
        }
        for trigger_type in TRIGGER_EVENTS
    ]


def _event_data(hass: HomeAssistant, device_id: str) -> dict[str, str]:
    target = _target(hass, device_id)
    if target is None:
        return {"config_entry_id": ""}
    entry_id, plate = target
    return {"config_entry_id": entry_id} | ({"license_plate": plate} if plate else {})


async def async_attach_trigger(
    hass: HomeAssistant,
    config: ConfigType,
    action: TriggerActionType,
    trigger_info: TriggerInfo,
) -> CALLBACK_TYPE:
    event_config = event_trigger.TRIGGER_SCHEMA(
        {
            event_trigger.CONF_PLATFORM: "event",
            event_trigger.CONF_EVENT_TYPE: TRIGGER_EVENTS[config[CONF_TYPE]],
            event_trigger.CONF_EVENT_DATA: _event_data(hass, config[CONF_DEVICE_ID]),
        }
    )
    return await event_trigger.async_attach_trigger(
        hass, event_config, action, trigger_info, platform_type="device"
    )
