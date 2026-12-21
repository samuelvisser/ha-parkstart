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
    SelectSelectorMode,
    TemplateSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.util import slugify

from . import homekit
from .api import (
    ParkStartAuthError,
    ParkStartCaptchaError,
    ParkStartClient,
    ParkStartError,
    Permit,
    Plate,
)
from .const import (
    CONF_CALENDARS,
    CONF_DEFAULT_DURATION,
    CONF_DEFAULT_END,
    CONF_HOMEKIT_BRIDGE,
    CONF_LOOKAHEAD_DAYS,
    CONF_MAX_AUTOMATIC_HOURS,
    CONF_MAX_MANUAL_HOURS,
    CONF_NAME_TEMPLATE,
    CONF_PERMIT_TYPES,
    CONF_PORTAL,
    CONF_PORTAL_URL,
    CONF_SCAN_INTERVAL,
    CONF_SIGN_IN_PAUSE,
    CONF_START_DELAY,
    DEFAULT_DURATION_HOURS,
    DEFAULT_END_END_OF_DAY,
    DEFAULT_END_OPTIONS,
    DEFAULT_LOOKAHEAD_DAYS,
    DEFAULT_MAX_AUTOMATIC_HOURS,
    DEFAULT_MAX_MANUAL_HOURS,
    DEFAULT_NAME_TEMPLATE,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DEFAULT_SIGN_IN_PAUSE_MINUTES,
    DEFAULT_START_DELAY_SECONDS,
    DOMAIN,
    PERMIT_TYPE_GUEST,
    PERMIT_TYPES,
    PORTAL_URL_TEMPLATE,
)
from .coordinator import SUBSCRIPTION_SPAN, guess_permit_type
from .entity import guest_name

DEFAULT_TITLE = "Parking"


def product_label(permit: Permit) -> str:
    """How a parking product is named in the forms, such as
    "Bezoeker bewoner (Sector 1) · 1234"."""
    return f"{permit.title} · {permit.permit_id}"


def products_schema(
    permits: list[Permit], types: dict[str, str]
) -> tuple[vol.Schema, dict[str, str]]:
    """One guest/resident choice per parking product. Product names differ per
    municipality, so the field is named after the product itself. Returns the
    schema and which field belongs to which permit id."""
    fields: dict[Any, Any] = {}
    keys: dict[str, str] = {}
    for permit in permits:
        label = product_label(permit)
        keys[label] = str(permit.permit_id)
        fields[vol.Required(label, default=types.get(str(permit.permit_id), PERMIT_TYPE_GUEST))] = (
            SelectSelector(
                SelectSelectorConfig(
                    options=PERMIT_TYPES,
                    translation_key="permit_type",
                    mode=SelectSelectorMode.LIST,
                )
            )
        )
    return vol.Schema(fields), keys


