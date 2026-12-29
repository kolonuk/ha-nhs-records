"""Accurx: messages from GP practices and hospitals at accurx.nhs.uk, read with the person's own NHS login."""
from __future__ import annotations

import re
from typing import Any

from .nhs_client import TIMEOUT, USER_AGENT, new_client
from .normalise import html_to_text
from .portal import PortalClient, PortalError

SITE = "https://accurx.nhs.uk"
_ID = re.compile(r"^[\w.~=-]+$")  # ids go into addresses, so nothing that could change the path
_OWN = re.compile(r"triage|response|reply", re.IGNORECASE)  # what the person sent themselves
_HTML = re.compile(r"</?(?:p|div|br|a|span|table)\b", re.IGNORECASE)


def _safe(value: Any) -> str:
    if not isinstance(value, str) or not _ID.match(value):
        raise PortalError("Accurx has changed, so its messages could not be read")
    return value


def parse_conversation(conversation_id: str, raw: dict[str, Any]) -> list[dict[str, Any]]:
    """The messages the person was sent in one conversation. Each is wrapped in a part named after how it was sent
    (sms, patientEmail, nhsAppMessage and so on)."""
    if not isinstance(raw.get("messages"), list):
        raise PortalError("Accurx has changed, so its messages could not be read")
    out = []
    for m in raw["messages"]:
        kind = m.get("itemType") or ""
        if _OWN.search(kind):
            continue
        part = next((v for v in m.values() if isinstance(v, dict) and v.get("id") and v.get("createdAt")), None)
        if part is None:
            raise PortalError("Accurx has changed, so its messages could not be read")
        text = part.get("messageBody") or ""
        out.append({
            "id": f"{AccurxClient.prefix}{part['id']}", "source": AccurxClient.source, "kind": "message",
            "sender": raw.get("workspaceName") or "Accurx", "date": part["createdAt"], "title": None,
            "text": (html_to_text(text) if _HTML.search(text) else text) or f"Open {AccurxClient.website} to see this message.",
            "files": [{"id": f"{AccurxClient.prefix}{_safe(f['attachmentId'])}", "name": f.get("fileName") or "Attachment",
                       "extension": (f.get("fileName") or "").rpartition(".")[2], "conversation": conversation_id}
                      for f in part.get("attachments") or [] if not f.get("isDeleted")]})
    return out


class AccurxClient(PortalClient):
    source = "Accurx"
    prefix = "accurx-"
    website = "accurx.nhs.uk"
    host = "accurx.nhs.uk"
    landing = f"{SITE}/conversations"

    async def _start(self) -> list[str]:
        _, _, cookies = await self._walk(f"{SITE}/api/patient/openIdConnect/authenticate?returnPath=conversations")
        return cookies

    async def _json(self, path: str) -> dict[str, Any]:
        async with self._nhs.http.get(f"{SITE}/api/patient/{path}", allow_redirects=False, timeout=TIMEOUT,
                                      headers={"user-agent": USER_AGENT, "accept": "application/json"}) as resp:
            if resp.status != 200:
                raise PortalError(f"Accurx did not return the messages (HTTP {resp.status})")
            data = await resp.json()
        if not isinstance(data, dict):
            raise PortalError("Accurx has changed, so its messages could not be read")
        return data

    async def messages(self) -> list[dict[str, Any]]:
        conversations = (await self._json("conversations")).get("conversations")
        if not isinstance(conversations, list):
            raise PortalError("Accurx has changed, so its messages could not be read")
        out: list[dict[str, Any]] = []
        for c in conversations:
            conversation_id = _safe(c.get("conversationUrlId"))
            out += parse_conversation(conversation_id, await self._json(f"conversation/{conversation_id}"))
        return out

    async def download(self, file: dict[str, Any]) -> bytes:
        path = f"conversation/{file['conversation']}/document/{file['id'].removeprefix(self.prefix)}"
        async with self._nhs.http.get(f"{SITE}/api/patient/{path}", allow_redirects=False, timeout=TIMEOUT,
                                      params={"shouldSaveFile": "true", "shouldTriggerAnalytics": "false"},
                                      headers={"user-agent": USER_AGENT}) as resp:
            if resp.status != 200:
                raise PortalError(f"Accurx did not return the attachment (HTTP {resp.status})")
            return await resp.read()


def new_accurx_client() -> AccurxClient:
    return AccurxClient(new_client())
