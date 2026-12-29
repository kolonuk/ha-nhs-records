"""Turn NHS App responses into the small, flat shapes the sensors, calendar and panel use."""
from __future__ import annotations

import re
from html.parser import HTMLParser
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any


def _date(value: Any) -> Any:
    return value.get("value") if isinstance(value, dict) else value


def _appointment(a: dict[str, Any]) -> dict[str, Any]:
    return {"id": a.get("id"), "start": a.get("startTime"), "end": a.get("endTime"), "title": a.get("type"),
            "session": a.get("sessionName"), "location": a.get("location"), "source": "gp", "status": None,
            "action_required": False}


def appointments(raw: dict[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    raw = raw or {}
    return {"upcoming": [_appointment(a) for a in raw.get("upcomingAppointments") or []],
            "past": [_appointment(a) for a in raw.get("pastAppointments") or []]}


def _hospital_appointment(a: dict[str, Any]) -> dict[str, Any]:
    return {"id": a.get("id"), "start": a.get("dateTime"), "end": None,
            "title": a.get("specialty") or "Hospital appointment", "session": a.get("provider"),
            "location": a.get("location"), "source": "hospital", "status": a.get("status"),
            "action_required": bool(a.get("actionRequired"))}


def hospital(raw: dict[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    raw = raw or {}
    return {"upcoming": [_hospital_appointment(a) for a in raw.get("upcomingAppointments") or []],
            "past": [_hospital_appointment(a) for a in raw.get("historicalAppointments") or []],
            "attachments": [{"id": a.get("id"), "type": a.get("type"),
                             "description": a.get("description"), "date": a.get("startDateTime"),
                             "organisation": a.get("organisation"), "action_required": bool(a.get("actionRequired"))}
                            for a in raw.get("attachments") or []]}


def merge_appointments(gp: dict[str, list[dict[str, Any]]], hosp: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    key = lambda a: a.get("start") or ""  # noqa: E731
    return {"upcoming": sorted(gp["upcoming"] + hosp["upcoming"], key=key),
            "past": sorted(gp["past"] + hosp["past"], key=key, reverse=True)}


NHS_APP = "NHS App"
GP_RECORD = "GP record"
HOSPITAL_RECORD = "Hospital record"


def messages(raw: dict[str, Any] | None) -> list[dict[str, Any]]:
    """NHS App messages, in the shape every source shares (see portal.py)."""
    out = [{"id": m.get("id"), "source": NHS_APP, "kind": "message", "sender": m.get("sender") or "NHS App",
            "date": m.get("sentTime"), "title": None, "text": m.get("body") or "", "files": []}
           for m in (raw or {}).get("messages") or [] if not m.get("removed")]
    return sorted(out, key=lambda m: m["date"] or "", reverse=True)


def _day(value: str | None) -> date | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date() if value else None
    except ValueError:
        return None


_REMINDER = re.compile(r"booked for \w{3}\s+(\d{1,2})\s+(\w{3})\s+at\s+(\d{1,2}):(\d{2})\s*([ap]m)(?:\s+at\s+([^.\n]+))?", re.IGNORECASE)


def _aware(value: str | None, tz: tzinfo) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None
    except ValueError:
        return None
    return parsed if parsed is None or parsed.tzinfo else parsed.replace(tzinfo=tz)


def reminders(msgs: list[dict[str, Any]], tz: tzinfo) -> list[dict[str, Any]]:
    """Appointments mentioned by "this is a reminder of your appointment" messages (times are local)."""
    out = []
    for m in msgs:
        found = _REMINDER.search(m.get("text") or "")
        sent = _day(m.get("date"))
        if not found or not sent:
            continue
        day, mon, hour, minute, ampm, where = found.groups()
        try:
            month = datetime.strptime(mon, "%b").month
        except ValueError:
            continue
        year = sent.year + (1 if month < sent.month - 6 else 0)
        hour24 = int(hour) % 12 + (12 if ampm.lower() == "pm" else 0)
        out.append({"id": m["id"], "start": datetime(year, month, int(day), hour24, int(minute), tzinfo=tz),
                    "location": (where or "").strip() or None})
    return out


def unlisted_appointments(rem: list[dict[str, Any]], appts: dict[str, list[dict[str, Any]]], tz: tzinfo) -> list[dict[str, Any]]:
    """Reminders for appointments that are not in the NHS App's list. A cancelled appointment drops out of that
    list, so these are shown as cancelled."""
    listed = {a for x in appts["upcoming"] + appts["past"] if (a := _aware(x.get("start"), tz))}
    listed_local = {a.astimezone(tz).replace(second=0, microsecond=0) for a in listed}
    return [{"id": f"reminder-{r['id']}", "start": r["start"].isoformat(), "end": None, "title": "GP appointment",
             "session": None, "location": r["location"], "source": "reminder", "status": "cancelled",
             "action_required": False}
            for r in rem if r["start"].astimezone(tz).replace(second=0, microsecond=0) not in listed_local]


def with_unlisted(appts: dict[str, list[dict[str, Any]]], unlisted: list[dict[str, Any]], now: datetime) -> dict[str, list[dict[str, Any]]]:
    upcoming, past = list(appts["upcoming"]), list(appts["past"])
    for u in unlisted:
        (upcoming if (_aware(u["start"], now.tzinfo) or now) >= now else past).append(u)
    key = lambda a: a.get("start") or ""  # noqa: E731
    return {"upcoming": sorted(upcoming, key=key), "past": sorted(past, key=key, reverse=True)}


def actions(hosp: dict[str, list[dict[str, Any]]], today: date,
            medications: dict[str, list[dict[str, Any]]] | None = None, unlisted: list[dict[str, Any]] | None = None,
            rebook_days: int = 120, collect_days: int = 14) -> list[dict[str, Any]]:
    """Things that need doing: prescriptions to collect, cancelled appointments to rebook, and hospital
    documents that need a response."""
    items: list[dict[str, Any]] = []
    meds = (medications or {}).get("current", []) + (medications or {}).get("acute", [])
    for m in sorted(meds, key=lambda m: m["date"] or "", reverse=True):
        issued = _day(m.get("date"))
        if issued and today - timedelta(days=collect_days) <= issued <= today:
            name = short_name(m["name"])
            items.append({"uid": f"collect-{issued.isoformat()}-{name.lower()}",
                          "summary": f"Collect prescription: {name} (issued {issued.day} {issued:%b %Y})", "description": None})
    everything = hosp["upcoming"] + hosp["past"]
    for a in hosp["past"]:
        when = _day(a["start"])
        if (a.get("status") or "").lower() != "cancelled" or not when or not today - timedelta(days=rebook_days) <= when <= today:
            continue
        rebooked = any(o["title"] == a["title"] and (o.get("status") or "").lower() != "cancelled"
                       and (_day(o["start"]) or date.min) > when for o in everything)
        if not rebooked:
            items.append({"uid": f"rebook-{a['id']}", "summary": f"Rebook: {a['title']} (cancelled {when.day} {when:%b %Y})",
                          "description": a.get("session") or None})
    for u in unlisted or []:
        start = _aware(u["start"], timezone_utc())
        if start and start.date() >= today and u.get("status") == "cancelled":
            items.append({"uid": f"rebook-{u['id']}",
                          "summary": f"Rebook: {u['title']} on {start:%a} {start.day} {start:%b} at {start:%H:%M} "
                                     "(no longer in your NHS App appointments)", "description": u.get("location")})
    for a in hosp["attachments"]:
        if a["action_required"]:
            items.append({"uid": f"document-{a['id']}",
                          "summary": f"Hospital {a.get('type') or 'document'}: {a.get('description') or a.get('type')}",
                          "description": a.get("organisation") or None})
    return items


def timezone_utc() -> tzinfo:
    return UTC


_ISSUED_ON = re.compile(r"Last Issued:\s*(\d{1,2} [A-Za-z]{3} \d{4})")
_STATUS = re.compile(r"status\s+([A-Za-z]+)", re.IGNORECASE)


def _iso_day(text: str) -> str | None:
    try:
        return datetime.strptime(text, "%d %b %Y").date().isoformat()
    except ValueError:
        return None


def courses(raw: dict[str, Any] | None) -> list[dict[str, Any]]:
    out = []
    for c in (raw or {}).get("courses") or []:
        details = c.get("details") or ""
        issued = _ISSUED_ON.search(details)
        statuses = _STATUS.findall(details)
        out.append({"id": c.get("id"), "name": c.get("name"), "details": c.get("details"),
                    "last_issued": c.get("lastIssueDate") or (_iso_day(issued.group(1)) if issued else None),
                    "next_issue": c.get("nextIssueDate"), "last_requested": c.get("lastRequested"),
                    "requestable": c.get("requestable"), "status": statuses[-1] if statuses else None})
    return out


def _medication(m: dict[str, Any], kind: str) -> dict[str, Any]:
    items = m.get("lineItems") or []
    first = items[0] if items else {}
    return {"date": _date(m.get("date")), "name": first.get("text") or "Medicine",
            "details": [i.get("text") for i in first.get("lineItems") or [] if i.get("text")], "type": kind}


def medications(raw: dict[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    """repeat (long-term) medicines, one-off courses and stopped repeats. Every date is when it was prescribed."""
    raw = raw or {}
    return {"current": [_medication(m, "repeat") for m in raw.get("currentRepeatMedications") or []],
            "acute": [_medication(m, "course") for m in raw.get("acuteMedications") or []],
            "past": [_medication(m, "stopped") for m in raw.get("discontinuedRepeatMedications") or []]}


RECENT_COURSE_DAYS = 30


def _is_recent(m: dict[str, Any], today: date, days: int) -> bool:
    d = _day(m.get("date"))
    return bool(d and today - timedelta(days=days) <= d <= today)


def current_medicines(meds: dict[str, list[dict[str, Any]]], today: date, recent_days: int = RECENT_COURSE_DAYS) -> list[dict[str, Any]]:
    """Repeat medicines plus one-off courses prescribed recently. Older one-off courses have finished."""
    recent = [m for m in meds["acute"] if _is_recent(m, today, recent_days)]
    return sorted(meds["current"] + recent, key=lambda m: m["date"] or "", reverse=True)


def past_medicines(meds: dict[str, list[dict[str, Any]]], today: date, recent_days: int = RECENT_COURSE_DAYS) -> list[dict[str, Any]]:
    old = [m for m in meds["acute"] if not _is_recent(m, today, recent_days)]
    return sorted(old + meds["past"], key=lambda m: m["date"] or "", reverse=True)


def short_name(text: str | None) -> str:
    return (text or "").split(" - ")[0].strip()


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


_HEIGHT = re.compile(r"O/E - height \([^)]*\)\s*([\d.]+)\s*m\b")
_WEIGHT = re.compile(r"O/E - weight \([^)]*\)\s*([\d.]+)\s*Kg", re.IGNORECASE)
_BMI = re.compile(r"Body mass index - observation \([^)]*\)\s*([\d.]+)")
_SYSTOLIC = re.compile(r"O/E - Systolic BP reading \([^)]*\)\s*(\d+)\s*mmHg")
_DIASTOLIC = re.compile(r"O/E - Diastolic BP reading \([^)]*\)\s*(\d+)\s*mmHg")


def measurements(record: dict[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    """Height, weight and BMI that the GP practice has recorded, newest first."""
    out: dict[str, list[dict[str, Any]]] = {"height_m": [], "weight_kg": [], "bmi": [], "bp": []}
    for event in ((record or {}).get("tppDcrEvents") or {}).get("data") or []:
        sys_dia: dict[str, int] = {}
        for item in event.get("eventItems") or []:
            if not isinstance(item, str):
                continue
            for part, pattern in (("systolic", _SYSTOLIC), ("diastolic", _DIASTOLIC)):
                m = pattern.search(item)
                if m:
                    sys_dia[part] = int(m.group(1))
            for key, pattern in (("height_m", _HEIGHT), ("weight_kg", _WEIGHT), ("bmi", _BMI)):
                m = pattern.search(item)
                if m:
                    entry = {"date": event.get("date"), "value": float(m.group(1))}
                    if entry not in out[key]:
                        out[key].append(entry)
        if len(sys_dia) == 2:  # a reading needs both numbers
            out["bp"].append({"date": event.get("date"), **sys_dia})
    for values in out.values():
        values.sort(key=lambda v: v["date"] or "", reverse=True)
    return out


def without_dismissed(items: list[dict[str, Any]], dismissed: set[str]) -> list[dict[str, Any]]:
    return [a for a in items if a["uid"] not in dismissed]


def still_dismissed(dismissed: set[str], items: list[dict[str, Any]]) -> set[str]:
    """Forget dismissals for items that are no longer raised, so the set never grows without bound."""
    return dismissed & {a["uid"] for a in items}


# "Coded entry - <name> (<5 character code>) <value> <unit> [<reference range>] - <flag>; <notes>"
_VALUE = re.compile(r"^Coded entry - (?P<name>.+?) \((?P<code>[A-Za-z0-9.]{5})\)\s+(?P<value>-?\d+(?:\.\d+)?)\s*(?P<unit>[^\s\[;]*)"
                    r"\s*(?:\[(?P<range>[^\]]*)\])?\s*(?:-\s*(?P<flag>[A-Za-z ]+?))?\s*(?:;|$)")
_NOT_TESTS = ("O/E - ", "Body mass index")


_CODE = re.compile(r"\s\((?=[^)]*[0-9.]|[^)][^)]*[A-Z])[A-Za-z0-9.]{5}\)")  # "(XM1Xl)" but not "(daily)"
_PERSON = re.compile(r"^(?P<name>.*?)\s*(?:\((?P<role>[^()]*)\))?\s*$")
_TAG = re.compile(r"</?(?:p|div|br|b|i|span|table|tr|td)\b", re.IGNORECASE)


def _entry(item: str) -> dict[str, str]:
    """ "Coded entry - Weight loss advised (XM1Xl)" becomes a type and readable text without the clinical code."""
    text = html_to_text(item) if _TAG.search(item) else item
    kind, dash, rest = text.partition(" - ")
    if not dash or len(kind) > 40:
        kind, rest = "Note", text
    return {"type": kind.strip(), "text": _CODE.sub("", rest).strip()}


def visits(record: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Each dated entry in the GP record: who made it, where, and what was written down. Newest first. Most are
    visits, but the practice also records phone calls, prescriptions and messages this way."""
    out = []
    for event in ((record or {}).get("tppDcrEvents") or {}).get("data") or []:
        entries = [e for i in event.get("eventItems") or [] if isinstance(i, str) and (e := _entry(i))["text"]]
        if not entries or not event.get("date"):
            continue
        by = _PERSON.match((event.get("doneBy") or "").strip())
        out.append({"date": event["date"], "by": (by["name"] if by else None) or None,
                    "role": ((by["role"] if by else None) or "").removesuffix("Access Role").strip() or None,
                    "location": re.sub(r"\s*\(General Practice\)\s*$", "", event.get("location") or "").strip() or None,
                    "entries": entries})
    return sorted(out, key=lambda v: v["date"], reverse=True)


def test_values(record: dict[str, Any] | None, history: int = 5) -> list[dict[str, Any]]:
    """Every measured value in the GP record (HbA1c, ferritin, cholesterol...) with its unit, reference range,
    whether it was flagged above or below range, and the earlier values for the same measurement. Abnormal
    ones come first."""
    by_name: dict[str, list[dict[str, Any]]] = {}
    for event in ((record or {}).get("tppDcrEvents") or {}).get("data") or []:
        for item in event.get("eventItems") or []:
            m = _VALUE.match(re.sub(r"\s+", " ", item)) if isinstance(item, str) else None
            if not m or m["name"].startswith(_NOT_TESTS):
                continue
            flag = (m["flag"] or "").lower()
            entry = {"name": m["name"], "code": m["code"], "value": float(m["value"]), "unit": m["unit"] or None,
                     "range": (m["range"] or "").strip() or None,
                     "flag": "low" if "below" in flag else "high" if "above" in flag else None, "date": event.get("date")}
            rows = by_name.setdefault(m["name"], [])
            if not any(r["date"] == entry["date"] and r["value"] == entry["value"] for r in rows):
                rows.append(entry)
    out = []
    for rows in by_name.values():
        rows.sort(key=lambda r: r["date"] or "", reverse=True)
        out.append({**rows[0], "previous": [{"date": r["date"], "value": r["value"]} for r in rows[1:history + 1]]})
    return sorted(out, key=lambda v: (v["flag"] is None, v["name"]))


def earliest_entry(record: dict[str, Any] | None) -> str:
    """The date of the oldest entry in the GP record. It moves back when the practice allows access to more."""
    events = ((record or {}).get("tppDcrEvents") or {}).get("data") or []
    return min((e["date"] for e in events if e.get("date")), default="")


def record_parts(data: dict[str, Any]) -> dict[str, list[str]]:
    """What the record holds, as short labels, to tell whether anything has changed since the last AI review.
    Time passing is not a change, so an appointment moving from upcoming to past makes no difference."""
    meds, appts = data.get("medications") or {}, data.get("appointments") or {}
    label = lambda *values: "|".join(str(v or "") for v in values)  # noqa: E731
    messages: dict[str, list[str]] = {}
    for m in data.get("messages", []):
        if m["source"] not in data.get("errors", {}):  # a source that failed says nothing about whether it changed
            messages.setdefault(f"messages from {m['source']}", []).append(label(m["id"], bool(m.get("body"))))
    return {
        **{source: sorted(ids) for source, ids in messages.items()},
        "results": sorted(label(r["id"]) for r in data.get("test_results", [])),
        "documents": sorted(label(d["id"], bool(d.get("text"))) for d in data.get("documents", [])),
        "medicines": sorted(label(m["name"], m.get("date")) for kind in meds.values() for m in kind),
        "prescriptions": sorted(label(c.get("name"), c.get("status"), c.get("last_issued")) for c in data.get("courses", [])),
        "appointments": sorted({label(a["start"], a["title"], (a.get("status") or "").lower() == "cancelled")
                                for kind in appts.values() for a in kind}),
        "visits": sorted(label(v["date"], len(v["entries"])) for v in data.get("visits", [])),
        "measurements": sorted(label(k, m["date"]) for k, rows in (data.get("measurements") or {}).items() for m in rows),
    }


def parts_changed(old: dict[str, Any] | None, new: dict[str, Any]) -> bool:
    return old is None or any(old.get(k) != v for k, v in new.items())


def with_files(m: dict[str, Any], texts: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """A message with its `body`: what it says, followed by the text of its files. A letter is only its file."""
    parts = [m["text"]] if m["text"] else []
    for f in m["files"]:
        text = texts.get(f["id"], {}).get("text")
        if f["name"]:
            parts.append(f"[Attachment: {f['name']}]\n{text or 'This attachment cannot be shown as text here.'}")
        elif text:
            parts.append(text)
    return {**m, "body": "\n\n".join(parts) or None, "ocr": any(texts.get(f["id"], {}).get("ocr") for f in m["files"])}


def _same(m: dict[str, Any]) -> str:
    return re.sub(r"\W+", "", re.sub(r"https?://\S+", "", m["text"] or "")).lower()


def merge_messages(sources: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Every source in one list, newest first. A message can arrive by two routes (Accurx also sends through the NHS
    App): only the first source's copy is kept, and `also` remembers the ids of the others."""
    out: list[dict[str, Any]] = []
    for items in sources:
        for m in items:
            text, day = _same(m), _day(m["date"])
            twin = next((o for o in out if o["source"] != m["source"] and text and _same(o) == text and day
                         and (other := _day(o["date"])) and abs((other - day).days) <= 1), None)
            if twin:
                twin["also"] = [*twin["also"], m["id"]]
            else:
                out.append({**m, "also": []})
    return sorted(out, key=lambda m: m["date"] or "", reverse=True)


def inbox(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Everything that arrives: messages and letters from every source, and the documents in the GP and hospital
    records. Newest first."""
    record = [{"id": d["id"], "source": GP_RECORD, "kind": "letter", "sender": GP_RECORD, "date": d["date"],
               "title": d["name"], "body": d.get("text"), "also": []} for d in data["documents"] if d["id"]]
    hospital = [{"id": a["id"], "source": HOSPITAL_RECORD, "kind": "letter", "sender": a.get("organisation") or "Hospital", "date": a["date"],
                 "title": a.get("description") or a.get("type") or "Document", "body": None, "also": []}
                for a in data["hospital"]["attachments"] if a["id"]]
    return sorted(data["messages"] + record + hospital, key=lambda m: m["date"] or "", reverse=True)
