"""Optional AI helper, using whichever Home Assistant AI task entity the user picks (Claude, Ollama, ...).

Used to read scanned documents (OCR) and to write a plain-English review of the record. Off unless an
entity is chosen in the integration's options, because it sends health information to that AI.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from statistics import stdev
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from . import normalise

# How much of the record fits depends on the AI's context window, which it must share with its own answer (and, for
# "thinking" models, its reasoning). MAX_PROMPT_CHARS is what fits an 8192-token window, Ollama's default.
MAX_PROMPT_CHARS = 6500
SMALLEST_PROMPT_CHARS = 2500
USUAL_PROMPT_CHARS = 30000  # what the usual number of items is meant for; see build_review
EVERYTHING = 1_000_000
DEFAULT_CONTEXT_TOKENS = 8192
CLOUD_CONTEXT_TOKENS = 200_000  # they do not say; current cloud models read at least this much
_CLOUD_PLATFORMS = {"anthropic", "openai_conversation", "google_generative_ai_conversation", "cloud"}
MIN_CLIP = 250
_IN_OTHER_SECTIONS = {"Test result", "Medication", "Medication template", "Attachment"}
UNUSUAL_SPREADS = 2.0  # this many standard deviations from the month before counts as unusual
_NO_LABEL = {"fulfilled", "booked", ""}
OCR_INSTRUCTIONS = "Transcribe all the text in this image exactly as written. Output only the text, nothing else."
INSTRUCTIONS = (
    "You are helping a person understand their own health. Using only the information given, write a short "
    "plain-English review with these headings: Recent information (what is new in the NHS record); Sleep, "
    "activity and weight (use OTHER HEALTH DATA FROM HOME ASSISTANT: what the last few days of sleep, resting "
    "heart rate, stress, steps, CPAP and weight show, anything unusual or improving, and say plainly if a value "
    "has not changed for days or data is missing, and mention anything marked unusually high or low); Attention and action (things that need doing); Questions for "
    "your GP (two or three). Do not diagnose. Do not invent results or facts that are not given. If something is "
    "unclear, say so. A medicine's issue date is when it was prescribed, not when it was collected or taken. "
    "Treat one-off courses as finished unless they are listed as recent, and say you are unsure whether a recent "
    "course has been collected. Only call an appointment cancelled if the data says cancelled. Use short bullet "
    "points and keep the whole review under about 250 words. End with the sentence: This is not medical advice."
)


def context_tokens(hass: HomeAssistant, entity_id: str) -> int:
    """The AI's context window: read from the Ollama settings, large for cloud services, otherwise assumed small."""
    entity = er.async_get(hass).async_get(entity_id)
    entry = hass.config_entries.async_get_entry(entity.config_entry_id) if entity and entity.config_entry_id else None
    if entity is None or entry is None:
        return DEFAULT_CONTEXT_TOKENS
    if entity.platform in _CLOUD_PLATFORMS:
        return CLOUD_CONTEXT_TOKENS
    subentry = entry.subentries.get(entity.config_subentry_id or "")
    settings = {**entry.options, **(subentry.data if subentry else {})}
    try:
        return int(settings.get("num_ctx") or DEFAULT_CONTEXT_TOKENS)
    except (TypeError, ValueError):
        return DEFAULT_CONTEXT_TOKENS


def prompt_chars(tokens: int) -> int:
    """How long the record may be for a context window of this size, leaving at least 40% of it to think and answer."""
    room = tokens - max(5400, int(tokens * 0.4))
    return max(SMALLEST_PROMPT_CHARS, int(room * 2.33))


