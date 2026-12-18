"""Turn NHS App responses into the small, flat shapes the sensors, calendar and panel use."""
from __future__ import annotations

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
             "name": d.get("name") or d.get("term") or "Document", "type": d.get("type"),
             "extension": d.get("extension"), "available": d.get("isAvailable")}
            for d in raw or []]
