"""What the third-party services share: signing in to them through the person's own NHS login.

Each service has a client with `begin`, `messages` and `download`. `messages` gives items in one shape:
id, source, kind ("message" or "letter"), sender, date, title, text (what the message itself says) and files
(a list of id, name and extension, which are downloaded and read by the coordinator).
"""
from __future__ import annotations

import urllib.parse
from html.parser import HTMLParser
from typing import Any

from yarl import URL

from .nhs_client import TIMEOUT, USER_AGENT, NhsClient, NhsError, NhsNeedsCode

MAX_HOPS = 15


class PortalError(NhsError):
    """A third-party service did not behave as expected."""


class _Forms(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: list[dict[str, Any]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "form":
            self.forms.append({"action": a.get("action", ""), "fields": {}})
        elif tag == "input" and self.forms and a.get("name"):
            self.forms[-1]["fields"][a["name"]] = a.get("value", "")


def forms(body: str) -> list[dict[str, Any]]:
    parser = _Forms()
    parser.feed(body)
    parser.close()
    return parser.forms


class PortalClient:
    """Signs in to one service. `nhs` must be a client of its own, not one already signed in."""

    source = ""  # the name people see
    prefix = ""  # starts every id from this service
    website = ""  # where to sign in by hand
    host = ""  # sign-in may only go to this domain and NHS login
    landing = ""  # the page a finished sign-in ends on

    def __init__(self, nhs: NhsClient) -> None:
        self._nhs = nhs
        self._page = ""

    @property
    def device_cookie(self) -> str | None:
        return self._nhs.device_cookie

    async def close(self) -> None:
        await self._nhs.close()

    async def messages(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    async def download(self, file: dict[str, Any]) -> bytes:
        raise NotImplementedError

    async def _start(self) -> list[str]:
        """Open the service's NHS login link. Returns the cookies NHS login set for the journey."""
        raise NotImplementedError

    def trusted(self, url: str) -> bool:
        parts = urllib.parse.urlparse(url)
        name = parts.hostname or ""
        return parts.scheme == "https" and any(name == h or name.endswith(f".{h}") for h in (self.host, "login.nhs.uk"))

    async def _walk(self, url: str) -> tuple[str, str, list[str]]:
        """Follow redirects, and the self-submitting forms sign-in uses, to the first real page or to the NHS
        sign-in page. Returns its address, its body and the cookies set on the way in."""
        data: dict[str, str] | None = None
        for _ in range(MAX_HOPS):
            if not self.trusted(url):
                raise PortalError(f"{self.source} sign-in led to an unexpected website")
            async with self._nhs.http.request("POST" if data else "GET", URL(url, encoded=True), data=data,
                                              headers={"user-agent": USER_AGENT}, allow_redirects=False,
                                              timeout=TIMEOUT) as resp:
                body = await resp.text(errors="replace")
                self._nhs.check_rate_limit(resp)
                cookies = resp.headers.getall("Set-Cookie", [])
                location = resp.headers.get("Location")
                if not location:
                    resp.raise_for_status()
            data = None
            if location:
                url = urllib.parse.urljoin(url, location)
                if urllib.parse.urlparse(url).hostname == "access.login.nhs.uk":
                    return url, body, cookies
                continue
            hand_off = next((f for f in forms(body) if {"code", "state"} <= set(f["fields"])), None)
            if not hand_off:
                return url, body, cookies
            url, data = urllib.parse.urljoin(url, hand_off["action"]), hand_off["fields"]
        raise PortalError(f"{self.source} sign-in did not finish")

    async def begin(self, email: str, password: str, device_cookie: str | None) -> None:
        """Sign in as a trusted device. Never asks for a text message code."""
        cookies = await self._start()
        answer = await self._nhs.sign_in(cookies, email, password, device_cookie)
        if answer.get("authentication_state") != "AUTHENTICATED":
            raise NhsNeedsCode(f"NHS login wants a text message code for {self.source}")
        url, self._page, _ = await self._walk(answer["redirect_uri"])
        if not url.startswith(self.landing):
            raise PortalError(f"{self.source} needs something from you first. Sign in once at {self.website} with NHS "
                              "login, then try again")
