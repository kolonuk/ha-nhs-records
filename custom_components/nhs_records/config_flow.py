"""Config flow: pick a person, log in (with a one-time SMS code), re-auth, options."""
from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow, OptionsFlowWithReload
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import EntitySelector, EntitySelectorConfig

from .const import (
    CONF_STATE, CONF_EMAIL, CONF_INTERVAL_HOURS, CONF_PASSWORD, CONF_PERSON, CONF_SIDECAR_URL,
    DEFAULT_INTERVAL_HOURS, DEFAULT_SIDECAR_URL, DOMAIN, MAX_INTERVAL_HOURS, MIN_INTERVAL_HOURS,
)
from .login_client import SidecarLogin, SidecarUnavailable

MAX_CODE_ATTEMPTS = 3


class NhsRecordsConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._login_id: str | None = None
        self._code_attempts = 0
        self._reauth_entry: ConfigEntry | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return NhsRecordsOptionsFlow()

    def _client(self) -> SidecarLogin:
        return SidecarLogin(async_get_clientsession(self.hass), self._data[CONF_SIDECAR_URL])

    async def _begin_login(self, state: dict | None = None) -> tuple[ConfigFlowResult | None, str | None]:
        """Run the first login step. Returns (result_to_return, error_key)."""
        try:
            res = await self._client().start(self._data[CONF_EMAIL], self._data[CONF_PASSWORD], state)
        except SidecarUnavailable:
            return None, "cannot_connect"
        status = res["status"]
        if status == "rate_limited":
            return self.async_abort(reason="rate_limited"), None
        if status == "bad_credentials":
            return None, "invalid_auth"
        if status == "needs_code":
            self._login_id = res["loginId"]
            self._code_attempts = 0
            return await self.async_step_code(), None
        return await self._finish(res["state"]), None

    async def _finish(self, state: dict) -> ConfigFlowResult:
        self._data[CONF_STATE] = state
        if self._reauth_entry:
            return self.async_update_reload_and_abort(
                self._reauth_entry, data_updates={CONF_STATE: state}
            )
        state = self.hass.states.get(self._data[CONF_PERSON])
        title = state.name if state else self._data[CONF_PERSON]
        return self.async_create_entry(title=title, data=self._data)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_PERSON])
            self._abort_if_unique_id_configured()
            self._data = dict(user_input)
            result, error = await self._begin_login()
            if result is not None:
                return result
            errors["base"] = error or "cannot_connect"
        schema = vol.Schema({
            vol.Required(CONF_PERSON): EntitySelector(EntitySelectorConfig(domain="person")),
            vol.Required(CONF_EMAIL): str,
            vol.Required(CONF_PASSWORD): str,
            vol.Required(CONF_SIDECAR_URL, default=DEFAULT_SIDECAR_URL): str,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_code(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                res = await self._client().submit_code(self._login_id, user_input["code"])
            except SidecarUnavailable:
                errors["base"] = "cannot_connect"
            else:
                if res["status"] == "ok":
                    return await self._finish(res["state"])
                if res["status"] == "rate_limited":
                    return self.async_abort(reason="rate_limited")
                self._code_attempts += 1
                if self._code_attempts >= MAX_CODE_ATTEMPTS:
                    return self.async_abort(reason="code_failed")
                errors["base"] = "invalid_code"
        return self.async_show_form(
            step_id="code", data_schema=vol.Schema({vol.Required("code"): str}), errors=errors
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        self._reauth_entry = self._get_reauth_entry()
        self._data = dict(self._reauth_entry.data)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            result, error = await self._begin_login(self._data.get(CONF_STATE))
            if result is not None:
                return result
            errors["base"] = error or "cannot_connect"
        return self.async_show_form(step_id="reauth_confirm", errors=errors)


class NhsRecordsOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(CONF_INTERVAL_HOURS, DEFAULT_INTERVAL_HOURS)
        schema = vol.Schema({
            vol.Required(CONF_INTERVAL_HOURS, default=current): vol.All(
                vol.Coerce(int), vol.Range(min=MIN_INTERVAL_HOURS, max=MAX_INTERVAL_HOURS)
            )
        })
        return self.async_show_form(step_id="init", data_schema=schema)
