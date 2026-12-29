"""DrDoctor: the letters a hospital sends through my.drdoctor.co.uk, read with the person's own NHS login.

DrDoctor has no data service for its letter list, so the page itself is read. If the page no longer looks the
way it is expected to, that is an error, never "no letters".
"""
from __future__ import annotations

import re
import urllib.parse
from html.parser import HTMLParser
from typing import Any

from yarl import URL

from .nhs_client import TIMEOUT, USER_AGENT, NhsClient, NhsError, NhsNeedsCode, new_client

PORTAL = "https://my.drdoctor.co.uk"
LOGIN = "https://login.drdoctor.co.uk"
ID_PREFIX = "drdoctor-"
MAX_HOPS = 15
_TRUSTED_HOSTS = ("drdoctor.co.uk", "login.nhs.uk")
_LETTER_LINK = re.compile(r"^/letters/([0-9a-fA-F-]{36})\.pdf$")


class DrDoctorError(NhsError):
    """DrDoctor did not behave as expected."""


class _Page(HTMLParser):
    """Pulls the forms and the letter cards out of a DrDoctor page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: list[dict[str, Any]] = []
        self.letters: list[dict[str, Any]] = []
        self.title = ""
        self._card: dict[str, Any] = {}
        self._capture: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "form":
            self.forms.append({"action": a.get("action", ""), "fields": {}})
        elif tag == "input" and self.forms and a.get("name"):
            self.forms[-1]["fields"][a["name"]] = a.get("value", "")
        elif tag == "div" and "card__container" in a.get("class", "").split():
            self._card = {}
        elif tag == "time":
            self._card.setdefault("date", a.get("datetime"))
        elif tag == "img" and "card__logo" in a.get("class", "").split():
            self._card["hospital"] = a.get("alt", "").removesuffix(" logo").strip()
        elif tag == "a" and (m := _LETTER_LINK.match(a.get("href", ""))):
            self.letters.append({**self._card, "id": m.group(1)})
        elif tag in ("h3", "title"):
            self._capture = tag

    def handle_endtag(self, tag: str) -> None:
        if tag == self._capture:
            self._capture = None

    def handle_data(self, data: str) -> None:
        if self._capture == "title":
            self.title += data
        elif self._capture == "h3":
            self._card["kind"] = (self._card.get("kind", "") + data).strip()


def _parse(body: str) -> _Page:
    page = _Page()
    page.feed(body)
    page.close()
    return page


def parse_letters(body: str) -> list[dict[str, Any]]:
    """The letters on the page, newest first, in the same shape as the NHS documents list."""
    page = _parse(body)
    if not page.title.strip().startswith("Letters"):
        raise DrDoctorError("DrDoctor did not show the letters page")
    if len(page.letters) != len(set(re.findall(r"/letters/[^\"'\s<>]+\.pdf", body))) or (
            not page.letters and re.search(r"Letter received|View letter", body)):
        raise DrDoctorError("the DrDoctor letters page has changed, so its letters could not be read")
    out = []
    for letter in page.letters:
        if not letter.get("date"):
            raise DrDoctorError("the DrDoctor letters page has changed, so its letter dates could not be read")
        name = re.sub(r"^New\s+", "", letter.get("kind") or "Letter")
        out.append({"id": f"{ID_PREFIX}{letter['id']}", "date": letter["date"], "name": name[:1].upper() + name[1:],
                    "hospital": letter.get("hospital") or None, "extension": "pdf"})
    return sorted(out, key=lambda x: x["date"], reverse=True)


def _trusted(url: str) -> bool:
    parts = urllib.parse.urlparse(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and any(host == h or host.endswith(f".{h}") for h in _TRUSTED_HOSTS)


class DrDoctorClient:
    """Signs in to DrDoctor through NHS login. `nhs` must be a client of its own, not one already signed in."""

    def __init__(self, nhs: NhsClient) -> None:
        self._nhs = nhs
        self._letters_page = ""

    @property
    def device_cookie(self) -> str | None:
        return self._nhs.device_cookie

    async def close(self) -> None:
        await self._nhs.close()

    async def _walk(self, url: str) -> tuple[str, str, list[str]]:
        """Follow redirects, and the self-submitting forms sign-in uses, to the first real page or to the NHS
        sign-in page. Returns its address, its body and the cookies set on the way in."""
        data: dict[str, str] | None = None
        for _ in range(MAX_HOPS):
            if not _trusted(url):
                raise DrDoctorError("DrDoctor sign-in led to an unexpected website")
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
            hand_off = next((f for f in _parse(body).forms if {"code", "state"} <= set(f["fields"])), None)
            if not hand_off:
                return url, body, cookies
            url, data = urllib.parse.urljoin(url, hand_off["action"]), hand_off["fields"]
        raise DrDoctorError("DrDoctor sign-in did not finish")

    async def begin(self, email: str, password: str, device_cookie: str | None) -> None:
        """Sign in as a trusted device. Never asks for a text message code."""
        _, body, _ = await self._walk(f"{PORTAL}/letters")
        return_url = next((f["fields"]["ReturnUrl"] for f in _parse(body).forms if "ReturnUrl" in f["fields"]), None)
        if not return_url:
            raise DrDoctorError("the DrDoctor sign-in page has changed")
        _, _, cookies = await self._walk(
            f"{LOGIN}/NhsLogin/Challenge?returnUrl={urllib.parse.quote(return_url, safe='')}")
        answer = await self._nhs.sign_in(cookies, email, password, device_cookie)
        if answer.get("authentication_state") != "AUTHENTICATED":
            raise NhsNeedsCode("NHS login wants a text message code for DrDoctor")
        url, body, _ = await self._walk(answer["redirect_uri"])
        if not url.startswith(f"{PORTAL}/letters"):
            raise DrDoctorError("DrDoctor needs something from you first. Sign in once at my.drdoctor.co.uk with NHS "
                                "login, then try again")
        self._letters_page = body

    async def letters(self) -> list[dict[str, Any]]:
        return parse_letters(self._letters_page)

    async def download(self, letter_id: str) -> bytes:
        async with self._nhs.http.get(f"{PORTAL}/letters/{letter_id.removeprefix(ID_PREFIX)}.pdf", allow_redirects=False,
                                      headers={"user-agent": USER_AGENT}, timeout=TIMEOUT) as resp:
            data = await resp.read()
            if resp.status != 200 or not data.startswith(b"%PDF"):
                raise DrDoctorError(f"DrDoctor did not return the letter (HTTP {resp.status})")
            return data


def new_drdoctor_client() -> DrDoctorClient:
    return DrDoctorClient(new_client())