def guessed_types(permits: list[Permit], long_running: set[int]) -> dict[str, str]:
    return {
        str(p.permit_id): guess_permit_type(p, p.permit_id in long_running) or PERMIT_TYPE_GUEST
        for p in permits
    }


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

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._permits: list[Permit] = []
        self._own: set[int] = set()

    async def _async_check(
        self, url: str, email: str, password: str
    ) -> tuple[list[Permit], set[int], dict[str, str]]:
        """Log in once and read the permits. Returns the permits, the ones that
        look like subscriptions (a session planned for over a month) and errors."""
        session = async_create_clientsession(self.hass, cookie_jar=CookieJar(unsafe=True))
        client = ParkStartClient(session, url, email, password)
        try:
            await client.async_login()
            permits = await client.async_get_permits()
            try:
                sessions = await client.async_get_sessions({p.customer_id for p in permits})
            except ParkStartError:
                sessions = []
        except ParkStartCaptchaError:
            return [], set(), {"base": "captcha"}
        except ParkStartAuthError:
            return [], set(), {"base": "invalid_auth"}
        except ParkStartError:
            return [], set(), {"base": "cannot_connect"}
        finally:
            await session.close()
        if not permits:
            return [], set(), {"base": "no_permits"}
        own = {s.permit_id for s in sessions if s.end - s.start > SUBSCRIPTION_SPAN}
        return permits, own, {}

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
                permits, own, errors = await self._async_check(
                    url, email, user_input[CONF_PASSWORD]
                )
                if not errors:
                    self._data = {
                        CONF_PORTAL_URL: url,
                        CONF_EMAIL: email,
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    }
                    self._permits = permits
                    self._own = own
                    return await self.async_step_products()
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

    async def async_step_products(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask what each parking product is: a guest permit or a resident permit."""
        schema, keys = products_schema(self._permits, guessed_types(self._permits, self._own))
        if user_input is not None:
            return self.async_create_entry(
                title=DEFAULT_TITLE,
                data=self._data,
                options={
                    CONF_PERMIT_TYPES: {keys[k]: v for k, v in user_input.items() if k in keys}
                },
            )
        return self.async_show_form(step_id="products", data_schema=schema)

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

    def __init__(self) -> None:
        self._options: dict[str, Any] = {}

    def _permits(self) -> list[Permit]:
        coordinator = getattr(self.config_entry, "runtime_data", None)
        data = getattr(coordinator, "data", None)
        return list(data.permits.values()) if data else []

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        bridges = homekit.bridges(self.hass)
        errors: dict[str, str] = {}
        if user_input is not None:
            name_template = (user_input.get(CONF_NAME_TEMPLATE) or "").strip()
            if name_template and not self._template_works(name_template):
                errors[CONF_NAME_TEMPLATE] = "invalid_template"
        if user_input is not None and not errors:
            self._options = {**self.config_entry.options, **user_input}
            for key in (CONF_HOMEKIT_BRIDGE, CONF_NAME_TEMPLATE):
                if not (user_input.get(key) or "").strip():
                    # Cleared (or no bridge to choose): back to off.
                    self._options.pop(key, None)
            if self._permits():
                return await self.async_step_products()
            return self.async_create_entry(data=self._options)
        options = {**self.config_entry.options, **(user_input or {})}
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
                vol.Optional(
                    CONF_CALENDARS, default=options.get(CONF_CALENDARS, [])
                ): EntitySelector(EntitySelectorConfig(domain="calendar", multiple=True)),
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
                vol.Required(
                    CONF_START_DELAY,
                    default=options.get(CONF_START_DELAY, DEFAULT_START_DELAY_SECONDS),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0,
                        max=300,
                        step=1,
                        unit_of_measurement="s",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_NAME_TEMPLATE,
                    description={
                        "suggested_value": options.get(CONF_NAME_TEMPLATE, DEFAULT_NAME_TEMPLATE)
                    },
                ): TemplateSelector(),
                vol.Required(
                    CONF_SIGN_IN_PAUSE,
                    default=options.get(CONF_SIGN_IN_PAUSE, DEFAULT_SIGN_IN_PAUSE_MINUTES),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=1,
                        max=240,
                        step=1,
                        unit_of_measurement="min",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
            }
        )
        if bridges:
            # Off by default: only shown once someone picks a bridge.
            schema = schema.extend(
                {
                    vol.Optional(
                        CONF_HOMEKIT_BRIDGE,
                        description={"suggested_value": options.get(CONF_HOMEKIT_BRIDGE)},
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=entry.entry_id, label=entry.title)
                                for entry in bridges
                            ],
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            )
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            errors=errors,
            # Braces in translations are placeholders, so the template example comes in here.
            description_placeholders={"template_example": "{{ name }}"},
        )

    def _template_works(self, template: str) -> bool:
        """Whether the name template makes a name for an example guest."""
        example = Plate(plate="XX000X", permit_id=0, label="Visitor")
        return bool(guest_name(self.hass, template, example, self.config_entry.title))

    async def async_step_products(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """What each parking product is: a guest permit or a resident permit."""
        permits = self._permits()
        current = {
            **guessed_types(permits, set()),
            **(self.config_entry.options.get(CONF_PERMIT_TYPES) or {}),
        }
        schema, keys = products_schema(permits, current)
        if user_input is not None:
            types = {keys[k]: v for k, v in user_input.items() if k in keys}
            return self.async_create_entry(data={**self._options, CONF_PERMIT_TYPES: types})
        return self.async_show_form(step_id="products", data_schema=schema)
