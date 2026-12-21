"""Config and options flows for ParkStart."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

import voluptuous as vol
from aiohttp import CookieJar
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
    TimeSelector,
)
from homeassistant.util import slugify

from .api import ParkStartAuthError, ParkStartCaptchaError, ParkStartClient, ParkStartError
from .const import (
    CONF_ALERT_REPEAT_MINUTES,
    CONF_CALENDARS,
    CONF_DEFAULT_DURATION,
    CONF_DEFAULT_END,
    CONF_GUEST_PERMITS,
    CONF_LOOKAHEAD_DAYS,
    CONF_MAX_AUTOMATIC_HOURS,
    CONF_MAX_MANUAL_HOURS,
    CONF_NOTIFY_EVENTS,
    CONF_NOTIFY_SERVICES,
    CONF_PORTAL,
    CONF_PORTAL_URL,
    CONF_REMIND_AFTER_HOURS,
    CONF_REMIND_QUIET_END,
    CONF_REMIND_QUIET_START,
    CONF_REMIND_REPEAT_HOURS,
    CONF_REMIND_SERVICES,
    CONF_SCAN_INTERVAL,
    DEFAULT_ALERT_REPEAT_MINUTES,
    DEFAULT_DURATION_HOURS,
    DEFAULT_END_END_OF_DAY,
    DEFAULT_END_OPTIONS,
    DEFAULT_LOOKAHEAD_DAYS,
    DEFAULT_MAX_AUTOMATIC_HOURS,
    DEFAULT_MAX_MANUAL_HOURS,
    DEFAULT_REMIND_AFTER_HOURS,
    DEFAULT_REMIND_REPEAT_HOURS,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    NOTIFY_EVENT_TYPES,
    PORTAL_URL_TEMPLATE,
)

DEFAULT_TITLE = "Parking"


def _hours(*, max_hours: float, minimum: float = 1) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum,
            max=max_hours,
            step=0.5,
            unit_of_measurement="h",
            mode=NumberSelectorMode.BOX,
        )
    )


def portal_url(value: str) -> str:
    """Turn what the user typed (a municipality or the portal's address) into a URL."""
    value = value.strip()
    if "://" in value or "." in value:
        parsed = urlparse(value if "://" in value else f"https://{value}")
        if parsed.scheme != "https" or not parsed.hostname:
            raise vol.Invalid("invalid_portal")
        return f"https://{parsed.hostname}"
    slug = slugify(value).replace("_", "")
    if not slug:
        raise vol.Invalid("invalid_portal")
    return PORTAL_URL_TEMPLATE.format(slug=slug)


class ParkStartConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a ParkStart account."""

    VERSION = 1

    async def _async_check(self, url: str, email: str, password: str) -> tuple[int, dict[str, str]]:
        """Log in once and count the permits. Returns (permits, errors)."""
        session = async_create_clientsession(self.hass, cookie_jar=CookieJar(unsafe=True))
        client = ParkStartClient(session, url, email, password)
        try:
            await client.async_login()
            permits = await client.async_get_permits()
        except ParkStartCaptchaError:
            return 0, {"base": "captcha"}
        except ParkStartAuthError:
            return 0, {"base": "invalid_auth"}
        except ParkStartError:
            return 0, {"base": "cannot_connect"}
        finally:
            await session.close()
        if not permits:
            return 0, {"base": "no_permits"}
        return len(permits), {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                url = portal_url(user_input[CONF_PORTAL])
            except vol.Invalid:
                errors[CONF_PORTAL] = "invalid_portal"
            else:
                email = user_input[CONF_EMAIL].strip()
                await self.async_set_unique_id(f"{urlparse(url).hostname}_{email.lower()}")
                self._abort_if_unique_id_configured()
                _, errors = await self._async_check(url, email, user_input[CONF_PASSWORD])
                if not errors:
                    return self.async_create_entry(
                        title=DEFAULT_TITLE,
                        data={
                            CONF_PORTAL_URL: url,
                            CONF_EMAIL: email,
                            CONF_PASSWORD: user_input[CONF_PASSWORD],
                        },
                    )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_PORTAL): TextSelector(),
                        vol.Required(CONF_EMAIL): TextSelector(
                            TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
                        ),
                        vol.Required(CONF_PASSWORD): TextSelector(
                            TextSelectorConfig(
                                type=TextSelectorType.PASSWORD,
                                autocomplete="current-password",
                            )
                        ),
                    }
                ),
                user_input,
            ),
            description_placeholders={"example_url": PORTAL_URL_TEMPLATE.format(slug="gouda")},
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            _, errors = await self._async_check(
                entry.data[CONF_PORTAL_URL], entry.data[CONF_EMAIL], user_input[CONF_PASSWORD]
            )
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    )
                }
            ),
            description_placeholders={"email": entry.data[CONF_EMAIL]},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: Any) -> ParkStartOptionsFlow:
        return ParkStartOptionsFlow()


class ParkStartOptionsFlow(OptionsFlow):
    """Change how parking starts and which calendars hold the schedules."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        notify_services = sorted(
            f"notify.{name}"
            for name in self.hass.services.async_services_for_domain("notify")
            if name not in ("send_message", "persistent_notification")
        )
        coordinator = getattr(self.config_entry, "runtime_data", None)
        data = getattr(coordinator, "data", None)
        permits = [
            SelectOptionDict(value=str(permit.permit_id), label=permit.title)
            for permit in (data.permits.values() if data else [])
        ]
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_DEFAULT_END,
                    default=options.get(CONF_DEFAULT_END, DEFAULT_END_END_OF_DAY),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=DEFAULT_END_OPTIONS, translation_key=CONF_DEFAULT_END
                    )
                ),
                vol.Required(
                    CONF_DEFAULT_DURATION,
                    default=options.get(CONF_DEFAULT_DURATION, DEFAULT_DURATION_HOURS),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0.5,
                        max=24,
                        step=0.5,
                        unit_of_measurement="h",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_MAX_MANUAL_HOURS,
                    default=options.get(CONF_MAX_MANUAL_HOURS, DEFAULT_MAX_MANUAL_HOURS),
                ): _hours(max_hours=24 * 31),
                vol.Required(
                    CONF_MAX_AUTOMATIC_HOURS,
                    default=options.get(CONF_MAX_AUTOMATIC_HOURS, DEFAULT_MAX_AUTOMATIC_HOURS),
                ): _hours(max_hours=24 * 31),
                vol.Required(
                    CONF_ALERT_REPEAT_MINUTES,
                    default=options.get(CONF_ALERT_REPEAT_MINUTES, DEFAULT_ALERT_REPEAT_MINUTES),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=1,
                        max=120,
                        step=1,
                        unit_of_measurement="min",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_GUEST_PERMITS, default=options.get(CONF_GUEST_PERMITS, [])
                ): SelectSelector(SelectSelectorConfig(options=permits, multiple=True)),
                vol.Optional(
                    CONF_CALENDARS, default=options.get(CONF_CALENDARS, [])
                ): EntitySelector(EntitySelectorConfig(domain="calendar", multiple=True)),
                vol.Optional(
                    CONF_NOTIFY_SERVICES, default=options.get(CONF_NOTIFY_SERVICES, [])
                ): SelectSelector(
                    SelectSelectorConfig(options=notify_services, multiple=True, custom_value=True)
                ),
                vol.Optional(
                    CONF_NOTIFY_EVENTS,
                    default=options.get(CONF_NOTIFY_EVENTS, NOTIFY_EVENT_TYPES),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=NOTIFY_EVENT_TYPES,
                        multiple=True,
                        translation_key=CONF_NOTIFY_EVENTS,
                    )
                ),
                vol.Required(
                    CONF_REMIND_AFTER_HOURS,
                    default=options.get(CONF_REMIND_AFTER_HOURS, DEFAULT_REMIND_AFTER_HOURS),
                ): _hours(max_hours=24 * 31, minimum=0),
                vol.Required(
                    CONF_REMIND_REPEAT_HOURS,
                    default=options.get(CONF_REMIND_REPEAT_HOURS, DEFAULT_REMIND_REPEAT_HOURS),
                ): _hours(max_hours=24 * 7, minimum=0),
                vol.Optional(
                    CONF_REMIND_SERVICES, default=options.get(CONF_REMIND_SERVICES, [])
                ): SelectSelector(
                    SelectSelectorConfig(options=notify_services, multiple=True, custom_value=True)
                ),
                vol.Optional(
                    CONF_REMIND_QUIET_START,
                    description={"suggested_value": options.get(CONF_REMIND_QUIET_START)},
                ): TimeSelector(),
                vol.Optional(
                    CONF_REMIND_QUIET_END,
                    description={"suggested_value": options.get(CONF_REMIND_QUIET_END)},
                ): TimeSelector(),
                vol.Required(
                    CONF_LOOKAHEAD_DAYS,
                    default=options.get(CONF_LOOKAHEAD_DAYS, DEFAULT_LOOKAHEAD_DAYS),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=7, max=365, step=1, unit_of_measurement="d", mode=NumberSelectorMode.BOX
                    )
                ),
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=1,
                        max=60,
                        step=1,
                        unit_of_measurement="min",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
