"""Optional AI helper, using whichever Home Assistant AI task entity the user picks (Claude, Ollama, ...).

Used to read scanned documents (OCR) and to write a plain-English review of the record. Off unless an
entity is chosen in the integration's options, because it sends health information to that AI.
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant

from . import normalise

MAX_PROMPT_CHARS = 14000
_NO_LABEL = {"fulfilled", "booked", ""}
OCR_INSTRUCTIONS = "Transcribe all the text in this image exactly as written. Output only the text, nothing else."
INSTRUCTIONS = (
    "You are helping a person understand their own NHS health record. Using only the information given, write a "
    "short plain-English review: what is new or recent, anything that needs attention or action, and two or three "
    "sensible questions they could ask their GP. Do not diagnose. Do not invent results or facts that are not "
    "given. If something is unclear, say so. A medicine's issue date is when it was prescribed, not when it was "
    "collected or taken. Treat one-off courses as finished unless they are listed as recent, and say you are unsure "
    "whether a recent course has been collected. Only call an appointment cancelled if the data says cancelled. "
    "Use short paragraphs and bullet points, no headings longer than a few words. End with the sentence: This is "
    "not medical advice."
)


def _clip(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "..."


def _section(title: str, lines: list[str], budget: int) -> list[str]:
    """A titled block, clipped so a long record cannot crowd out the rest."""
    body = "\n".join(lines)
    return ["", title, body[:budget] + ("..." if len(body) > budget else "")]


def _fmt(value: float) -> str:
    return f"{round(value, 1):g}"


def describe_series(name: str, unit: str, current: str, daily: list[tuple[date, float]], today: date) -> str:
    """One line for a sensor: today's value, the last few days, and a warning if it has stopped changing."""
    suffix = f" {unit}" if unit else ""
    if not daily:
        return f"{name}: {current}{suffix}"
    by_day = dict(daily)
    labels = {1: "yesterday", 2: "2 days ago", 3: "3 days ago"}
    parts = [f"today {current}{suffix}"]
    parts += [f"{labels[n]} {_fmt(by_day[today - timedelta(days=n)])}{suffix}" for n in (1, 2, 3) if today - timedelta(days=n) in by_day]
    line = f"{name}: " + ", ".join(parts)
    try:
        now = float(current)
    except ValueError:
        return line
    same = 1
    while (day := today - timedelta(days=same)) in by_day and abs(by_day[day] - now) < 0.05:
        same += 1
    if same >= 5:
        line += f" - unchanged for {same} days, so there may be no new reading"
    return line


def build_review_prompt(data: dict[str, Any], today: str, extra: list[tuple[str, str, str] | str] | None = None) -> str:
    """The record as plain text for the AI to review. Short facts come first and long text (results, messages,
    letters) last, each with its own budget, so the overall cap can never cut off the short facts."""
    out = [f"Today is {today}."]
    m = data.get("measurements") or {}
    latest = {k: (m.get(k) or [None])[0] for k in ("height_m", "weight_kg", "bmi")}
    if any(latest.values()):
        lines = [f"- {label} {latest[key]['value']} {unit}".rstrip() + f" ({(latest[key]['date'] or '')[:10]})"
                 for label, key, unit in (("Height", "height_m", "m"), ("Weight", "weight_kg", "kg"), ("BMI", "bmi", ""))
                 if latest[key]]
        out += _section("MEASUREMENTS RECORDED BY THE GP:", lines, 600)
    if extra:
        out += _section("OTHER HEALTH DATA FROM HOME ASSISTANT (watch, scales, sleep machine; the last few days):",
                        [f"- {e}" if isinstance(e, str) else f"- {e[0]}: {e[1]} {e[2]}".rstrip() for e in extra], 4000)
    meds = data.get("medications", {"current": [], "acute": [], "past": []})
    day = date.fromisoformat(today)
    line = lambda m: f"- {m['name']} (issued {(m.get('date') or '')[:10]})"  # noqa: E731
    out += _section("REPEAT MEDICINES (long-term; the date is when last prescribed):", [line(m) for m in meds["current"]], 1200)
    out += _section("RECENT ONE-OFF COURSES (prescribed in the last 30 days; may not have been collected yet):",
                    [line(m) for m in normalise.current_medicines({**meds, "current": []}, day)], 800)
    out += _section("OLDER ONE-OFF COURSES (finished; do not treat as current):",
                    [line(m) for m in normalise.past_medicines(meds, day)], 800)
    out += _section("REPEAT PRESCRIPTIONS:", [f"- {c['name']} (status {c.get('status')}, last issued {c.get('last_issued')})"
                                               for c in data.get("courses", [])], 800)
    appts = data.get("appointments", {"upcoming": [], "past": []})
    label = lambda a: f" ({a['status']})" if (a.get("status") or "").lower() not in _NO_LABEL else ""  # noqa: E731
    out += _section("UPCOMING APPOINTMENTS:", [f"- {a['start']} {a['title']}{label(a)}" for a in appts["upcoming"]], 700)
    out += _section("RECENT APPOINTMENTS:", [f"- {a['start']} {a['title']}{label(a)}" for a in appts["past"][:8]], 900)
    out += _section("THINGS THAT NEED DOING:", [f"- {a['summary']}" for a in data.get("actions", [])], 800)
    out += _section("TEST RESULTS (newest first):",
                    [f"- {(r.get('date') or '')[:10]} {r.get('description')}: {_clip(r.get('detail'), 600)}"
                     for r in data.get("test_results", [])[:15]], 5000)
    out += _section("MESSAGES (newest first):",
                    [f"- {(x.get('date') or '')[:10]} from {x.get('sender')} ({'read' if x.get('read') else 'unread'}): "
                     f"{_clip(x.get('body'), 300)}" for x in data.get("messages", [])[:5]], 1500)
    out += _section("LETTERS AND DOCUMENTS (newest first):",
                    [f"- {(d.get('date') or '')[:10]} {d['name']}: {_clip(d['text'], 600)}"
                     for d in [d for d in data.get("documents", []) if d.get("text")][:5]], 2500)
    return "\n".join(out)[:MAX_PROMPT_CHARS]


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