def _clip(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "..."


def share(needs: list[int], weights: list[int], total: int) -> list[int]:
    """Split `total` between sections by weight. What a short section does not need goes to the longer ones."""
    given = [0] * len(needs)
    open_ = [i for i, n in enumerate(needs) if n > 0]
    while open_ and total > 0:
        weight = sum(weights[i] for i in open_)
        full = [i for i in open_ if needs[i] <= total * weights[i] // weight]
        if not full:
            for i in open_:
                given[i] = total * weights[i] // weight
            break
        for i in full:
            given[i] = needs[i]
        total -= sum(needs[i] for i in full)
        open_ = [i for i in open_ if i not in full]
    return given


@dataclass(frozen=True)
class Reading:
    """One Home Assistant sensor, in a full and a short form. `score` is how far it is from its usual value."""

    name: str
    full: str
    short: str
    score: float = 0.0
    unusual: bool = False
    problem: str | None = None  # why the AI learns little from it


@dataclass
class _Section:
    title: str
    weight: int
    lines: list[str] = field(default_factory=list)
    texts: list[tuple[str, str]] = field(default_factory=list)  # (heading, long text), newest first
    readings: list[Reading] = field(default_factory=list)

    def need(self) -> int:
        return (sum(len(x) + 1 for x in self.lines) + sum(len(h) + len(b) + 4 for h, b in self.texts)
                + sum(len(r.full) + 3 for r in self.readings))

    def fit(self, budget: int) -> tuple[list[str], list[str]]:
        """The lines that fit, always whole ones, and the names of the sensors that were left out."""
        if self.readings:
            return self._fit_readings(budget)
        if self.texts:
            texts = self.texts if self.need() <= budget else self.texts[:max(1, budget // MIN_CLIP)]
            sizes = share([len(h) + len(b) + 4 for h, b in texts], [1] * len(texts), budget)
            return [h + _clip(b, max(0, n - len(h) - 4)) for (h, b), n in zip(texts, sizes, strict=True)], []
        kept, size = [], 0
        for line in self.lines:
            if size + len(line) + 1 > budget:
                kept.append("...")
                break
            kept.append(line)
            size += len(line) + 1
        return kept, []

    def _fit_readings(self, budget: int) -> tuple[list[str], list[str]]:
        """Least unusual first, sensors are shortened and then left out until the rest fit."""
        shown = {r: r.full for r in self.readings}
        size = self.need()
        by_interest = sorted(self.readings, key=lambda r: r.score)
        for r in by_interest:
            if size <= budget:
                break
            size -= len(r.full) - len(r.short)
            shown[r] = r.short
        left_out = []
        target = budget if size <= budget else budget - 4  # room for the "..." that says some are missing
        for r in by_interest:
            if size <= target:
                break
            size -= len(shown.pop(r)) + 3
            left_out.append(r.name)
        return [f"- {text}" for text in shown.values()] + (["..."] if left_out else []), left_out


def _fmt(value: float) -> str:
    return f"{round(value, 1):g}"


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def read_series(name: str, unit: str, current: str, daily: list[tuple[date, float]], today: date,
                running_total: bool = False) -> Reading:
    """Describe a sensor: today, the last few days, the last week against the month before, and whether that is
    unusual or has stopped changing. A running total (steps) is judged on yesterday, because today is not over."""
    suffix = f" {unit}" if unit else ""
    now_label = "so far today" if running_total else "today"
    if not daily:
        return Reading(name, f"{name}: {current}{suffix}", f"{name}: {current}{suffix}", problem="no daily history, only its current value")
    by_day = dict(daily)
    ago = lambda n: by_day.get(today - timedelta(days=n))  # noqa: E731
    first = f"{now_label} {current}{suffix}"
    labels = {1: "yesterday", 2: "2 days ago", 3: "3 days ago"}
    recent = [f"{label} {_fmt(ago(n))}{suffix}" for n, label in labels.items() if ago(n) is not None]
    week = [v for n in range(1, 8) if (v := ago(n)) is not None]
    before = [v for n in range(8, 38) if (v := ago(n)) is not None]
    trend = [f"7-day average {_fmt(_mean(week))}, month before {_fmt(_mean(before))}"] if len(week) >= 4 and len(before) >= 10 else []
    try:
        latest = ago(1) if running_total else float(current)
    except ValueError:
        latest = None
    note, score, unusual, problem = "", 0.0, False, None
    if latest is not None and not running_total:
        same = 1
        while (value := ago(same)) is not None and abs(value - latest) < 0.05:
            same += 1
        if same >= 5:
            note = f" - unchanged for {same} days, so there may be no new reading"
            problem = f"unchanged for {same} days"
    if latest is not None and trend and not note:
        spread = stdev(before)
        score = abs(latest - _mean(before)) / spread if spread > 0 else 0.0
        if score >= UNUSUAL_SPREADS:
            unusual = True
            note = f" - unusually {'high' if latest > _mean(before) else 'low'} compared with the month before"
    return Reading(name, f"{name}: " + ", ".join([first, *recent, *trend]) + note,
                   f"{name}: " + ", ".join([first, *(trend or recent[:1])]) + note, score, unusual, problem)


def describe_series(name: str, unit: str, current: str, daily: list[tuple[date, float]], today: date) -> str:
    return read_series(name, unit, current, daily, today).full


def _as_reading(e: Reading | tuple[str, str, str] | str) -> Reading:
    if isinstance(e, Reading):
        return e
    text = e if isinstance(e, str) else f"{e[0]}: {e[1]} {e[2]}".rstrip()
    return Reading(text.split(":", 1)[0], text, text)


def _day(value: str | None) -> str:
    return (value or "")[:10]


def _sections(data: dict[str, Any], today: str, extra: list[Any] | None, more: int) -> list[_Section]:
    """Every part of the record. `more` multiplies how many items of each kind there are and how long they may be."""
    m = data.get("measurements") or {}
    latest = {k: (m.get(k) or [None])[0] for k in ("height_m", "weight_kg", "bmi")}
    bp = (m.get("bp") or [])[:3 * more]
    measured = [f"- {label} {latest[key]['value']} {unit}".rstrip() + f" ({_day(latest[key]['date'])})"
                for label, key, unit in (("Height", "height_m", "m"), ("Weight", "weight_kg", "kg"), ("BMI", "bmi", ""))
                if latest[key]]
    if bp:
        measured.append("- Blood pressure " + ", ".join(f"{b['systolic']}/{b['diastolic']} ({_day(b['date'])})" for b in bp) + " mmHg")
    meds = data.get("medications", {"current": [], "acute": [], "past": []})
    day = date.fromisoformat(today)
    line = lambda m: f"- {m['name']} (issued {_day(m.get('date'))})"  # noqa: E731
    appts = data.get("appointments", {"upcoming": [], "past": []})
    label = lambda a: f" ({a['status']})" if (a.get("status") or "").lower() not in _NO_LABEL else ""  # noqa: E731
    notable = [v for v in data.get("test_values", []) if v.get("flag") or "A1c" in v["name"]][:10 * more]
    # Results and prescriptions have their own sections, and staff names are of no use to the AI.
    visits = [(f"{_day(v['date'])}{' ' + v['role'] if v.get('role') else ''}", said) for v in data.get("visits", [])
              if (said := "; ".join(e["text"] for e in v["entries"] if e["type"] not in _IN_OTHER_SECTIONS))]
    messages = data.get("messages", [])
    letters = sorted([(d.get("date") or "", d["name"], d["text"]) for d in data.get("documents", []) if d.get("text")]
                     + [(x.get("date") or "", f"{x.get('title') or 'Letter'} from {x.get('sender')}", x["body"])
                        for x in messages if x.get("kind") == "letter" and x.get("body")], reverse=True)
    return [
        _Section("MEASUREMENTS RECORDED BY THE GP:", 4, measured),
        _Section("OTHER HEALTH DATA FROM HOME ASSISTANT (watch, scales, sleep machine; the last few days):", 26,
                 readings=[_as_reading(e) for e in extra or []]),
        _Section("REPEAT MEDICINES (long-term; the date is when last prescribed):", 6, [line(x) for x in meds["current"]]),
        _Section("RECENT ONE-OFF COURSES (prescribed in the last 30 days; may not have been collected yet):", 4,
                 [line(x) for x in normalise.current_medicines({**meds, "current": []}, day)]),
        _Section("OLDER ONE-OFF COURSES (finished; do not treat as current):", 3, [line(x) for x in normalise.past_medicines(meds, day)]),
        _Section("REPEAT PRESCRIPTIONS:", 3, [f"- {c['name']} (status {c.get('status')}, last issued {c.get('last_issued')})"
                                               for c in data.get("courses", [])]),
        _Section("UPCOMING APPOINTMENTS:", 4, [f"- {a['start']} {a['title']}{label(a)}" for a in appts["upcoming"]]),
        _Section("RECENT APPOINTMENTS:", 4, [f"- {a['start']} {a['title']}{label(a)}" for a in appts["past"][:5 * more]]),
        _Section("THINGS THAT NEED DOING:", 5, [f"- {a['summary']}" for a in data.get("actions", [])]),
        _Section("NOTABLE TEST VALUES (out of range or HbA1c; earlier values in brackets):", 8,
                 [f"- {v['name']}: {v['value']:g} {v.get('unit') or ''}".rstrip()
                  + (f" [{v['range']}]" if v.get("range") else "") + (f" {v['flag'].upper()}" if v.get("flag") else "")
                  + (" (earlier " + ", ".join(f"{p['value']:g}" for p in v["previous"][:3 * more]) + ")" if v.get("previous") else "")
                  for v in notable]),
        _Section("TEST RESULTS (newest first):", 10,
                 texts=[(f"- {_day(r.get('date'))} {r.get('description')}: ", _clip(r.get("detail"), 1000 * more)) for r in data.get("test_results", [])[:8 * more]]),
        _Section("GP VISITS AND NOTES (newest first):", 9, texts=[(f"- {head}: ", _clip(text, 1500 * more)) for head, text in visits[:6 * more]]),
        _Section("MESSAGES (newest first):", 5,
                 texts=[(f"- {_day(x.get('date'))} from {x.get('sender')}: ", _clip(x.get("body"), 1000 * more))
                        for x in [x for x in messages if x.get("kind") != "letter"][:4 * more]]),
        _Section("LETTERS AND DOCUMENTS (newest first):", 18,
                 texts=[(f"- {_day(when)} {name}: ", _clip(text, 4000 * more)) for when, name, text in letters[:6 * more]]),
    ]


def build_review(data: dict[str, Any], today: str, extra: list[Any] | None = None,
                 max_chars: int = MAX_PROMPT_CHARS) -> tuple[str, list[str]]:
    """The record as plain text for the AI, and the names of any sensors there was no room for.

    Space is shared between the sections by weight and unused space moves to the longer ones, so a long letter or
    list can never push out the short facts. The whole record is sent if it fits. If not, older items are left out
    and long texts shortened, as little as the size allows."""
    least = max(1, max_chars // USUAL_PROMPT_CHARS)
    for more in (EVERYTHING, least * 4, least * 2, least):
        sections = [s for s in _sections(data, today, extra, more) if s.need()]
        room = max_chars - len(f"Today is {today}.") - sum(len(s.title) + 7 for s in sections)
        if sum(s.need() for s in sections) <= room:
            break
    out = [f"Today is {today}."]
    left_out: list[str] = []
    # The chosen sensors come first, at least in their short form: leaving one out loses it completely, while a
    # letter only gets shorter.
    first = [min(sum(len(r.short) + 3 for r in s.readings), room * 6 // 10) for s in sections]
    rest = share([s.need() - f for s, f in zip(sections, first, strict=True)], [s.weight for s in sections], room - sum(first))
    for s, reserved, more in zip(sections, first, rest, strict=True):
        lines, missed = s.fit(reserved + more)
        out += ["", s.title, *lines]
        left_out += missed
    return "\n".join(out)[:max_chars], left_out


def build_review_prompt(data: dict[str, Any], today: str, extra: list[Any] | None = None,
                        max_chars: int = MAX_PROMPT_CHARS) -> str:
    return build_review(data, today, extra, max_chars)[0]


async def generate_text(hass: HomeAssistant, entity_id: str, task_name: str, instructions: str,
                        attachments: list[dict[str, str]] | None = None) -> str:
    from homeassistant.components import ai_task

    result = await ai_task.async_generate_data(hass, task_name=task_name, entity_id=entity_id,
                                               instructions=instructions, attachments=attachments)
    return str(result.data).strip()


async def ocr_image(hass: HomeAssistant, entity_id: str, image: bytes, mime: str) -> str:
    """Read the text in one image. The AI task API takes files from Home Assistant's media folder, so the image
    is written there just for the call and removed straight afterwards."""
    folder = (hass.config.media_dirs or {}).get("local")
    if not folder:
        raise RuntimeError("Home Assistant has no local media folder to hand the image to the AI")
    name = f"nhs_records_{uuid.uuid4().hex}.{'png' if mime == 'image/png' else 'jpg'}"
    path = Path(folder) / name
    await hass.async_add_executor_job(path.write_bytes, image)
    try:
        return await generate_text(hass, entity_id, "Read document", OCR_INSTRUCTIONS,
                                   [{"media_content_id": f"media-source://media_source/local/{name}", "media_content_type": mime}])
    finally:
        await hass.async_add_executor_job(lambda: path.unlink(missing_ok=True))
