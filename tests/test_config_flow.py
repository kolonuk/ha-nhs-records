from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nhs_records.const import (
    CONF_STATE, CONF_EMAIL, CONF_INTERVAL_HOURS, CONF_PASSWORD, CONF_PERSON, CONF_SIDECAR_URL, DOMAIN,
)
from custom_components.nhs_records.login_client import SidecarUnavailable

USER = {CONF_PERSON: "person.alex", CONF_EMAIL: "alex@example.com", CONF_PASSWORD: "pw",
        CONF_SIDECAR_URL: "http://nhs-login:8099"}
COOKIES = [{"name": "NHSO-Session-Id", "value": "x", "domain": ".nhsapp.service.nhs.uk"}]


@pytest.fixture
def sidecar():
    with patch("custom_components.nhs_records.config_flow.SidecarLogin") as cls, \
         patch("custom_components.nhs_records.async_setup_entry", return_value=True):
        inst = cls.return_value
        inst.start = AsyncMock()
        inst.submit_code = AsyncMock()
        yield inst


async def start_flow(hass, user=USER):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "user"
    return await hass.config_entries.flow.async_configure(r["flow_id"], user)


async def test_trusted_device_creates_entry_without_code_step(hass, sidecar):
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex"})
    sidecar.start.return_value = {"status": "ok", "state": COOKIES}
    r = await start_flow(hass)
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["title"] == "Alex"
    assert r["data"][CONF_STATE] == COOKIES
    assert r["data"][CONF_PERSON] == "person.alex"
    assert r["result"].unique_id == "person.alex"


async def test_code_step_then_creates_entry(hass, sidecar):
    sidecar.start.return_value = {"status": "needs_code", "loginId": "L1"}
    sidecar.submit_code.return_value = {"status": "ok", "state": COOKIES}
    r = await start_flow(hass)
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "code"
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"code": "123456"})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    sidecar.submit_code.assert_awaited_once_with("L1", "123456")


async def test_wrong_code_shows_error_then_aborts_after_three(hass, sidecar):
    sidecar.start.return_value = {"status": "needs_code", "loginId": "L1"}
    sidecar.submit_code.return_value = {"status": "bad_code"}
    r = await start_flow(hass)
    for _ in range(2):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"code": "000000"})
        assert r["type"] is FlowResultType.FORM and r["errors"] == {"base": "invalid_code"}
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"code": "000000"})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "code_failed"


async def test_wrong_password_shows_invalid_auth(hass, sidecar):
    sidecar.start.return_value = {"status": "bad_credentials"}
    r = await start_flow(hass)
    assert r["type"] is FlowResultType.FORM and r["errors"] == {"base": "invalid_auth"}


async def test_rate_limited_aborts_with_reason(hass, sidecar):
    sidecar.start.return_value = {"status": "rate_limited", "message": "wait"}
    r = await start_flow(hass)
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "rate_limited"


async def test_sidecar_down_shows_cannot_connect(hass, sidecar):
    sidecar.start.side_effect = SidecarUnavailable("down")
    r = await start_flow(hass)
    assert r["type"] is FlowResultType.FORM and r["errors"] == {"base": "cannot_connect"}


async def test_same_person_twice_aborts_two_people_ok(hass, sidecar):
    sidecar.start.return_value = {"status": "ok", "state": COOKIES}
    assert (await start_flow(hass))["type"] is FlowResultType.CREATE_ENTRY
    assert (await start_flow(hass))["type"] is FlowResultType.ABORT
    other = {**USER, CONF_PERSON: "person.sam", CONF_EMAIL: "sam@example.com"}
    assert (await start_flow(hass, other))["type"] is FlowResultType.CREATE_ENTRY


async def test_reauth_with_code_updates_cookies(hass, sidecar):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="person.alex", data={**USER, CONF_STATE: {}})
    entry.add_to_hass(hass)
    sidecar.start.return_value = {"status": "needs_code", "loginId": "L9"}
    sidecar.submit_code.return_value = {"status": "ok", "state": COOKIES}
    r = await entry.start_reauth_flow(hass)
    assert r["step_id"] == "reauth_confirm"
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {})
    assert r["step_id"] == "code"
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"code": "654321"})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "reauth_successful"
    assert entry.data[CONF_STATE] == COOKIES


async def test_options_flow_stores_interval(hass, sidecar):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="person.alex", data={**USER, CONF_STATE: {}})
    entry.add_to_hass(hass)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {CONF_INTERVAL_HOURS: 6})
    assert r["type"] is FlowResultType.CREATE_ENTRY and entry.options[CONF_INTERVAL_HOURS] == 6
