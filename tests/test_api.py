import re

import pytest
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.nhs_records.api import NhsApi, NhsAuthExpired

BASE = "https://api.nhsapp.service.nhs.uk"


async def test_record_sends_session_headers_and_returns_response(hass, aioclient_mock, state, my_record):
    aioclient_mock.get(f"{BASE}/v1/patient/my-record", json=my_record)
    rec = await NhsApi(async_get_clientsession(hass), state).record()

    assert [r["id"] for r in rec["testResults"]["data"]] == ["aaa1", "bbb2"]
    seen = aioclient_mock.mock_calls[0][3]
    assert seen["x-csrf-token"] == "CSRF-TOKEN"
    assert seen["nhso-patient-id"] == "PATIENT-SESSION-ID"
    assert seen["origin"] == "https://www.nhsapp.service.nhs.uk"
    assert re.fullmatch(r"[0-9a-f-]{36}", seen["nhso-request-id"])
    assert "NHSO-Session-Id=SESSID" in seen["cookie"]
    assert "remember_my_device" not in seen["cookie"]  # login-domain state never sent to the API


@pytest.mark.parametrize("status", [401, 403])
async def test_expired_session_raises_auth_expired(hass, aioclient_mock, state, status):
    aioclient_mock.get(f"{BASE}/v1/patient/my-record", status=status)
    with pytest.raises(NhsAuthExpired):
        await NhsApi(async_get_clientsession(hass), state).record()


async def test_test_result_detail_returns_text(hass, aioclient_mock, state):
    aioclient_mock.get(f"{BASE}/v1/patient/test-result",
                       json={"response": {"hasErrored": False, "testResult": "TSH 2.1 mU/L"}})
    assert await NhsApi(async_get_clientsession(hass), state).test_result_detail("aaa1") == "TSH 2.1 mU/L"
    assert "testResultId=aaa1" in str(aioclient_mock.mock_calls[0][1])


async def test_appointments_returns_summary(hass, aioclient_mock, state):
    aioclient_mock.get(f"{BASE}/v1/SecondaryCare/summary/", json={"upcomingAppointments": []})
    assert await NhsApi(async_get_clientsession(hass), state).appointments() == {"upcomingAppointments": []}
