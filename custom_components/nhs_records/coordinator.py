"""Daily refresh of one person's NHS record."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import date, timedelta
from typing import Any

import aiohttp
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import ai
from . import documents as docs
from . import normalise
from .const import (
    CONF_AI_ENTITY, CONF_AI_SCHEDULE, CONF_DRDOCTOR, CONF_EMAIL, CONF_EXTRA_ENTITIES, CONF_INTERVAL_HOURS, CONF_PASSWORD,
    CONF_THIRD_PARTY, DEFAULT_INTERVAL_HOURS, DOMAIN, SCHEDULE_CHANGED, SCHEDULE_DAILY, SCHEDULE_OFF,
)
from .device import load_device, save_device
from .drdoctor import ID_PREFIX, DrDoctorClient, new_drdoctor_client
from .nhs_client import (
    NhsAuthExpired, NhsBadCredentials, NhsClient, NhsError, NhsNeedsCode, NhsRateLimited, new_client,
)

_LOGGER = logging.getLogger(__name__)
MAX_RESULTS = 50
MAX_DOCUMENT_FETCHES = 25  # per refresh; the rest are picked up on the next one
IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "bmp", "tif", "tiff"}  # only downloaded when an AI can read them
SCAN_KINDS = {"pdf", "png", "jpg", "jpeg"}
MAX_OCR_TRIES = 2
AUTO_REVIEW_TRIES = 6
AUTO_REVIEW_RETRY_SECONDS = 3600
_NO_GP = {"upcoming": [], "past": []}
_NO_LETTERS = {"items": None, "error": None}  # None: not known yet, which is different from no letters
_NO_HOSPITAL = {"upcoming": [], "past": [], "attachments": []}


def _long_date(value: str | None) -> str:
    parsed = dt_util.parse_datetime(value) if value else None
    return f"{parsed.day} {parsed:%B %Y}" if parsed else ""


class NhsCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        hours = entry.options.get(CONF_INTERVAL_HOURS, DEFAULT_INTERVAL_HOURS)
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {entry.title}",
                         update_interval=timedelta(hours=hours))
        self._entry = entry
        self._store: Store[dict[str, str]] = Store(hass, 1, f"{DOMAIN}_{entry.entry_id}_details")
        self._details: dict[str, str] | None = None
        self._doc_store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}_{entry.entry_id}_documents")
        self._doc_cache: dict[str, Any] | None = None
        self._ai_store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}_{entry.entry_id}_ai")
        self.ai_review: dict[str, Any] | None = None
        self.ai_busy = False
        self.ai_error: str | None = None
        self._ocr_queue: list[tuple[str, list[tuple[bytes, str]]]] = []
        self._work_task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._refused: set[str] = set()  # sections the NHS refuses even straight after signing in
        self._review_task: asyncio.Task | None = None
        # Logging in replaces the device cookie, so a refresh and a mark-as-read must never overlap.
        self._login_lock = asyncio.Lock()
        self._state_store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}_{entry.entry_id}_state")
        self._dismissed: set[str] = set()
        self._seen_letters: set[str] | None = None  # None until letters have been listed once
        self._new_letters: list[dict[str, Any]] = []

    @property
    def ai_entity(self) -> str | None:
        return self._entry.options.get(CONF_AI_ENTITY) or None

    @property
    def drdoctor_on(self) -> bool:
        return bool((self._entry.options.get(CONF_THIRD_PARTY) or {}).get(CONF_DRDOCTOR))

    async def _remember_device(self, client: NhsClient | DrDoctorClient, used: str | None) -> None:
        """NHS rotates the device cookie on every trusted login and the old one stops working,
        so the newest value is written to disk straight away, before anything else can fail."""
        new = client.device_cookie
        if new and new != used:
            await save_device(self.hass, self._entry.entry_id, new)

    async def _login(self, client: NhsClient) -> None:
        d = self._entry.data
        # Always the saved value, never one kept in memory: anything else that signs in replaces it.
        device = await load_device(self.hass, self._entry)
        try:
            # send_code=False: a background refresh must never text the account owner.
            await client.begin(d[CONF_EMAIL], d[CONF_PASSWORD], device, send_code=False)
        except NhsNeedsCode as err:
            persistent_notification.async_create(
                self.hass,
                f"NHS login for {self._entry.title} needs a new text message code. Open Settings > Devices & "
                "services > NHS Records and re-authenticate.",
                title="NHS Records", notification_id=f"{DOMAIN}_{self._entry.entry_id}_code")
            raise ConfigEntryAuthFailed("NHS login requires a security code") from err
        except NhsBadCredentials as err:
            raise ConfigEntryAuthFailed("NHS login rejected the stored email or password") from err
        except NhsRateLimited as err:
            raise UpdateFailed("NHS login is limiting requests; will retry at the next refresh") from err
        finally:
            await self._remember_device(client, device)

    async def _async_update_data(self) -> dict[str, Any]:
        async with self._login_lock:
            client = new_client()
            try:
                await self._login(client)
                try:
                    data = await self._fetch(client)
                except NhsAuthExpired:
                    # The session ended partway. Sign in once more rather than keep a day-old section.
                    _LOGGER.debug("the NHS App session ended during a refresh; signing in again")
                    await client.close()
                    client = new_client()
                    await self._login(client)
                    data = await self._fetch(client, last_try=True)
                data["letters"] = await self._letters()
                await self._forget_old_text(data)
                return data
            except (aiohttp.ClientError, NhsError) as err:
                raise UpdateFailed(f"NHS refresh failed: {err}") from err
            finally:
                await client.close()

    async def async_mark_messages_read(self, ids: list[str] | None = None) -> int:
        """Mark NHS App messages as read (all unread ones if no ids are given). Returns how many were changed."""
        unread = [m["id"] for m in (self.data or {}).get("messages", []) if not m["read"]]
        wanted = [i for i in (ids or unread) if i in unread]
        if not wanted:
            return 0
        async with self._login_lock:
            client = new_client()
            try:
                try:
                    await self._login(client)
                except (ConfigEntryAuthFailed, UpdateFailed) as err:
                    raise HomeAssistantError(str(err)) from err
                for message_id in wanted:
                    await client.mark_message_read(message_id)
            except (aiohttp.ClientError, NhsError) as err:
                raise HomeAssistantError(f"Could not mark the message as read: {err}") from err
            finally:
                await client.close()
        msgs, acts = normalise.mark_read(self.data["messages"], self.data["actions"], set(wanted))
        self.async_set_updated_data({**self.data, "messages": msgs, "actions": acts})
        return len(wanted)

    async def async_complete_action(self, uid: str) -> None:
        """Tick an item off the to-do list. A message is marked read on the NHS side; anything else is just hidden."""
        if uid.startswith("message-"):
            await self.async_mark_messages_read([uid.removeprefix("message-")])
            return
        self._dismissed.add(uid)
        await self._save_state()
        self.async_set_updated_data({**self.data, "actions": normalise.without_dismissed(self.data["actions"], {uid})})

    async def _optional(self, name: str, call: Any, shape: Any, previous: Any, last_try: bool) -> Any:
        """An extra section: if it fails, keep what we had rather than losing the GP record."""
        try:
            shaped = shape(await call())
            self._refused.discard(name)
            return shaped
        except NhsAuthExpired as err:
            if not last_try and name not in self._refused:
                raise
            self._refused.add(name)
            _LOGGER.warning("The NHS refused part of the record: %s", err)
            return previous
        except (aiohttp.ClientError, NhsError) as err:
            _LOGGER.warning("Could not refresh part of the NHS record: %s", err)
            return previous

    async def _fetch(self, client: NhsClient, last_try: bool = False) -> dict[str, Any]:
        record = await client.record()
        prev = self.data or {}
        gp = await self._optional("appointments", client.appointments, normalise.appointments, prev.get("gp_appointments", _NO_GP), last_try)
        hospital = await self._optional("hospital", client.hospital, normalise.hospital, prev.get("hospital", _NO_HOSPITAL), last_try)
        messages = await self._optional("messages", client.messages, normalise.messages, prev.get("messages", []), last_try)
        courses = await self._optional("courses", client.courses, normalise.courses, prev.get("courses", []), last_try)
        medications = normalise.medications((record.get("medications") or {}).get("data"))
        # A cancelled appointment drops out of the NHS App's list but the surgery's reminder message remains.
        tz = dt_util.get_default_time_zone()
        listed = normalise.merge_appointments(gp, hospital)
        unlisted = normalise.unlisted_appointments(normalise.reminders(messages, tz), listed, tz)
        appointments = normalise.with_unlisted(listed, unlisted, dt_util.now())
        return {
            "test_results": await self._results(client, record.get("testResults", {}).get("data", [])),
            "medications": medications,
            "measurements": normalise.measurements(record),
            "test_values": normalise.test_values(record),
            "documents": await self._documents(normalise.documents((record.get("documents") or {}).get("data")),
                                               lambda d: self._download(client, d)),
            "gp_appointments": gp,
            "hospital": hospital,
            "appointments": appointments,
            "courses": courses,
            "messages": messages,
            "actions": await self._visible_actions(normalise.actions(
                messages, hospital, today=dt_util.now().date(), medications=medications, unlisted=unlisted)),
            "updated": dt_util.utcnow().isoformat(),
        }

    async def _visible_actions(self, raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The to-do items minus the ones the user has ticked off."""
        kept = normalise.still_dismissed(self._dismissed, raw)
        if kept != self._dismissed:
            self._dismissed = kept
            await self._save_state()
        return normalise.without_dismissed(raw, kept)

    async def _save_state(self) -> None:
        state: dict[str, Any] = {"dismissed": sorted(self._dismissed)}
        if self._seen_letters is not None:
            state["seen_letters"] = sorted(self._seen_letters)
        await self._state_store.async_save(state)

    async def _letters(self) -> dict[str, Any]:
        """Hospital letters from DrDoctor. A failure here is reported on the letters sensor and never loses the
        NHS record. It signs in separately, because the NHS App session does not cover DrDoctor."""
        if not self.drdoctor_on:
            return _NO_LETTERS
        previous = (self.data or {}).get("letters", _NO_LETTERS)
        client = new_drdoctor_client()
        try:
            device = await load_device(self.hass, self._entry)
            try:
                await client.begin(self._entry.data[CONF_EMAIL], self._entry.data[CONF_PASSWORD], device)
            finally:
                await self._remember_device(client, device)
            listed = await client.letters()
            items = await self._documents(listed, lambda d: client.download(d["id"]))
        except Exception as err:  # noqa: BLE001 - whatever goes wrong here must not lose the NHS record
            _LOGGER.warning("Could not refresh DrDoctor letters: %s", err)
            return {"items": previous["items"], "error": str(err) or type(err).__name__}
        finally:
            await client.close()
        await self._note_new_letters(items)
        return {"items": items, "error": None}

    async def _forget_old_text(self, data: dict[str, Any]) -> None:
        """Delete the saved text of documents and letters that are no longer listed. An empty list might be a
        fault at the other end, so it deletes nothing."""
        cache = self._doc_cache or {}
        letters = data["letters"]
        documents = {d["id"] for d in data["documents"]}
        listed = documents | {d["id"] for d in letters["items"] or []}
        gone = [did for did in cache if did not in listed and (
            (not self.drdoctor_on or (letters["items"] and not letters["error"])) if str(did).startswith(ID_PREFIX) else documents)]
        for did in gone:
            del cache[did]
        if gone:
            await self._doc_store.async_save(cache)

    async def _note_new_letters(self, items: list[dict[str, Any]]) -> None:
        known = {d["id"] for d in items} | (self._seen_letters or set())
        if self._seen_letters is not None:  # the letters already there when DrDoctor is turned on are not news
            self._new_letters += [d for d in reversed(items) if d["id"] not in self._seen_letters]
        if known != self._seen_letters:
            self._seen_letters = known
            await self._save_state()

    def take_new_letters(self) -> list[dict[str, Any]]:
        """Letters not announced yet, oldest first. Each is handed out once."""
        new, self._new_letters = self._new_letters, []
        return new

    async def _documents(self, items: list[dict[str, Any]],
                         download: Callable[[dict[str, Any]], Awaitable[bytes]]) -> list[dict[str, Any]]:
        """Attach readable text to each document. Each file is downloaded once and its text cached."""
        if self._doc_cache is None:
            self._doc_cache = await self._doc_store.async_load() or {}
        fetched, changed = 0, False
        out = []
        for d in items:
            did = d["id"]
            if did not in self._doc_cache and fetched < MAX_DOCUMENT_FETCHES and did:
                if (d["extension"] or "").lower() in IMAGE_EXTENSIONS and not self.ai_entity:
                    self._doc_cache[did], changed = {"text": None, "kind": (d["extension"] or "").lower()}, True
                else:
                    try:
                        fetched += 1
                        data = await download(d)
                        content = await self._read(did, data)
                        self._doc_cache[did] = {"text": content.text, "kind": content.kind}
                        changed = True
                    except NhsAuthExpired:
                        raise
                    except Exception:  # noqa: BLE001 - one unreadable document must not lose the whole refresh
                        _LOGGER.debug("could not read a document; will retry next refresh")
            cached = self._doc_cache.get(did, {})
            if (self.ai_entity and not cached.get("text") and cached.get("kind") in SCAN_KINDS
                    and cached.get("ocr_tries", 0) < MAX_OCR_TRIES and fetched < MAX_DOCUMENT_FETCHES
                    and not any(q[0] == did for q in self._ocr_queue)):
                try:
                    fetched += 1
                    content = await self._read(did, await download(d))
                    if content.text:
                        self._doc_cache[did], changed = {"text": content.text, "kind": content.kind}, True
                        cached = self._doc_cache[did]
                except NhsAuthExpired:
                    raise
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("could not download a scan for reading; will retry next refresh")
            out.append({**d, "text": cached.get("text"), "kind": cached.get("kind"), "ocr": bool(cached.get("ocr"))})
        if changed:
            await self._doc_store.async_save(self._doc_cache)
        return out

    @staticmethod
    async def _download(client: NhsClient, d: dict[str, Any]) -> bytes:
        """Open a document the way the website does (to learn its real file type), then download it."""
        kind = await client.document_type(d["id"], d["extension"])
        return await client.download_document(d["id"], kind, f"{d['type'] or 'Document'} added on {_long_date(d['date'])}")

    async def _read(self, did: str, data: bytes) -> docs.Content:
        """Read a document. If only an AI can read it, its pages are kept in memory for the background work, so
        it is not downloaded twice."""
        content = await self.hass.async_add_executor_job(docs.read, data, bool(self.ai_entity))
        if content.pictures and not any(q[0] == did for q in self._ocr_queue):
            self._ocr_queue.append((did, content.pictures))
        return content

    @callback
    def _async_refresh_finished(self) -> None:
        """Home Assistant calls this once the new data is in place, which the review needs."""
        if self.last_update_success:
            self._start_background_work()

    def _start_background_work(self) -> None:
        if not self.ai_entity:
            return
        self._wake.set()
        if self._work_task is None or self._work_task.done():
            self._work_task = self._entry.async_create_background_task(self.hass, self._work(), f"{DOMAIN}_work")

    async def _work(self) -> None:
        """After a refresh: read new scans, then write a review if one is due. The AI may be a computer that is
        switched off at the time, so a failed review is tried again every hour for a while."""
        started = asyncio.Event()

        @callback
        def _set(_hass: HomeAssistant) -> None:
            started.set()

        self._entry.async_on_unload(async_at_started(self.hass, _set))
        await started.wait()  # the AI may not be loaded yet while Home Assistant is starting
        while self._wake.is_set():
            self._wake.clear()
            await self._ocr_worker()
            for attempt in range(AUTO_REVIEW_TRIES):
                if self._wake.is_set() or not await self._review_due() or await self._review():
                    break
                if attempt < AUTO_REVIEW_TRIES - 1:
                    with suppress(TimeoutError):
                        await asyncio.wait_for(self._wake.wait(), AUTO_REVIEW_RETRY_SECONDS)

    async def _review_due(self) -> bool:
        mode = self._entry.options.get(CONF_AI_SCHEDULE, SCHEDULE_CHANGED)
        if mode == SCHEDULE_OFF or not self.data or self.ai_busy:
            return False
        last = self.ai_review
        if not last:
            return True
        written = dt_util.parse_datetime(last["updated"])
        age = dt_util.utcnow() - written if written else timedelta(days=999)
        if mode == SCHEDULE_DAILY:
            return age > timedelta(hours=20)  # under a day, so a daily refresh that drifts is not skipped
        if age >= timedelta(days=7) or normalise.parts_changed(last.get("parts"), normalise.record_parts(self.data)):
            return True
        readings, _ = await self._extra_context()
        return bool({r.name for r in readings if r.unusual} - set(last.get("unusual") or []))

    async def _ocr_worker(self) -> None:
        """Read queued scans one at a time. It is slow (minutes per page on a local model), so it never blocks
        a refresh, and each document is read once and the text kept."""
        while self._ocr_queue and self.ai_entity:
            did, images = self._ocr_queue.pop(0)
            entry = self._doc_cache.setdefault(did, {"text": None, "kind": None})
            try:
                pages = [await ai.ocr_image(self.hass, self.ai_entity, image, mime) for image, mime in images]
                text = "\n\n".join(p for p in pages if p).strip()
                entry.update({"text": text or None, "ocr": bool(text)})
            except Exception as err:  # noqa: BLE001 - AI backends fail in many ways; retry later, a couple of times
                _LOGGER.warning("Could not read a scanned document with the AI: %s", err)
                entry["ocr_tries"] = entry.get("ocr_tries", 0) + 1
            await self._doc_store.async_save(self._doc_cache)
            if self.data:
                self.data["documents"] = self._with_text(self.data["documents"])
                if self.data["letters"]["items"]:
                    self.data["letters"] = {**self.data["letters"], "items": self._with_text(self.data["letters"]["items"])}
                self.async_update_listeners()

    def _with_text(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cache = self._doc_cache or {}
        return [{**d, "text": cache.get(d["id"], {}).get("text"), "ocr": bool(cache.get(d["id"], {}).get("ocr"))}
                for d in items]

    async def async_load_state(self) -> None:
        review = (await self._ai_store.async_load() or {}).get("review")
        self.ai_review = review if review and review.get("text") else None  # an empty answer is not a review
        state = await self._state_store.async_load() or {}
        self._dismissed = set(state.get("dismissed", []))
        self._seen_letters = set(state["seen_letters"]) if "seen_letters" in state else None

    async def async_ai_review(self) -> None:
        """Ask the chosen AI for a plain-English review of the record now (runs in the background)."""
        if not self.ai_entity or not self.data or self.ai_busy:
            return
        self.ai_busy = True
        self.async_update_listeners()
        self._review_task = self._entry.async_create_background_task(self.hass, self._review(), f"{DOMAIN}_review")

    async def _extra_context(self) -> tuple[list[ai.Reading], list[str]]:
        """The other Home Assistant sensors chosen for the review (watch, scales, sleep machine), each with its
        recent days from the long-term statistics so the AI can see trends, not just a snapshot. Also returns the
        names of the chosen sensors that have no value at the moment."""
        chosen = self._entry.options.get(CONF_EXTRA_ENTITIES) or []
        ids = [e for e in chosen if self.hass.states.get(e)]
        history: dict[str, list[tuple[date, float]]] = {}
        totals: set[str] = set()
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.statistics import statistics_during_period

            start = dt_util.as_utc(dt_util.now() - timedelta(days=130))
            rows = await get_instance(self.hass).async_add_executor_job(
                statistics_during_period, self.hass, start, None, set(ids), "day", None, {"mean", "change"})
            for entity_id, items in rows.items():
                kind = "mean" if any(r.get("mean") is not None for r in items) else "change"
                if kind == "change":
                    totals.add(entity_id)
                history[entity_id] = [(dt_util.as_local(dt_util.utc_from_timestamp(r["start"] / 1000 if r["start"] > 1e11 else r["start"])).date(), r[kind])
                                      for r in items if r.get(kind) is not None]
        except Exception:  # noqa: BLE001 - history is a bonus; fall back to current values
            _LOGGER.debug("could not read sensor history for the AI review", exc_info=True)
        out, missing = [], [e for e in chosen if e not in ids]
        today = dt_util.now().date()
        for entity_id in ids:
            state = self.hass.states.get(entity_id)
            if state is None or state.state in ("unknown", "unavailable", "None", ""):
                missing.append(state.name if state else entity_id)
                continue
            out.append(ai.read_series(state.name, state.attributes.get("unit_of_measurement") or "", state.state,
                                      history.get(entity_id, []), today, entity_id in totals))
        return out, missing

    async def async_preview_prompt(self) -> dict[str, Any]:
        """Exactly what the next review would send, with anything worth fixing. Nothing is sent to the AI."""
        readings, missing = await self._extra_context()
        tokens = ai.context_tokens(self.hass, self.ai_entity) if self.ai_entity else ai.DEFAULT_CONTEXT_TOKENS
        limit = ai.prompt_chars(tokens)
        prompt, left_out = ai.build_review(self.data, dt_util.now().date().isoformat(), readings, limit)
        issues = [f"{name}: no value at the moment, so it is not sent" for name in missing]
        issues += [f"{name}: left out, because there is no room" for name in left_out]
        issues += [f"{r.name}: {r.problem}" for r in readings if r.problem and r.name not in left_out]
        if "..." in prompt:
            issues.append("Some lists or long texts were shortened to fit. A bigger context window makes more room")
        if not self.ai_entity:
            issues.insert(0, "No AI helper is chosen, so no review is written")
        return {"prompt": f"{ai.INSTRUCTIONS}\n\n{prompt}", "record_characters": len(prompt), "record_limit": limit,
                "context_tokens": tokens, "issues": issues}

    async def _review(self) -> bool:
        """Write a review. Thinking models can use up the context window before they answer and return nothing, so
        a second try sends a shorter prompt. A good earlier review is never replaced by an empty one."""
        self.ai_busy = True
        self.async_update_listeners()
        try:
            data = self.data
            readings, missing = await self._extra_context()
            tokens = ai.context_tokens(self.hass, self.ai_entity)
            size = ai.prompt_chars(tokens)
            text, left_out = "", []
            for limit in (size, max(ai.SMALLEST_PROMPT_CHARS, size * 2 // 3)):
                prompt, left_out = ai.build_review(data, dt_util.now().date().isoformat(), readings, limit)
                text = await ai.generate_text(self.hass, self.ai_entity, "NHS record review", f"{ai.INSTRUCTIONS}\n\n{prompt}")
                if text:
                    break
            if not text:
                self.ai_error = "The AI returned an empty answer twice."
                _LOGGER.warning("The AI review came back empty twice")
                return False
            self.ai_review = {"text": text, "updated": dt_util.utcnow().isoformat(), "parts": normalise.record_parts(data),
                              "unusual": [r.name for r in readings if r.unusual], "no_value": missing, "no_room": left_out,
                              "context_tokens": tokens, "prompt_chars": len(prompt)}
            self.ai_error = None
            await self._ai_store.async_save({"review": self.ai_review})
            return True
        except Exception as err:  # noqa: BLE001 - AI backends fail in many ways
            self.ai_error = f"The AI review failed: {err}"
            _LOGGER.warning("The AI review failed: %s", err)
            return False
        finally:
            self.ai_busy = False
            self.async_update_listeners()

    async def _results(self, client: NhsClient, raw: list[dict]) -> list[dict]:
        """Normalise results, newest first, attaching cached detail text (fetched once per id)."""
        if self._details is None:
            self._details = await self._store.async_load() or {}
        changed = False
        out = []
        for item in raw:
            rid = item["id"]
            if rid not in self._details:
                try:
                    self._details[rid] = await client.test_result_detail(rid)
                    changed = True
                except NhsAuthExpired:
                    raise
                except Exception:  # noqa: BLE001 - one bad detail must not lose the whole refresh
                    _LOGGER.debug("could not fetch detail for a test result; will retry next refresh")
            date = item.get("date")
            out.append({"id": rid, "date": date.get("value") if isinstance(date, dict) else date,
                        "description": item.get("description"),
                        "detail": normalise.html_to_text(self._details.get(rid)) or None})
        if changed:
            await self._store.async_save(self._details)
        out.sort(key=lambda r: r["date"] or "", reverse=True)
        return out[:MAX_RESULTS]
