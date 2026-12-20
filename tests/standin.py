"""A stand-in for NhsClient used by the setup tests.

It does not copy the NHS website: it hands back data in the shape our own code already
expects, so the tests check our logic (what is saved, when, and in what order), never whether the
NHS still behaves the same. That is checked against the real service by tests/live.
"""
from __future__ import annotations

from typing import Any

from custom_components.nhs_records.nhs_client import NhsBadCode, NhsBadCredentials, NhsNeedsCode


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
        self.marked_read: list[str] = []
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

    async def appointments(self) -> dict[str, Any]:
        return {}

    async def hospital(self) -> dict[str, Any]:
        return {"attachments": self.attachments}

    async def messages(self) -> dict[str, Any]:
        return {"messages": []}

    async def courses(self) -> dict[str, Any]:
        return {}

    async def mark_message_read(self, message_id: str) -> None:
        self.marked_read.append(message_id)
