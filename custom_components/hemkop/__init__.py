"""Hemköp shopping lists in Home Assistant."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import HemkopApi, HemkopError
from .const import ATTR_NAME, DOMAIN, SERVICE_CREATE_LIST
from .coordinator import HemkopConfigEntry, HemkopCoordinator

PLATFORMS = [Platform.TODO]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the action that creates a list."""

    async def create_list(call: ServiceCall) -> None:
        entry = next(
            (
                entry
                for entry in hass.config_entries.async_entries(DOMAIN)
                if entry.state is ConfigEntryState.LOADED
            ),
            None,
        )
        if entry is None:
            raise ServiceValidationError("Log in to Hemköp first")
        try:
            await entry.runtime_data.api.create_list(call.data[ATTR_NAME])
        except HemkopError as err:
            raise HomeAssistantError(str(err)) from err
        await entry.runtime_data.async_refresh()

    hass.services.async_register(
        DOMAIN,
        SERVICE_CREATE_LIST,
        create_list,
        schema=vol.Schema(
            {
                vol.Required(ATTR_NAME): vol.All(
                    cv.string, vol.Strip, vol.Length(min=1, max=60)
                )
            }
        ),
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HemkopConfigEntry) -> bool:
    """Log in and start polling."""
    api = HemkopApi(
        # Own cookie jar: the login lives in cookies
        async_create_clientsession(hass),
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
    )
    coordinator = HemkopCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HemkopConfigEntry) -> bool:
    """Unload the lists."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
