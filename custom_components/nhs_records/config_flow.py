"""Config flow: pick a person, log in (with a one-time text message code), re-auth, options."""
from __future__ import annotations

import logging
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import (
    BooleanSelector, EntitySelector, EntitySelectorConfig, NumberSelector, NumberSelectorConfig, NumberSelectorMode,
    SelectSelector, SelectSelectorConfig, SelectSelectorMode,
    TextSelector, TextSelectorConfig, TextSelectorType,
)

from .const import (
    CONF_ACCURX, CONF_AI_ENTITY, CONF_AI_SCHEDULE, CONF_DEVICE, CONF_DRDOCTOR, CONF_EMAIL, CONF_EXTRA_ENTITIES, CONF_INTERVAL_HOURS, CONF_PASSWORD,
    CONF_PERSON, CONF_THIRD_PARTY, DEFAULT_INTERVAL_HOURS, DOMAIN, MAX_INTERVAL_HOURS, MIN_INTERVAL_HOURS,
    SCHEDULE_CHANGED, SCHEDULE_DAILY, SCHEDULE_OFF,
)
from .device import load_device, save_device
from .nhs_client import NhsBadCode, NhsBadCredentials, NhsClient, NhsError, NhsRateLimited, new_client

_LOGGER = logging.getLogger(__name__)
MAX_CODE_ATTEMPTS = 3


def reauth_data(stored: dict[str, Any], new_password: str | None) -> dict[str, Any]:
    """The details to sign in with again: the stored ones, with the password replaced only if a new one was typed."""
    data = dict(stored)
    if new_password and new_password.strip():
        data[CONF_PASSWORD] = new_password
    return data


class NhsRecordsConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._client: NhsClient | None = None
        self._code_attempts = 0
        self._reauth_entry: ConfigEntry | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        return NhsRecordsOptionsFlow()

    @callback
    def async_remove(self) -> None:
        if self._client:
            self.hass.async_create_task(self._client.close())

    async def _close(self) -> None:
        if self._client:
            await self._client.close()
            self._client = None

    async def _begin(self) -> tuple[ConfigFlowResult | None, str | None]:
        """Start a login. Returns (result_to_return, error_key)."""
        await self._close()
        self._client = new_client()
        try:
            status = await self._client.begin(
                self._data[CONF_EMAIL], self._data[CONF_PASSWORD], self._data.get(CONF_DEVICE))
        except NhsBadCredentials:
            _LOGGER.warning("NHS login said the email or password is incorrect")
            return None, "invalid_auth"
        except NhsRateLimited:
            await self._close()
            return self.async_abort(reason="rate_limited"), None
        except aiohttp.ClientError as err:
            _LOGGER.warning("Could not reach NHS services: %s", err)
            return None, "cannot_connect"
        except NhsError as err:
            _LOGGER.warning("NHS login did not accept the sign-in: %s", err)
            return None, "login_failed"
        if status == "needs_code":
            self._code_attempts = 0
            return await self.async_step_code(), None
        return await self._finish(), None

    async def _finish(self) -> ConfigFlowResult:
        assert self._client is not None
        self._data[CONF_DEVICE] = self._client.device_cookie
        await self._close()
        if self._reauth_entry:
            if self._data[CONF_DEVICE]:
                await save_device(self.hass, self._reauth_entry.entry_id, self._data[CONF_DEVICE])
            return self.async_update_reload_and_abort(self._reauth_entry, data_updates={
                CONF_DEVICE: self._data[CONF_DEVICE], CONF_PASSWORD: self._data[CONF_PASSWORD]})
        state = self.hass.states.get(self._data[CONF_PERSON])
        return self.async_create_entry(title=state.name if state else self._data[CONF_PERSON], data=self._data)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_PERSON])
            self._abort_if_unique_id_configured()
            self._data = {**user_input, CONF_EMAIL: user_input[CONF_EMAIL].strip()}
            result, error = await self._begin()
            if result is not None:
                return result
            errors["base"] = error or "cannot_connect"
        schema = vol.Schema({
            vol.Required(CONF_PERSON): EntitySelector(EntitySelectorConfig(domain="person")),
            vol.Required(CONF_EMAIL): TextSelector(TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")),
            vol.Required(CONF_PASSWORD): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")),
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_code(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None and self._client is not None:
            try:
                await self._client.submit_code(user_input["code"].strip())
            except NhsBadCode:
                self._code_attempts += 1
                if self._code_attempts >= MAX_CODE_ATTEMPTS:
                    await self._close()
                    return self.async_abort(reason="code_failed")
                errors["base"] = "invalid_code"
            except NhsRateLimited:
                await self._close()
                return self.async_abort(reason="rate_limited")
            except (aiohttp.ClientError, NhsError) as err:
                _LOGGER.warning("Could not complete NHS login: %s", err)
                errors["base"] = "cannot_connect"
            else:
                return await self._finish()
        # autocomplete="one-time-code" lets phones offer the code from the text message.
        schema = vol.Schema({vol.Required("code"): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT,
                                                                                    autocomplete="one-time-code"))})
        return self.async_show_form(step_id="code", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        self._reauth_entry = self._get_reauth_entry()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        assert self._reauth_entry is not None
        if user_input is not None:
            self._data = reauth_data(self._reauth_entry.data, user_input.get(CONF_PASSWORD))
            self._data[CONF_DEVICE] = await load_device(self.hass, self._reauth_entry)
            result, error = await self._begin()
            if result is not None:
                return result
            errors["base"] = error or "cannot_connect"
        schema = vol.Schema({vol.Optional(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password"))})
        return self.async_show_form(step_id="reauth_confirm", data_schema=schema, errors=errors,
                                    description_placeholders={"email": self._reauth_entry.data[CONF_EMAIL]})


class NhsRecordsOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            options = {CONF_INTERVAL_HOURS: int(user_input[CONF_INTERVAL_HOURS])}
            options[CONF_AI_SCHEDULE] = user_input[CONF_AI_SCHEDULE]
            if user_input.get(CONF_AI_ENTITY):
                options[CONF_AI_ENTITY] = user_input[CONF_AI_ENTITY]
            if user_input.get(CONF_EXTRA_ENTITIES):
                options[CONF_EXTRA_ENTITIES] = user_input[CONF_EXTRA_ENTITIES]
            options[CONF_THIRD_PARTY] = user_input[CONF_THIRD_PARTY]
            return self.async_create_entry(data=options)
        opts = self.config_entry.options
        schema = vol.Schema({
            vol.Required(CONF_INTERVAL_HOURS, default=opts.get(CONF_INTERVAL_HOURS, DEFAULT_INTERVAL_HOURS)): NumberSelector(
                NumberSelectorConfig(min=MIN_INTERVAL_HOURS, max=MAX_INTERVAL_HOURS, step=1, mode=NumberSelectorMode.BOX,
                                     unit_of_measurement="hours")),
            vol.Optional(CONF_AI_ENTITY, description={"suggested_value": opts.get(CONF_AI_ENTITY)}):
                EntitySelector(EntitySelectorConfig(domain="ai_task")),
            vol.Required(CONF_AI_SCHEDULE, default=opts.get(CONF_AI_SCHEDULE, SCHEDULE_CHANGED)): SelectSelector(
                SelectSelectorConfig(options=[SCHEDULE_CHANGED, SCHEDULE_DAILY, SCHEDULE_OFF], translation_key=CONF_AI_SCHEDULE,
                                     mode=SelectSelectorMode.DROPDOWN)),
            vol.Optional(CONF_EXTRA_ENTITIES, description={"suggested_value": opts.get(CONF_EXTRA_ENTITIES)}):
                EntitySelector(EntitySelectorConfig(domain="sensor", multiple=True)),
            vol.Required(CONF_THIRD_PARTY): section(vol.Schema({
                vol.Required(CONF_ACCURX, default=(opts.get(CONF_THIRD_PARTY) or {}).get(CONF_ACCURX, False)): BooleanSelector(),
                vol.Required(CONF_DRDOCTOR, default=(opts.get(CONF_THIRD_PARTY) or {}).get(CONF_DRDOCTOR, False)): BooleanSelector(),
            }), {"collapsed": False}),
        })
        return self.async_show_form(step_id="init", data_schema=schema)
