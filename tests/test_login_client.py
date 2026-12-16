import aiohttp
import pytest
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.nhs_records.login_client import SidecarLogin, SidecarUnavailable

URL = "http://nhs-login:8099"


def client(hass):
    return SidecarLogin(async_get_clientsession(hass), URL)


async def test_start_posts_credentials_and_returns_ok_with_cookies(hass, aioclient_mock):
    aioclient_mock.post(f"{URL}/login", json={"status": "ok", "state": {"cookies": []}})
    r = await client(hass).start("a@b.c", "pw", state={"cookies": []})
    assert r == {"status": "ok", "state": {"cookies": []}}
    assert aioclient_mock.mock_calls[0][2] == {"email": "a@b.c", "password": "pw", "state": {"cookies": []}}


@pytest.mark.parametrize("body", [
    {"status": "needs_code", "loginId": "L1"},
    {"status": "rate_limited", "message": "wait 15 minutes"},
    {"status": "bad_credentials"},
])
async def test_start_passes_through_each_status(hass, aioclient_mock, body):
    aioclient_mock.post(f"{URL}/login", json=body)
    assert await client(hass).start("a@b.c", "pw") == body


async def test_submit_code_posts_to_login_id(hass, aioclient_mock):
    aioclient_mock.post(f"{URL}/login/L1/code", json={"status": "bad_code"})
    assert await client(hass).submit_code("L1", "123456") == {"status": "bad_code"}
    assert aioclient_mock.mock_calls[0][2] == {"code": "123456"}


async def test_server_error_is_unavailable(hass, aioclient_mock):
    aioclient_mock.post(f"{URL}/login", status=500, json={"error": "login_failed"})
    with pytest.raises(SidecarUnavailable):
        await client(hass).start("a@b.c", "pw")


async def test_connection_error_is_unavailable(hass, aioclient_mock):
    aioclient_mock.post(f"{URL}/login", exc=aiohttp.ClientConnectionError())
    with pytest.raises(SidecarUnavailable):
        await client(hass).start("a@b.c", "pw")
