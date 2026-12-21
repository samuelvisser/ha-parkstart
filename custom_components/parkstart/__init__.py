"""The ParkStart integration: guest parking on ParkStart permit portals."""

from __future__ import annotations

from aiohttp import CookieJar
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .alerts import AlertManager
from .api import ParkStartClient
from .arrival import GuestManager
from .const import CONF_PORTAL_URL, DOMAIN
from .coordinator import ParkStartConfigEntry, ParkStartCoordinator
from .notifications import async_setup_notifications
from .panel import async_register_panel, async_remove_panel_if_unused
from .reminders import ReminderManager
from .schedule import ScheduleManager
from .services import async_setup_services

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.SWITCH]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions once, for every account."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ParkStartConfigEntry) -> bool:
    """Set up one ParkStart account."""
    session = async_create_clientsession(hass, cookie_jar=CookieJar(unsafe=True))
    client = ParkStartClient(
        session, entry.data[CONF_PORTAL_URL], entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD]
    )
    coordinator = ParkStartCoordinator(hass, entry, client)
    await coordinator.async_load_costs()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    schedule = ScheduleManager(hass, coordinator)
    await schedule.async_setup()
    coordinator.schedule = schedule
    entry.async_on_unload(schedule.async_unload)
    entry.async_on_unload(coordinator.async_shutdown_timers)

    guests = GuestManager(hass, coordinator)
    await guests.async_setup()
    coordinator.guests = guests
    entry.async_on_unload(guests.async_unload)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    # Start parking for calendar visits only once everything has loaded, so
    # the calendars are there and a visit under way is not missed.
    async def start_schedule(_hass: HomeAssistant) -> None:
        await schedule.async_refresh()

    entry.async_on_unload(async_at_started(hass, start_schedule))

    entry.async_on_unload(async_setup_notifications(hass, entry))
    alerts = AlertManager(hass, entry)
    await alerts.async_setup()
    entry.async_on_unload(alerts.async_unload)
    reminders = ReminderManager(hass, coordinator)
    await reminders.async_setup()
    coordinator.reminders = reminders
    entry.async_on_unload(reminders.async_unload)

    integration = await async_get_integration(hass, DOMAIN)
    await async_register_panel(hass, str(integration.version))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ParkStartConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ParkStartConfigEntry) -> bool:
    """Unload an account."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        async_remove_panel_if_unused(hass)
    return unloaded
