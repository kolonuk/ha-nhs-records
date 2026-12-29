"""A stand-in for NhsClient used by the setup tests.

It does not copy the NHS website: it hands back data in the shape our own code already
expects, so the tests check our logic (what is saved, when, and in what order), never whether the
NHS still behaves the same. That is checked against the real service by tests/live.
"""
from __future__ import annotations

from typing import Any

from custom_components.nhs_records.nhs_client import NhsBadCode, NhsBadCredentials, NhsNeedsCode

LETTER = {"id": "drdoctor-letter-1", "source": "DrDoctor", "kind": "letter", "sender": "Example Hospital", "date": "2026-02-03",
          "title": "Clinical letter", "text": None, "files": [{"id": "drdoctor-letter-1", "name": None, "extension": "pdf"}]}
TEXT = {"id": "accurx-1", "source": "Accurx", "kind": "message", "sender": "Example Practice", "date": "2026-02-04T09:00:00Z",
        "title": None, "text": "Please book a blood test", "files": []}


class StandInClient:
    def __init__(self, *, needs_code: bool = False, password: str = "secret", next_device: str = "cookie-2",
                 attachments: list[dict[str, Any]] | None = None) -> None:
        self.needs_code = needs_code
        self.password = password
        self.next_device = next_device
        self.attachments = attachments or []
        self.device_cookie: str | None = None
        self.logins: list[dict[str, Any]] = []
        self.codes_sent = 0
        self.results: dict[int, list[dict[str, Any]]] = {}
        self.results_access = True
        self.years_asked: list[int] = []
        self.details_asked: list[str] = []
        self.app_messages: list[dict[str, Any]] = []
        self.closed = False

    async def begin(self, email: str, password: str, device_cookie: str | None, *, send_code: bool = True) -> str:
        self.logins.append({"email": email, "password": password, "device": device_cookie, "send_code": send_code})
        self.device_cookie = device_cookie
        if password != self.password:
            raise NhsBadCredentials("email or password not accepted")
        if self.needs_code:
            if not send_code:
                raise NhsNeedsCode("needs a code")
            self.codes_sent += 1
            return "needs_code"
        self.device_cookie = self.next_device
        return "ok"

    async def submit_code(self, code: str) -> None:
        if code != "123456":
            raise NhsBadCode("code not accepted")
        self.device_cookie = self.next_device

    async def close(self) -> None:
        self.closed = True

    async def record(self) -> dict[str, Any]:
        return {}

    async def results_for_year(self, year: int) -> dict[str, Any]:
        self.years_asked.append(year)
        return {"hasAccess": self.results_access, "hasErrored": False, "data": self.results.get(year, [])}

    async def test_result_detail(self, result_id: str) -> str:
        self.details_asked.append(result_id)
        return f"<p>Detail of {result_id}</p>"

    async def appointments(self) -> dict[str, Any]:
        return {}

    async def hospital(self) -> dict[str, Any]:
        return {"attachments": self.attachments}

    async def messages(self) -> dict[str, Any]:
        return {"messages": self.app_messages}

    async def courses(self) -> dict[str, Any]:
        return {}



class StandInPortal:
    """The same idea for a third-party service. `error` is raised when signing in."""

    def __init__(self, listed: list[dict[str, Any]], error: Exception | None = None) -> None:
        self.listed = listed
        self.error = error
        self.device_cookie: str | None = None
        self.used: list[str | None] = []
        self.downloads: list[str] = []
        self.closed = False

    async def begin(self, email: str, password: str, device_cookie: str | None) -> None:
        self.used.append(device_cookie)
        self.device_cookie = f"{device_cookie}-portal"
        if self.error:
            raise self.error

    async def messages(self) -> list[dict[str, Any]]:
        return [dict(x) for x in self.listed]

    async def download(self, file: dict[str, Any]) -> bytes:
        self.downloads.append(file["id"])
        return b"The text of the letter"

    async def close(self) -> None:
        self.closed = True
