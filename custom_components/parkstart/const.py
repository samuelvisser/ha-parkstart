"""Constants for the ParkStart integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final
from zoneinfo import ZoneInfo

DOMAIN: Final = "parkstart"

# Config entry data
CONF_PORTAL: Final = "portal"
CONF_PORTAL_URL: Final = "portal_url"

# Options
CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_DEFAULT_END: Final = "default_end"
CONF_DEFAULT_DURATION: Final = "default_duration"
CONF_CALENDARS: Final = "calendars"
CONF_LOOKAHEAD_DAYS: Final = "lookahead_days"
CONF_MAX_MANUAL_HOURS: Final = "max_manual_hours"
CONF_MAX_AUTOMATIC_HOURS: Final = "max_automatic_hours"
CONF_ALERT_REPEAT_MINUTES: Final = "alert_repeat_minutes"
CONF_NOTIFY_SERVICES: Final = "notify_services"
CONF_NOTIFY_EVENTS: Final = "notify_events"
CONF_GUEST_PERMITS: Final = "guest_permits"
CONF_REMIND_AFTER_HOURS: Final = "remind_after_hours"
CONF_REMIND_REPEAT_HOURS: Final = "remind_repeat_hours"
CONF_REMIND_SERVICES: Final = "remind_services"
CONF_REMIND_QUIET_START: Final = "remind_quiet_start"
CONF_REMIND_QUIET_END: Final = "remind_quiet_end"
NOTIFY_EVENT_TYPES: Final = ["started", "ended", "failed"]

DEFAULT_END_END_OF_DAY: Final = "end_of_day"
DEFAULT_END_DURATION: Final = "duration"
DEFAULT_END_OPTIONS: Final = [DEFAULT_END_END_OF_DAY, DEFAULT_END_DURATION]

DEFAULT_SCAN_INTERVAL_MINUTES: Final = 5
DEFAULT_DURATION_HOURS: Final = 4
DEFAULT_LOOKAHEAD_DAYS: Final = 60
DEFAULT_MAX_MANUAL_HOURS: Final = 24 * 7
DEFAULT_MAX_AUTOMATIC_HOURS: Final = 24
DEFAULT_ALERT_REPEAT_MINUTES: Final = 10
DEFAULT_REMIND_AFTER_HOURS: Final = 10
DEFAULT_REMIND_REPEAT_HOURS: Final = 5

# ParkStart portals live at https://parkstart-<municipality>.parkpermit.eu.
PORTAL_URL_TEMPLATE: Final = "https://parkstart-{slug}.parkpermit.eu"

# The portal reports times as naive local times of the Netherlands, whatever
# Home Assistant's own time zone is.
PORTAL_TIMEZONE: Final = ZoneInfo("Europe/Amsterdam")

# The schedule checks calendars this often, on top of reacting to their changes.
SCHEDULE_REFRESH_INTERVAL: Final = timedelta(minutes=15)

EVENT_SESSION_STARTED: Final = f"{DOMAIN}_session_started"
EVENT_SESSION_ENDED: Final = f"{DOMAIN}_session_ended"
EVENT_SCHEDULE_FAILED: Final = f"{DOMAIN}_schedule_failed"
EVENT_LIMIT_REACHED: Final = f"{DOMAIN}_limit_reached"
EVENT_LONG_PARKING: Final = f"{DOMAIN}_long_parking"

# How a session was started, for its time limit.
KIND_MANUAL: Final = "manual"
KIND_AUTOMATIC: Final = "automatic"

ATTR_LICENSE_PLATE: Final = "license_plate"
ATTR_NAME: Final = "name"
ATTR_END_TIME: Final = "end_time"
ATTR_DURATION: Final = "duration"
ATTR_CONFIG_ENTRY_ID: Final = "config_entry_id"
ATTR_PERMIT_ID: Final = "permit_id"
ATTR_ARRIVAL_ENTITIES: Final = "arrival_entities"
ATTR_LEAVE_DELAY: Final = "leave_delay"

SERVICE_START_PARKING: Final = "start_parking"
SERVICE_STOP_PARKING: Final = "stop_parking"
SERVICE_ADD_GUEST: Final = "add_guest"
SERVICE_REMOVE_GUEST: Final = "remove_guest"
SERVICE_SET_GUEST: Final = "set_guest"
