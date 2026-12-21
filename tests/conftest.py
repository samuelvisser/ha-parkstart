"""Fixtures for the ParkStart tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

import aiohttp
import pytest
from aiohttp.test_utils import TestServer
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.parkstart import api
from custom_components.parkstart.api import ParkStartClient
from custom_components.parkstart.const import CONF_PORTAL_URL, DOMAIN

from .fake_portal import EMAIL, PASSWORD, PortalState, make_app


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from custom_components in every test."""


@pytest.fixture(autouse=True)
def clear_sign_outs() -> None:
    """Each test starts with no account signed out elsewhere."""
    api._SIGNED_OUT_AT.clear()


@pytest.fixture
def portal_state() -> PortalState:
    return PortalState()


@pytest.fixture
async def portal(portal_state: PortalState, socket_enabled: None) -> AsyncIterator[TestServer]:
    server = TestServer(make_app(portal_state))
    await server.start_server()
    yield server
    await server.close()


@pytest.fixture
async def client(portal: TestServer) -> AsyncIterator[ParkStartClient]:
    session = aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True))
    yield ParkStartClient(session, str(portal.make_url("/")), EMAIL, PASSWORD)
    await session.close()


@pytest.fixture
async def entry(hass: HomeAssistant, portal: TestServer) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Parking",
        data={
            CONF_PORTAL_URL: str(portal.make_url("")).rstrip("/"),
            CONF_EMAIL: EMAIL,
            CONF_PASSWORD: PASSWORD,
        },
        options={},
        unique_id="test",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
