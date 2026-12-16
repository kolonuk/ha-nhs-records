"""Plain-HTTP client for the NHS App API, driven by cookies from a browser login."""
from __future__ import annotations

import json
import urllib.parse
import uuid
from typing import Any

import aiohttp

from .const import API_BASE, API_COOKIE_DOMAIN, WEB_ORIGIN


class NhsAuthExpired(Exception):
    """The NHS App session is no longer valid (it idles out after 10 minutes)."""


class NhsApi:
    def __init__(self, session: aiohttp.ClientSession, state: dict) -> None:
        self._http = session
        api_cookies = [c for c in state["cookies"] if c["domain"].lstrip(".").endswith(API_COOKIE_DOMAIN)]
        # Only cookies for the NHS App domain go on the wire; login-domain cookies stay out.
        self._cookie_header = "; ".join(
            f"{c['name']}={c['value']}" for c in api_cookies if c["name"] != "nhso.session"
        )
        self._session_info = self._read_session_cookie(api_cookies)

    @staticmethod
    def _read_session_cookie(cookies: list[dict]) -> dict[str, Any]:
        for c in cookies:
            if c["name"] == "nhso.session":
                return json.loads(urllib.parse.unquote(c["value"]))
        raise NhsAuthExpired("no nhso.session cookie")

    async def _get(self, path: str, params: dict[str, str] | None = None) -> Any:
        headers = {
            "accept": "application/json",
            "origin": WEB_ORIGIN,
            "cookie": self._cookie_header,
            "x-csrf-token": self._session_info["csrfToken"],
            "nhso-patient-id": self._session_info["patientSessionId"],
            "nhso-request-id": str(uuid.uuid4()),
        }
        async with self._http.get(f"{API_BASE}{path}", headers=headers, params=params) as resp:
            if resp.status in (401, 403):
                raise NhsAuthExpired(f"HTTP {resp.status} for {path}")
            resp.raise_for_status()
            return await resp.json()

    async def record(self) -> dict[str, Any]:
        return (await self._get("/v1/patient/my-record"))["response"]

    async def test_result_detail(self, result_id: str) -> str:
        data = await self._get("/v1/patient/test-result", {"testResultId": result_id})
        return data["response"]["testResult"]

    async def appointments(self) -> dict[str, Any]:
        return await self._get("/v1/SecondaryCare/summary/")
