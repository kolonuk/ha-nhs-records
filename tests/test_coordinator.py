from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nhs_records.api import NhsAuthExpired
from custom_components.nhs_records.const import (
    CONF_STATE, CONF_EMAIL, CONF_INTERVAL_HOURS, CONF_PASSWORD, CONF_PERSON, CONF_SIDECAR_URL, DOMAIN,
)
from custom_components.nhs_records.coordinator import NhsCoordinator
from custom_components.nhs_records.login_client import SidecarUnavailable

OLD = {"cookies": [{"name": "old", "value": "1", "domain": ".nhsapp.service.nhs.uk"}], "origins": []}
NEW = {"cookies": [{"name": "new", "value": "2", "domain": ".nhsapp.service.nhs.uk"}], "origins": []}
RECORD = {"testResults": {"data": [{"id": "a1", "description": "TSH"}]}}


@pytest.fixture
def env(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="person.alex", title="Alex", data={
        CONF_PERSON: "person.alex", CONF_EMAIL: "a@x.y", CONF_PASSWORD: "pw",
        CONF_SIDECAR_URL: "http://nhs-login:8099", CONF_STATE: OLD})
    entry.add_to_hass(hass)
    with patch("custom_components.nhs_records.coordinator.NhsApi") as api_cls, \
         patch("custom_components.nhs_records.coordinator.SidecarLogin") as login_cls:
        api = MagicMock()
        api.record = AsyncMock(return_value=RECORD)
        api.appointments = AsyncMock(return_value={"upcomingAppointments": []})
        api.test_result_detail = AsyncMock(return_value="detail")
        api_cls.return_value = api
        login = login_cls.return_value
        login.start = AsyncMock()
        yield entry, api_cls, api, login


async def test_fresh_session_fetches_without_calling_sidecar(hass, env):
    entry, _, api, login = env
    data = await NhsCoordinator(hass, entry)._async_update_data()
    assert data["test_results"] == [{"id": "a1", "date": None, "description": "TSH", "detail": "detail"}]
    assert data["appointments"] == {"upcomingAppointments": []}
    login.start.assert_not_awaited()


async def test_expired_session_renews_once_persists_cookies_and_refetches(hass, env):
    entry, api_cls, api, login = env
    api.record.side_effect = [NhsAuthExpired(), RECORD]
    login.start.return_value = {"status": "ok", "state": NEW}
    data = await NhsCoordinator(hass, entry)._async_update_data()
    login.start.assert_awaited_once_with("a@x.y", "pw", OLD)
    assert entry.data[CONF_STATE] == NEW
    assert api_cls.call_args.args[1] == NEW  # second attempt used the renewed state
    assert data["test_results"][0]["id"] == "a1"


async def test_sms_required_triggers_reauth_and_notification(hass, env):
    entry, _, api, login = env
    api.record.side_effect = NhsAuthExpired()
    login.start.return_value = {"status": "needs_code", "loginId": "L1"}
    with pytest.raises(ConfigEntryAuthFailed):
        await NhsCoordinator(hass, entry)._async_update_data()
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications
    assert f"{DOMAIN}_{entry.entry_id}_code" in _async_get_or_create_notifications(hass)


async def test_rate_limited_fails_update_without_retry(hass, env):
    entry, _, api, login = env
    api.record.side_effect = NhsAuthExpired()
    login.start.return_value = {"status": "rate_limited", "message": "Wait up to 15 minutes"}
    with pytest.raises(UpdateFailed, match="15 minutes"):
        await NhsCoordinator(hass, entry)._async_update_data()
    assert login.start.await_count == 1


async def test_sidecar_down_fails_update(hass, env):
    entry, _, api, login = env
    api.record.side_effect = NhsAuthExpired()
    login.start.side_effect = SidecarUnavailable("down")
    with pytest.raises(UpdateFailed):
        await NhsCoordinator(hass, entry)._async_update_data()


async def test_still_expired_after_renewal_fails_not_loops(hass, env):
    entry, _, api, login = env
    api.record.side_effect = NhsAuthExpired()
    login.start.return_value = {"status": "ok", "state": NEW}
    with pytest.raises(UpdateFailed):
        await NhsCoordinator(hass, entry)._async_update_data()
    assert login.start.await_count == 1


async def test_appointment_error_does_not_lose_test_results(hass, env):
    entry, _, api, login = env
    api.appointments.side_effect = aiohttp.ClientError()
    data = await NhsCoordinator(hass, entry)._async_update_data()
    assert data["test_results"] and data["appointments"] == {}


async def test_interval_defaults_to_24h_and_follows_options(hass, env):
    entry, *_ = env
    assert NhsCoordinator(hass, entry).update_interval == timedelta(hours=24)
    hass.config_entries.async_update_entry(entry, options={CONF_INTERVAL_HOURS: 6})
    assert NhsCoordinator(hass, entry).update_interval == timedelta(hours=6)
