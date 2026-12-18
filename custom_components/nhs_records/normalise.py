"""Turn NHS App responses into the small, flat shapes the sensors, calendar and panel use."""
from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any


def _date(value: Any) -> Any:
    return value.get("value") if isinstance(value, dict) else value


def _appointment(a: dict[str, Any]) -> dict[str, Any]:
    return {"id": a.get("id"), "start": a.get("startTime"), "end": a.get("endTime"), "title": a.get("type"),
            "session": a.get("sessionName"), "location": a.get("location")}


def appointments(raw: dict[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    raw = raw or {}
    return {"upcoming": [_appointment(a) for a in raw.get("upcomingAppointments") or []],
            "past": [_appointment(a) for a in raw.get("pastAppointments") or []]}


def courses(raw: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [{"id": c.get("id"), "name": c.get("name"), "details": c.get("details"),
             "last_issued": c.get("lastIssueDate"), "next_issue": c.get("nextIssueDate"),
             "last_requested": c.get("lastRequested"), "requestable": c.get("requestable")}
            for c in (raw or {}).get("courses") or []]


def _medication(m: dict[str, Any]) -> dict[str, Any]:
    items = m.get("lineItems") or []
    first = items[0] if items else {}
    return {"date": _date(m.get("date")), "name": first.get("text") or "Medicine",
            "details": [i.get("text") for i in first.get("lineItems") or [] if i.get("text")]}


def medications(raw: dict[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    raw = raw or {}
    return {"current": [_medication(m) for m in raw.get("currentRepeatMedications") or []],
            "acute": [_medication(m) for m in raw.get("acuteMedications") or []],
            "past": [_medication(m) for m in raw.get("discontinuedRepeatMedications") or []]}


def documents(raw: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [{"id": d.get("documentIdentifier"), "date": _date(d.get("effectiveDate")),
             "name": d.get("name") or d.get("term") or d.get("type") or "Document", "type": d.get("type"),
             "extension": d.get("extension"), "available": d.get("isAvailable")}
            for d in raw or []]


class _TextExtractor(HTMLParser):
    """Turns the small HTML fragments the NHS App returns for results into plain text."""

    _BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "table", "ul", "ol", "li"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0
        self._cell = 0
        self._href: str | None = None
        self._link_text = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("style", "script", "head"):
            self._skip += 1
        elif tag == "br" or tag in self._BLOCKS:
            self.parts.append("\n")
        elif tag == "tr":
            self._cell = 0
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(": " if self._cell == 1 else "  " if self._cell > 1 else "")
            self._cell += 1
        elif tag == "a":
            self._href = dict(attrs).get("href")
            self._link_text = ""

    def handle_endtag(self, tag: str) -> None:
        if tag in ("style", "script", "head"):
            self._skip = max(0, self._skip - 1)
        elif tag in self._BLOCKS:
            self.parts.append("\n")
        elif tag == "a" and self._href:
            if self._href not in self._link_text:
                self.parts.append(f" ({self._href})")
            self._href = None

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)
            if self._href:
                self._link_text += data


def html_to_text(raw: str | None) -> str:
    if not raw:
        return ""
    parser = _TextExtractor()
    parser.feed(raw)
    parser.close()
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in "".join(parser.parts).splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")
