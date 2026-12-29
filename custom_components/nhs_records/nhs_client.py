"""Pure-HTTP client for NHS login and the NHS App web API.

It makes the same calls the NHS App website makes when you log in with your own account:
sign in, optional text message code, "trust this device", then the NHS App session. No browser
is involved. The only thing kept between logins is the "remember this device" cookie, which NHS
rotates on every trusted login, so the newest value must always be stored.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.parse
import uuid
from dataclasses import dataclass
from http.cookies import SimpleCookie
from typing import Any

import aiohttp
from yarl import URL

DEVICE_COOKIE = "remember_my_device"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
SCOPE = "openid profile email profile_extended gp_registration_details"
GP_SCOPE = "openid profile email nhs_app_credentials gp_registration_details profile_extended"
VTR = '["P5.Cp.Cd", "P5.Cp.Ck", "P5.Cm", "P9.Cp.Cd", "P9.Cp.Ck", "P9.Cm"]'
CLIENT_ID = "nhs-online"
GP_RETURN_STATE = "/patient/test-results/gp-ordered-test-results"
TIMEOUT = aiohttp.ClientTimeout(total=60)


class NhsError(Exception):
    """Something unexpected happened talking to NHS services."""


class NhsNeedsCode(NhsError):
    """NHS wants a text message code (the device is not, or no longer, trusted)."""


class NhsBadCredentials(NhsError):
    """The email or password was not accepted."""


class NhsBadCode(NhsError):
    """The text message code was not accepted."""


class NhsRateLimited(NhsError):
    """NHS login is limiting requests; wait about 15 minutes."""


class NhsAuthExpired(NhsError):
    """The NHS App session is no longer valid."""


@dataclass(frozen=True)
class Endpoints:
    login_api: str = "https://api.login.nhs.uk"
    auth: str = "https://auth.login.nhs.uk"
    app_api: str = "https://api.nhsapp.service.nhs.uk"
    app_web: str = "https://www.nhsapp.service.nhs.uk"
    secondary_care: str = "https://secondarycareadapterapi.nhsapp.service.nhs.uk"
    cookie_domain: str | None = "login.nhs.uk"


def challenge_for(verifier: str) -> str:
    """PKCE S256 code challenge (RFC 7636)."""
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def _pkce() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode()
    return verifier, challenge_for(verifier)


MESSAGE_PAGE = 50
MAX_MESSAGES = 1000  # a safety stop; the NHS App keeps far fewer than this


def next_message_index(index: int, page: dict[str, Any]) -> int | None:
    """Where the next page of messages starts, or None when there are no more. `index` is an offset."""
    got = len(page.get("messages") or [])
    return index + got if page.get("canLoadMore") and got else None


def _query(url: str) -> dict[str, str]:
    return dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))


class NhsClient:
    def __init__(self, session: aiohttp.ClientSession, endpoints: Endpoints | None = None) -> None:
        self._http = session
        self._e = endpoints or Endpoints()
        self._csrf = ""
        self._patient_id = ""
        self._access_token = ""
        self._login_sid = ""
        self._signin_sid = ""
        self._verifier = ""

    @property
    def http(self) -> aiohttp.ClientSession:
        return self._http

    async def close(self) -> None:
        await self._http.close()

    # ---- cookie helpers
    @property
    def device_cookie(self) -> str | None:
        for c in self._http.cookie_jar:
            if c.key == DEVICE_COOKIE:
                return c.value
        return None

    def _set_device_cookie(self, value: str) -> None:
        cookie: SimpleCookie = SimpleCookie()
        cookie[DEVICE_COOKIE] = value
        cookie[DEVICE_COOKIE]["path"] = "/"
        if self._e.cookie_domain:
            cookie[DEVICE_COOKIE]["domain"] = self._e.cookie_domain
        self._http.cookie_jar.update_cookies(cookie, URL(self._e.login_api))

    # ---- NHS login
    def _login_headers(self) -> dict[str, str]:
        return {"session_id": self._login_sid, "origin": "https://access.login.nhs.uk",
                "referer": "https://access.login.nhs.uk/", "content-type": "application/json",
                "user-agent": USER_AGENT}

    async def _post_login(self, path: str, body: dict[str, Any] | None = None) -> aiohttp.ClientResponse:
        async with self._http.post(f"{self._e.login_api}{path}", json=body, headers=self._login_headers(),
                                   timeout=TIMEOUT) as resp:
            await resp.read()
            self.check_rate_limit(resp)
            return resp

    @staticmethod
    def check_rate_limit(resp: aiohttp.ClientResponse) -> None:
        if resp.status == 429:
            raise NhsRateLimited("NHS login is limiting requests; wait about 15 minutes")

    @staticmethod
    def _session_id_from(set_cookie_headers: list[str]) -> str:
        """NHS login hands the journey's session id out in a JSON cookie. Older aiohttp releases drop
        that cookie (the JSON is not a valid cookie value), so read the raw header instead."""
        prefix = "nhs-authorization-cookie="
        for header in set_cookie_headers:
            if header.startswith(prefix):
                raw = header[len(prefix):].split(";", 1)[0]
                try:
                    return json.loads(raw)["session_id"]
                except ValueError:
                    return json.loads(urllib.parse.unquote(raw))["session_id"]
        raise NhsError("NHS login did not start a session")

    async def sign_in(self, journey_cookies: list[str], email: str, password: str,
                      device_cookie: str | None) -> dict[str, Any]:
        """Send the email and password for the login journey those cookies belong to. Returns the NHS's answer."""
        if device_cookie:
            self._set_device_cookie(device_cookie)
        self._login_sid = self._session_id_from(journey_cookies)
        async with self._http.post(f"{self._e.login_api}/login/user-sign-in", headers=self._login_headers(),
                                   json={"email": email, "password": password, "rmd_token": None},
                                   timeout=TIMEOUT) as resp:
            self.check_rate_limit(resp)
            if resp.status == 401:
                text = await resp.text()
                # NHS answers a wrong password with {"error": "Incorrect username or password."}. Any other
                # 401 (for example {"message": "Unauthorized"}) means the sign-in itself was rejected, which
                # must not be reported to the user as a wrong password.
                if "Incorrect username or password" in text:
                    raise NhsBadCredentials("email or password not accepted")
                raise NhsError(f"NHS login rejected the sign-in request (HTTP 401): {text[:120]}")
            resp.raise_for_status()
            body = await resp.json()
        self._signin_sid = body.get("session_id", self._login_sid)
        return body

    async def begin(self, email: str, password: str, device_cookie: str | None, *, send_code: bool = True) -> str:
        """Sign in. Returns "ok" (trusted device) or "needs_code" (text message sent).

        With send_code=False a needed code raises NhsNeedsCode *before* any text message is requested,
        so background refreshes never text the account owner.
        """
        if device_cookie:
            self._set_device_cookie(device_cookie)
        self._verifier, challenge = _pkce()
        params = {"scope": SCOPE, "client_id": CLIENT_ID, "code_challenge": challenge, "code_challenge_method": "S256",
                  "redirect_uri": f"{self._e.app_web}/auth-return", "state": "s", "response_type": "code", "vtr": VTR}
        async with self._http.get(f"{self._e.auth}/authorize", params=params, allow_redirects=False,
                                  headers={"user-agent": USER_AGENT}, timeout=TIMEOUT) as resp:
            await resp.read()
            cookies = resp.headers.getall("Set-Cookie", [])
        body = await self.sign_in(cookies, email, password, None)
        state = body.get("authentication_state")
        if state == "AUTHENTICATED":
            code = await self._follow_for_code(body["redirect_uri"])
            await self._open_app_session(code)
            return "ok"
        if state != "VERIFIED":
            raise NhsError(f"unexpected sign-in state {state!r}")
        if not send_code:
            raise NhsNeedsCode("NHS login needs a text message code")
        await self._post_login("/login/passkey", {"email": email})
        resp = await self._post_login("/login/trigger-otp", {"is_login": True, "otp_type": "mobile"})
        resp.raise_for_status()
        return "needs_code"

    async def submit_code(self, code: str) -> None:
        """Finish a login with the text message code and trust this device."""
        async with self._http.post(f"{self._e.login_api}/login/otp", headers=self._login_headers(), timeout=TIMEOUT,
                                   json={"client_id": CLIENT_ID, "session_id": self._signin_sid, "otp_code": code}) as resp:
            self.check_rate_limit(resp)
            if resp.status in (400, 401, 403, 422):
                raise NhsBadCode("code not accepted")
            resp.raise_for_status()
            id_token = (await resp.json())["id_token"]
        (await self._post_login("/login/remember-my-device", {"remember_my_device": "true"})).raise_for_status()
        # The authorize parameters must match the ones the login was started with.
        challenge = challenge_for(self._verifier)
        body = {"scope": SCOPE, "response_type": "code", "client_id": CLIENT_ID,
                "redirect_uri": f"{self._e.app_web}/auth-return", "session_id": self._signin_sid, "state": "s",
                "code_challenge": challenge, "code_challenge_method": "S256", "vtr": VTR}
        headers = {"authorization": id_token, "referer": "https://access.login.nhs.uk/",
                   "origin": "https://access.login.nhs.uk", "content-type": "application/json", "user-agent": USER_AGENT}
        async with self._http.post(f"{self._e.auth}/authcode", json=body, headers=headers, timeout=TIMEOUT) as resp:
            resp.raise_for_status()
            location = (await resp.json())["Location"]
        await self._open_app_session(_query(location)["code"])

    async def _follow_for_code(self, url: str, max_hops: int = 6) -> str:
        """Follow redirects by hand until the NHS App return URL, then read its ?code=."""
        for _ in range(max_hops):
            async with self._http.get(url, allow_redirects=False, headers={"user-agent": USER_AGENT},
                                      timeout=TIMEOUT) as resp:
                await resp.read()
                self.check_rate_limit(resp)
                if resp.status not in (301, 302, 303):
                    break
                url = urllib.parse.urljoin(url, resp.headers["Location"])
            parsed = urllib.parse.urlparse(url)
            if "code" in _query(url) and parsed.path.endswith(("auth-return", "on-demand-gp-return")):
                return _query(url)["code"]
        raise NhsError("NHS login did not return an authorisation code")

    # ---- NHS App
    def _app_headers(self, *, authed: bool = True, bearer: bool = False) -> dict[str, str]:
        h = {"accept": "application/json", "origin": self._e.app_web, "referer": f"{self._e.app_web}/",
             "nhso-request-id": str(uuid.uuid4()), "user-agent": USER_AGENT}
        if authed:
            h["x-csrf-token"], h["nhso-patient-id"] = self._csrf, self._patient_id
        if bearer:
            h["authorization"] = f"Bearer {self._access_token}"  # the messages and hospital services want this too
        return h

    async def _app(self, method: str, path: str, *, json_body: Any = None, params: dict | None = None,
                   authed: bool = True, bearer: bool = False, base: str | None = None, raw: bool = False) -> Any:
        async with self._http.request(method, f"{base or self._e.app_api}{path}", json=json_body, params=params,
                                      headers=self._app_headers(authed=authed, bearer=bearer), timeout=TIMEOUT) as resp:
            if resp.status in (401, 403):
                raise NhsAuthExpired(f"HTTP {resp.status} for {path}")
            if resp.status in (598, 599):
                raise NhsError(f"NHS App refused {path} (HTTP {resp.status})")
            resp.raise_for_status()
            return await resp.read() if raw else await resp.json()

    async def _open_app_session(self, code: str) -> None:
        data = await self._app("POST", "/v1/session", authed=False, json_body={
            "authCode": code, "codeVerifier": self._verifier, "redirectUrl": f"{self._e.app_web}/auth-return",
            "integrationReferrer": None, "referrerOrigin": None})
        self._csrf, self._patient_id = data["token"], data["patientSessionId"]
        self._access_token = data.get("accessToken") or ""
        await self._open_gp_session()

    async def _open_gp_session(self) -> None:
        """The GP record needs a second, silent login round trip (what the website does on first use)."""
        asserted = await self._app("POST", "/v1/patient/asserted-login-identity",
                                   json_body={"IntendedRelyingPartyUrl": "www.nhsapp.service.nhs.uk"})
        verifier, challenge = _pkce()
        return_url = f"{self._e.app_web}/on-demand-gp-return"
        params = {"scope": GP_SCOPE, "client_id": CLIENT_ID, "code_challenge": challenge, "code_challenge_method": "S256",
                  "redirect_uri": return_url, "state": GP_RETURN_STATE, "response_type": "code", "vtr": VTR,
                  "asserted_login_identity": asserted["token"], "prompt": "none"}
        code = await self._follow_for_code(f"{self._e.auth}/authorize?{urllib.parse.urlencode(params)}")
        data = await self._app("PUT", "/v1/session/gp-session-on-demand", json_body={
            "authCode": code, "codeVerifier": verifier, "redirectUrl": return_url,
            "integrationReferrer": None, "referrerOrigin": None})
        self._csrf, self._patient_id = data["token"], data["patientSessionId"]

    async def record(self) -> dict[str, Any]:
        return (await self._app("GET", "/v1/patient/my-record"))["response"]

    async def appointments(self) -> dict[str, Any]:
        """GP appointments (needs the GP session opened at login)."""
        return await self._app("GET", "/v1/patient/appointments")

    async def courses(self) -> dict[str, Any]:
        """Repeat prescription courses."""
        return await self._app("GET", "/v1/patient/courses")

    async def hospital(self) -> dict[str, Any]:
        """Hospital and specialist appointments, referrals and actions."""
        return await self._app("GET", "/v1/SecondaryCare/summary/", base=self._e.secondary_care)

    async def messages(self) -> dict[str, Any]:
        """All NHS App messages, with their full text, a page at a time. Read-only: never opens a message,
        so nothing is marked read."""
        messages: list[dict[str, Any]] = []
        index: int | None = 0
        while index is not None and index < MAX_MESSAGES:
            page = await self._app("GET", "/v2/api/users/me/messages", bearer=True,
                                   params={"index": str(index), "count": str(MESSAGE_PAGE), "isRemoved": "false"})
            messages += page.get("messages") or []
            index = next_message_index(index, page)
        return {"messages": messages}

    async def document_type(self, document_id: str, extension: str | None) -> str:
        """Open a document the way the website does; returns its real file type (letters report "doc")."""
        data = await self._app("POST", f"/v1/documents/{document_id}", json_body={"type": extension or "", "name": None})
        return (data.get("type") or extension or "").strip().lower()

    async def download_document(self, document_id: str, file_type: str, name: str) -> bytes:
        """The document's file contents (this is what the website's Download link fetches)."""
        return await self._app("POST", f"/v1/documents/{document_id}/download",
                               json_body={"type": file_type, "name": name}, raw=True)

    async def mark_message_read(self, message_id: str) -> None:
        """Mark one NHS App message as read (what opening it on the website does)."""
        headers = {**self._app_headers(bearer=True), "content-type": "application/json-patch+json"}
        async with self._http.patch(f"{self._e.app_api}/v1/api/users/me/messages/{message_id}", headers=headers,
                                    data=json.dumps([{"op": "add", "path": "/read", "value": True}]),
                                    timeout=TIMEOUT) as resp:
            if resp.status in (401, 403):
                raise NhsAuthExpired(f"HTTP {resp.status} marking a message read")
            resp.raise_for_status()

    async def test_result_detail(self, result_id: str) -> str:
        data = await self._app("GET", "/v1/patient/test-result", params={"testResultId": result_id})
        return data["response"]["testResult"]


def new_client() -> NhsClient:
    """A client with its own session and cookie jar (cookies must not leak between people).

    The caller owns the session and must await client.close().
    """
    return NhsClient(aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)))
