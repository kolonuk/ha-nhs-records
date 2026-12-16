"""Client for the headless-browser login sidecar."""
from __future__ import annotations

import asyncio
from typing import Any, TypedDict

import aiohttp

# A login drives a real browser (WAF settle, typing, redirects); allow generous time.
LOGIN_TIMEOUT = aiohttp.ClientTimeout(total=180)


class LoginResult(TypedDict, total=False):
    status: str  # ok | needs_code | rate_limited | bad_credentials | bad_code
    state: dict
    loginId: str
    message: str


class SidecarUnavailable(Exception):
    """The sidecar could not be reached or failed while logging in."""


class SidecarLogin:
    def __init__(self, session: aiohttp.ClientSession, base_url: str) -> None:
        self._http = session
        self._base = base_url.rstrip("/")

    async def _post(self, path: str, body: dict[str, Any]) -> LoginResult:
        try:
            async with self._http.post(f"{self._base}{path}", json=body, timeout=LOGIN_TIMEOUT) as resp:
                if resp.status >= 500:
                    raise SidecarUnavailable(f"sidecar returned HTTP {resp.status}")
                resp.raise_for_status()
                return await resp.json()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SidecarUnavailable(str(err)) from err

    async def start(self, email: str, password: str, state: dict | None = None) -> LoginResult:
        body: dict[str, Any] = {"email": email, "password": password}
        if state:
            body["state"] = state
        return await self._post("/login", body)

    async def submit_code(self, login_id: str, code: str) -> LoginResult:
        return await self._post(f"/login/{login_id}/code", {"code": code})
