"""DrDoctor: the letters a hospital sends through my.drdoctor.co.uk, read with the person's own NHS login.

DrDoctor has no data service for its letter list, so the page itself is read. If the page no longer looks the
way it is expected to, that is an error, never "no letters".
"""
from __future__ import annotations

import re
import urllib.parse
from html.parser import HTMLParser
from typing import Any

from .nhs_client import TIMEOUT, USER_AGENT, new_client
from .portal import PortalClient, PortalError, forms

SITE = "https://my.drdoctor.co.uk"
LOGIN = "https://login.drdoctor.co.uk"
_LETTER_LINK = re.compile(r"^/letters/([0-9a-fA-F-]{36})\.pdf$")


class _Page(HTMLParser):
    """Pulls the letter cards out of the letters page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.letters: list[dict[str, Any]] = []
        self.title = ""
        self._card: dict[str, Any] = {}
        self._capture: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "div" and "card__container" in a.get("class", "").split():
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


def parse_letters(body: str) -> list[dict[str, Any]]:
    page = _Page()
    page.feed(body)
    page.close()
    if not page.title.strip().startswith("Letters"):
        raise PortalError("DrDoctor did not show the letters page")
    if len(page.letters) != len(set(re.findall(r"/letters/[^\"'\s<>]+\.pdf", body))) or (
            not page.letters and re.search(r"Letter received|View letter", body)):
        raise PortalError("the DrDoctor letters page has changed, so its letters could not be read")
    out = []
    for letter in page.letters:
        if not letter.get("date"):
            raise PortalError("the DrDoctor letters page has changed, so its letter dates could not be read")
        name = re.sub(r"^New\s+", "", letter.get("kind") or "Letter")
        uid = f"{DrDoctorClient.prefix}{letter['id']}"
        out.append({"id": uid, "source": DrDoctorClient.source, "kind": "letter", "sender": letter.get("hospital") or "Hospital",
                    "date": letter["date"], "title": name[:1].upper() + name[1:], "text": None,
                    "files": [{"id": uid, "name": None, "extension": "pdf"}]})
    return out


class DrDoctorClient(PortalClient):
    source = "DrDoctor"
    prefix = "drdoctor-"
    website = "my.drdoctor.co.uk"
    host = "drdoctor.co.uk"
    landing = f"{SITE}/letters"

    async def _start(self) -> list[str]:
        _, body, _ = await self._walk(f"{SITE}/letters")
        return_url = next((f["fields"]["ReturnUrl"] for f in forms(body) if "ReturnUrl" in f["fields"]), None)
        if not return_url:
            raise PortalError("the DrDoctor sign-in page has changed")
        _, _, cookies = await self._walk(f"{LOGIN}/NhsLogin/Challenge?returnUrl={urllib.parse.quote(return_url, safe='')}")
        return cookies

    async def messages(self) -> list[dict[str, Any]]:
        return parse_letters(self._page)

    async def download(self, file: dict[str, Any]) -> bytes:
        async with self._nhs.http.get(f"{SITE}/letters/{file['id'].removeprefix(self.prefix)}.pdf", allow_redirects=False,
                                      headers={"user-agent": USER_AGENT}, timeout=TIMEOUT) as resp:
            data = await resp.read()
            if resp.status != 200 or not data.startswith(b"%PDF"):
                raise PortalError(f"DrDoctor did not return the letter (HTTP {resp.status})")
            return data


def new_drdoctor_client() -> DrDoctorClient:
    return DrDoctorClient(new_client())
