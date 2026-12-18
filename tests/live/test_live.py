"""Live test against the real NHS services. Skipped unless credentials are provided.

Needs NHS_EMAIL, NHS_PASSWORD and NHS_DEVICE_COOKIE (the remember_my_device value from a
previous login). NHS rotates that cookie on every trusted login, so the new value is written to
the file named by NHS_DEVICE_FILE before anything else is checked.
"""
import os
from pathlib import Path

import aiohttp
import pytest

from custom_components.nhs_records.nhs_client import NhsClient

pytestmark = pytest.mark.skipif(
    not all(os.environ.get(k) for k in ("NHS_EMAIL", "NHS_PASSWORD", "NHS_DEVICE_COOKIE", "NHS_DEVICE_FILE")),
    reason="live NHS credentials not provided",
)


async def test_trusted_login_then_read_record_for_real():
    old = os.environ["NHS_DEVICE_COOKIE"]
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as http:
        client = NhsClient(http)
        status = await client.begin(os.environ["NHS_EMAIL"], os.environ["NHS_PASSWORD"], old, send_code=False)
        new = client.device_cookie
        if new:
            Path(os.environ["NHS_DEVICE_FILE"]).write_text(new)
        assert status == "ok"
        assert new and new != old, "NHS should have rotated the device cookie"

        record = await client.record()
        results = record["testResults"]["data"]
        assert isinstance(results, list) and results, "expected at least one test result"
        assert isinstance(await client.test_result_detail(results[0]["id"]), str)
        assert "upcomingAppointments" in await client.appointments()
        assert isinstance((await client.courses())["courses"], list)


async def test_wrong_password_is_reported_as_wrong_password_for_real():
    """Uses a made-up address, so no real account is touched and no text message is sent."""
    from custom_components.nhs_records.nhs_client import NhsBadCredentials

    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as http:
        with pytest.raises(NhsBadCredentials):
            await NhsClient(http).begin("nobody.at.all@example.invalid", "NotARealPassword1!", None, send_code=False)
