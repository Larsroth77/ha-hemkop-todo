"""Log in to Hemköp."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_NAME, CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import HemkopApi, HemkopAuthError, HemkopError, normalize_username
from .const import DOMAIN

PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
USER_SCHEMA = vol.Schema(
    {vol.Required(CONF_USERNAME): str, vol.Required(CONF_PASSWORD): PASSWORD}
)
REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD})


def login_error(err: HemkopError) -> str:
    """Translation key for a failed login."""
    if not isinstance(err, HemkopAuthError):
        return "cannot_connect"
    if "bruteforce" in err.code:
        return "too_many_attempts"
    if "badcredentials" in err.code or "personal.number" in err.code:
        return "invalid_auth"
    return "login_rejected"


class HemkopConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the login and make sure that there is a list."""

    VERSION = 1

    def __init__(self) -> None:
        """Set up the flow."""
        self._api: HemkopApi | None = None
        self._data: dict[str, str] = {}

    async def _login(self, username: str, password: str) -> dict[str, str]:
        api = HemkopApi(async_create_clientsession(self.hass), username, password)
        try:
            await api.login()
        except HemkopError as err:
            return {"base": login_error(err)}
        self._api = api
        return {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Log in."""
        errors: dict[str, str] = {}
        if user_input is not None:
            username = normalize_username(user_input[CONF_USERNAME])
            await self.async_set_unique_id(hashlib.sha256(username.encode()).hexdigest())
            self._abort_if_unique_id_configured()
            errors = await self._login(username, user_input[CONF_PASSWORD])
            if not errors and self._api:
                self._data = {
                    CONF_USERNAME: username,
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                }
                try:
                    if not await self._api.get_lists():
                        return await self.async_step_create_list()
                except HemkopError:
                    errors = {"base": "lists_unreadable"}
                else:
                    return self.async_create_entry(title="Hemköp", data=self._data)
        return self.async_show_form(
            step_id="user", data_schema=USER_SCHEMA, errors=errors
        )

    async def async_step_create_list(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The account has no list yet: create one."""
        errors: dict[str, str] = {}
        if user_input is not None and self._api:
            try:
                await self._api.create_list(user_input[CONF_NAME].strip())
            except HemkopError:
                errors = {"base": "cannot_connect"}
            else:
                return self.async_create_entry(title="Hemköp", data=self._data)
        return self.async_show_form(
            step_id="create_list",
            data_schema=vol.Schema(
                {vol.Required(CONF_NAME, default="Inköpslista"): str}
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """The saved password no longer works."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new password."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._login(
                entry.data[CONF_USERNAME], user_input[CONF_PASSWORD]
            )
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=REAUTH_SCHEMA, errors=errors
        )
