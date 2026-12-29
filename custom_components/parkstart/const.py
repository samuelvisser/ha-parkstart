"""Constants for the ParkStart integration."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Final
from zoneinfo import ZoneInfo

DOMAIN: Final = "parkstart"

# The integration's own version, from its manifest: the one place it is kept. Devices
# report it as their software version, which HomeKit shows as the firmware.
VERSION: Final[str] = json.loads((Path(__file__).parent / "manifest.json").read_text())["version"]

# Config entry data
CONF_PORTAL: Final = "portal"
CONF_PORTAL_URL: Final = "portal_url"

# Options
CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_SIGN_IN_PAUSE: Final = "sign_in_pause"
CONF_START_DELAY: Final = "start_delay"
# Optional: the HomeKit bridge the ParkStart page can put guest switches on.
CONF_HOMEKIT_BRIDGE: Final = "homekit_bridge"
# Optional: a template for the full name of each guest's switch (and so its
# name in HomeKit, Google Home and voice assistants). See GUEST_NAME_VARIABLES.
CONF_NAME_TEMPLATE: Final = "name_template"
# Shown in the empty field as a starting point; an empty template names guests the same way.
DEFAULT_NAME_TEMPLATE: Final = "{{ account }} {{ name }}"
CONF_DEFAULT_END: Final = "default_end"
CONF_DEFAULT_DURATION: Final = "default_duration"
CONF_CALENDARS: Final = "calendars"
CONF_LOOKAHEAD_DAYS: Final = "lookahead_days"
CONF_MAX_MANUAL_HOURS: Final = "max_manual_hours"
CONF_MAX_AUTOMATIC_HOURS: Final = "max_automatic_hours"
CONF_PERMIT_TYPES: Final = "permit_types"
# What a parking product is for. Guest permits get notifications, reminders and
# time limits; resident permits (a resident's own car) never do.
PERMIT_TYPE_GUEST: Final = "guest"
PERMIT_TYPE_RESIDENT: Final = "resident"
PERMIT_TYPES: Final = [PERMIT_TYPE_GUEST, PERMIT_TYPE_RESIDENT]

DEFAULT_END_END_OF_DAY: Final = "end_of_day"
DEFAULT_END_DURATION: Final = "duration"
DEFAULT_END_OPTIONS: Final = [DEFAULT_END_END_OF_DAY, DEFAULT_END_DURATION]

DEFAULT_SCAN_INTERVAL_MINUTES: Final = 5
# A login signs out every other browser on the account. After someone else logs
# in, updates wait this long before logging in again (actions don't wait).
DEFAULT_SIGN_IN_PAUSE_MINUTES: Final = 15
# A guest switch waits this long before it really starts (paid) parking, so a
# switch turned on by mistake can be turned off again at no cost.
DEFAULT_START_DELAY_SECONDS: Final = 15
DEFAULT_DURATION_HOURS: Final = 4
DEFAULT_LOOKAHEAD_DAYS: Final = 60
DEFAULT_MAX_MANUAL_HOURS: Final = 24 * 7
DEFAULT_MAX_AUTOMATIC_HOURS: Final = 24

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
# A limit alert nobody acknowledged yet, fired again after a restart.
EVENT_LIMIT_ALERT_OPEN: Final = f"{DOMAIN}_limit_alert_open"
EVENT_START_FAILED: Final = f"{DOMAIN}_start_failed"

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
ATTR_STOP_ONLY_ENTITIES: Final = "stop_only_entities"

SERVICE_START_PARKING: Final = "start_parking"
SERVICE_STOP_PARKING: Final = "stop_parking"
SERVICE_ADD_GUEST: Final = "add_guest"
SERVICE_REMOVE_GUEST: Final = "remove_guest"
SERVICE_SET_GUEST: Final = "set_guest"
SERVICE_GET_HISTORY: Final = "get_history"
SERVICE_ACKNOWLEDGE_LIMIT_ALERT: Final = "acknowledge_limit_alert"
