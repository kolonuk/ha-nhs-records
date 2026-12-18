"""Optional AI helper, using whichever Home Assistant AI task entity the user picks (Claude, Ollama, ...).

Used to read scanned documents (OCR) and to write a plain-English review of the record. Off unless an
entity is chosen in the integration's options, because it sends health information to that AI.
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant

MAX_PROMPT_CHARS = 14000
OCR_INSTRUCTIONS = "Transcribe all the text in this image exactly as written. Output only the text, nothing else."
INSTRUCTIONS = (
    "You are helping a person understand their own NHS health record. Using only the information given, write a "
    "short plain-English review: what is new or recent, anything that needs attention or action, and two or three "
    "sensible questions they could ask their GP. Do not diagnose. Do not invent results or facts that are not "
    "given. If something is unclear, say so. Use short paragraphs and bullet points, no headings longer than a few "
    "words. End with the sentence: This is not medical advice."
)


def _clip(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "..."


def build_review_prompt(data: dict[str, Any], today: str, extra: list[tuple[str, str, str]] | None = None) -> str:
    """The record as plain text for the AI to review. Long items are clipped and the whole thing is capped."""
    out = [f"Today is {today}.", "", "TEST RESULTS (newest first):"]
    for r in data.get("test_results", [])[:15]:
        out.append(f"- {(r.get('date') or '')[:10]} {r.get('description')}: {_clip(r.get('detail'), 600)}")
    m = data.get("measurements") or {}
    latest = {k: (m.get(k) or [None])[0] for k in ("height_m", "weight_kg", "bmi")}
    if any(latest.values()):
        out += ["", "MEASUREMENTS RECORDED BY THE GP:"]
        for label, key, unit in (("Height", "height_m", "m"), ("Weight", "weight_kg", "kg"), ("BMI", "bmi", "")):
            if latest[key]:
                out.append(f"- {label} {latest[key]['value']} {unit}".rstrip() + f" ({(latest[key]['date'] or '')[:10]})")
    out += ["", "CURRENT MEDICINES:"]
    meds = data.get("medications", {})
    out += [f"- {m['name']} {'; '.join(m.get('details') or [])}" for m in meds.get("current", []) + meds.get("acute", [])]
    out += ["", "REPEAT PRESCRIPTIONS:"]
    out += [f"- {c['name']} (status {c.get('status')}, last issued {c.get('last_issued')})" for c in data.get("courses", [])]
    appts = data.get("appointments", {"upcoming": [], "past": []})
    out += ["", "UPCOMING APPOINTMENTS:"]
    out += [f"- {a['start']} {a['title']}" for a in appts["upcoming"]]
    out += ["", "RECENT APPOINTMENTS:"]
    out += [f"- {a['start']} {a['title']} {a.get('status') or ''}".rstrip() for a in appts["past"][:6]]
    out += ["", "THINGS THAT NEED DOING:"]
    out += [f"- {a['summary']}" for a in data.get("actions", [])]
    out += ["", "MESSAGES (newest first):"]
    for m in data.get("messages", [])[:5]:
        out.append(f"- {(m.get('date') or '')[:10]} from {m.get('sender')} ({'read' if m.get('read') else 'unread'}): {_clip(m.get('body'), 300)}")
    out += ["", "LETTERS AND DOCUMENTS (newest first):"]
    for d in [d for d in data.get("documents", []) if d.get("text")][:5]:
        out.append(f"- {(d.get('date') or '')[:10]} {d['name']}: {_clip(d['text'], 600)}")
    if extra:
        out += ["", "OTHER HEALTH DATA FROM HOME ASSISTANT (watch, scales, sleep machine):"]
        out += [f"- {name}: {state} {unit}".rstrip() for name, state, unit in extra]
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
