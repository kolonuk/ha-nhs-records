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

# Small models have small context windows (Ollama's default is 8192 tokens) and "thinking" models spend many of
# those tokens reasoning before they answer, so the prompt is kept short to leave room.
MAX_PROMPT_CHARS = 6500
_NO_LABEL = {"fulfilled", "booked", ""}
OCR_INSTRUCTIONS = "Transcribe all the text in this image exactly as written. Output only the text, nothing else."
INSTRUCTIONS = (
    "You are helping a person understand their own health. Using only the information given, write a short "
    "plain-English review with these headings: Recent information (what is new in the NHS record); Sleep, "
    "activity and weight (use OTHER HEALTH DATA FROM HOME ASSISTANT: what the last few days of sleep, resting "
    "heart rate, stress, steps, CPAP and weight show, anything unusual or improving, and say plainly if a value "
    "has not changed for days or data is missing); Attention and action (things that need doing); Questions for "
    "your GP (two or three). Do not diagnose. Do not invent results or facts that are not given. If something is "
    "unclear, say so. A medicine's issue date is when it was prescribed, not when it was collected or taken. "
    "Treat one-off courses as finished unless they are listed as recent, and say you are unsure whether a recent "
    "course has been collected. Only call an appointment cancelled if the data says cancelled. Use short bullet "
    "points and keep the whole review under about 250 words. End with the sentence: This is not medical advice."
)


def _clip(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "..."


def _section(title: str, lines: list[str], budget: int) -> list[str]:
    """A titled block, trimmed by whole lines so a long record cannot crowd out the rest or cut a line in half."""
    kept, size = [], 0
    for line in lines:
        if size + len(line) + 1 > budget:
            kept.append("...")
            break
        kept.append(line)
        size += len(line) + 1
    return ["", title, "\n".join(kept)]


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
    bp = (m.get("bp") or [])[:3]
    if any(latest.values()) or bp:
        lines = [f"- {label} {latest[key]['value']} {unit}".rstrip() + f" ({(latest[key]['date'] or '')[:10]})"
                 for label, key, unit in (("Height", "height_m", "m"), ("Weight", "weight_kg", "kg"), ("BMI", "bmi", ""))
                 if latest[key]]
        if bp:
            lines.append("- Blood pressure " + ", ".join(f"{b['systolic']}/{b['diastolic']} ({(b['date'] or '')[:10]})" for b in bp) + " mmHg")
        out += _section("MEASUREMENTS RECORDED BY THE GP:", lines, 420)
    if extra:
        out += _section("OTHER HEALTH DATA FROM HOME ASSISTANT (watch, scales, sleep machine; the last few days):",
                        [f"- {e}" if isinstance(e, str) else f"- {e[0]}: {e[1]} {e[2]}".rstrip() for e in extra], 3200)
    meds = data.get("medications", {"current": [], "acute": [], "past": []})
    day = date.fromisoformat(today)
    line = lambda m: f"- {m['name']} (issued {(m.get('date') or '')[:10]})"  # noqa: E731
    out += _section("REPEAT MEDICINES (long-term; the date is when last prescribed):", [line(m) for m in meds["current"]], 600)
    out += _section("RECENT ONE-OFF COURSES (prescribed in the last 30 days; may not have been collected yet):",
                    [line(m) for m in normalise.current_medicines({**meds, "current": []}, day)], 400)
    out += _section("OLDER ONE-OFF COURSES (finished; do not treat as current):",
                    [line(m) for m in normalise.past_medicines(meds, day)], 300)
    out += _section("REPEAT PRESCRIPTIONS:", [f"- {c['name']} (status {c.get('status')}, last issued {c.get('last_issued')})"
                                               for c in data.get("courses", [])], 300)
    appts = data.get("appointments", {"upcoming": [], "past": []})
    label = lambda a: f" ({a['status']})" if (a.get("status") or "").lower() not in _NO_LABEL else ""  # noqa: E731
    out += _section("UPCOMING APPOINTMENTS:", [f"- {a['start']} {a['title']}{label(a)}" for a in appts["upcoming"]], 300)
    out += _section("RECENT APPOINTMENTS:", [f"- {a['start']} {a['title']}{label(a)}" for a in appts["past"][:5]], 450)
    out += _section("THINGS THAT NEED DOING:", [f"- {a['summary']}" for a in data.get("actions", [])], 500)
    notable = [v for v in data.get("test_values", []) if v.get("flag") or "A1c" in v["name"]][:10]
    out += _section("NOTABLE TEST VALUES (out of range or HbA1c; earlier values in brackets):",
                    [f"- {v['name']}: {v['value']:g} {v.get('unit') or ''}".rstrip()
                     + (f" [{v['range']}]" if v.get("range") else "") + (f" {v['flag'].upper()}" if v.get("flag") else "")
                     + (" (earlier " + ", ".join(f"{p['value']:g}" for p in v["previous"][:3]) + ")" if v.get("previous") else "")
                     for v in notable], 900)
    out += _section("TEST RESULTS (newest first):",
                    [f"- {(r.get('date') or '')[:10]} {r.get('description')}: {_clip(r.get('detail'), 200)}"
                     for r in data.get("test_results", [])[:8]], 1500)
    out += _section("MESSAGES (newest first):",
                    [f"- {(x.get('date') or '')[:10]} from {x.get('sender')} ({'read' if x.get('read') else 'unread'}): "
                     f"{_clip(x.get('body'), 200)}" for x in data.get("messages", [])[:2]], 450)
    out += _section("LETTERS AND DOCUMENTS (newest first):",
                    [f"- {(d.get('date') or '')[:10]} {d['name']}: {_clip(d['text'], 250)}"
                     for d in [d for d in data.get("documents", []) if d.get("text")][:2]], 500)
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
