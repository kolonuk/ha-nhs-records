"""Daily refresh of one person's NHS record."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, timedelta
from typing import Any

import aiohttp
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import ai
from . import documents as docs
from . import normalise
from .const import (
    CONF_AI_ENTITY, CONF_EXTRA_ENTITIES, CONF_EMAIL, CONF_INTERVAL_HOURS, CONF_PASSWORD, DEFAULT_INTERVAL_HOURS, DOMAIN,
)
from .device import load_device, save_device
from .nhs_client import (
    NhsAuthExpired, NhsBadCredentials, NhsClient, NhsError, NhsNeedsCode, NhsRateLimited, new_client,
)

_LOGGER = logging.getLogger(__name__)
MAX_RESULTS = 50
MAX_DOCUMENT_FETCHES = 25  # per refresh; the rest are picked up on the next one
IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "bmp", "tif", "tiff"}  # only downloaded when an AI can read them
SCAN_KINDS = {"pdf", "png", "jpg", "jpeg"}
MAX_OCR_TRIES = 2
_NO_GP = {"upcoming": [], "past": []}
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
        self._ocr_task: asyncio.Task | None = None
        self._review_task: asyncio.Task | None = None
        # Logging in replaces the device cookie, so a refresh and a mark-as-read must never overlap.
        self._login_lock = asyncio.Lock()
        self._state_store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}_{entry.entry_id}_state")
        self._dismissed: set[str] = set()
        self._device: str | None = None

    @property
    def ai_entity(self) -> str | None:
        return self._entry.options.get(CONF_AI_ENTITY) or None

    async def _remember_device(self, client: NhsClient) -> None:
        """NHS rotates the device cookie on every trusted login and the old one stops working,
        so the newest value is written to disk straight away, before anything else can fail."""
        new = client.device_cookie
        if new and new != self._device:
            self._device = new
            await save_device(self.hass, self._entry.entry_id, new)

    async def _login(self, client: NhsClient) -> None:
        d = self._entry.data
        if self._device is None:
            self._device = await load_device(self.hass, self._entry)
        try:
            # send_code=False: a background refresh must never text the account owner.
            await client.begin(d[CONF_EMAIL], d[CONF_PASSWORD], self._device, send_code=False)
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
            await self._remember_device(client)

    async def _async_update_data(self) -> dict[str, Any]:
        async with self._login_lock:
            client = new_client()
            try:
                await self._login(client)
                data = await self._fetch(client)
                self._start_background_work()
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
        await self._state_store.async_save({"dismissed": sorted(self._dismissed)})
        self.async_set_updated_data({**self.data, "actions": normalise.without_dismissed(self.data["actions"], {uid})})

    async def _optional(self, call: Any, shape: Any, previous: Any) -> Any:
        """An extra section: if it fails, keep what we had rather than losing the GP record."""
        try:
            return shape(await call())
        except (aiohttp.ClientError, NhsError) as err:
            _LOGGER.warning("Could not refresh part of the NHS record: %s", err)
            return previous

    async def _fetch(self, client: NhsClient) -> dict[str, Any]:
        record = await client.record()
        prev = self.data or {}
        gp = await self._optional(client.appointments, normalise.appointments, prev.get("gp_appointments", _NO_GP))
        hospital = await self._optional(client.hospital, normalise.hospital, prev.get("hospital", _NO_HOSPITAL))
        messages = await self._optional(client.messages, normalise.messages, prev.get("messages", []))
        courses = await self._optional(client.courses, normalise.courses, prev.get("courses", []))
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
            "documents": await self._documents(client, normalise.documents((record.get("documents") or {}).get("data"))),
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
            await self._state_store.async_save({"dismissed": sorted(kept)})
        return normalise.without_dismissed(raw, kept)

    async def _documents(self, client: NhsClient, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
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
                        data = await self._download(client, d)
                        self._doc_cache[did] = {"text": docs.extract_text(data), "kind": docs.sniff(data)}
                        changed = True
                        self._queue_scan(did, data)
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
                    self._queue_scan(did, await self._download(client, d))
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

    def _queue_scan(self, did: str, data: bytes) -> None:
        """Keep the pictures of a scanned document so an AI can read them later without another NHS login."""
        if not self.ai_entity or docs.sniff(data) not in SCAN_KINDS:
            return
        kind = docs.sniff(data)
        images = docs.pdf_page_images(data) if kind == "pdf" else [(data, "image/png" if kind == "png" else "image/jpeg")]
        if images and not any(q[0] == did for q in self._ocr_queue):
            self._ocr_queue.append((did, images))

    def _start_background_work(self) -> None:
        if self._ocr_queue and (self._ocr_task is None or self._ocr_task.done()):
            self._ocr_task = self._entry.async_create_background_task(self.hass, self._ocr_worker(), f"{DOMAIN}_ocr")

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
                self.data["documents"] = [{**d, "text": self._doc_cache.get(d["id"], {}).get("text"),
                                           "ocr": bool(self._doc_cache.get(d["id"], {}).get("ocr"))}
                                          for d in self.data["documents"]]
                self.async_update_listeners()

    async def async_load_state(self) -> None:
        review = (await self._ai_store.async_load() or {}).get("review")
        self.ai_review = review if review and review.get("text") else None  # an empty answer is not a review
        self._dismissed = set((await self._state_store.async_load() or {}).get("dismissed", []))

    async def async_ai_review(self) -> None:
        """Ask the chosen AI for a plain-English review of the record (runs in the background)."""
        if not self.ai_entity or not self.data or self.ai_busy:
            return
        self.ai_busy = True
        self.async_update_listeners()
        prompt = ai.build_review_prompt(self.data, today=dt_util.now().date().isoformat(), extra=await self._extra_context())
        self._review_task = self._entry.async_create_background_task(self.hass, self._review(prompt), f"{DOMAIN}_review")

    async def _extra_context(self) -> list[str]:
        """The other Home Assistant sensors chosen for the review (watch, scales, sleep machine), each with its
        last few days from the long-term statistics so the AI can see trends, not just a snapshot."""
        ids = [e for e in self._entry.options.get(CONF_EXTRA_ENTITIES) or [] if self.hass.states.get(e)]
        history: dict[str, list[tuple[date, float]]] = {}
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.statistics import statistics_during_period

            start = dt_util.as_utc(dt_util.now() - timedelta(days=130))
            rows = await get_instance(self.hass).async_add_executor_job(
                statistics_during_period, self.hass, start, None, set(ids), "day", None, {"mean"})
            for entity_id, items in rows.items():
                history[entity_id] = [(dt_util.as_local(dt_util.utc_from_timestamp(r["start"] / 1000 if r["start"] > 1e11 else r["start"])).date(), r["mean"])
                                      for r in items if r.get("mean") is not None]
        except Exception:  # noqa: BLE001 - history is a bonus; fall back to current values
            _LOGGER.debug("could not read sensor history for the AI review", exc_info=True)
        out = []
        today = dt_util.now().date()
        for entity_id in ids:
            state = self.hass.states.get(entity_id)
            if state.state in ("unknown", "unavailable", "None", ""):
                continue
            out.append(ai.describe_series(state.name, state.attributes.get("unit_of_measurement") or "", state.state,
                                          history.get(entity_id, []), today))
        return out

    async def _review(self, prompt: str) -> None:
        # Some local models (Ollama gemma4 with thinking on) sometimes return an empty answer with no error
        # after a long reasoning pass, so ask again once before giving up. A good earlier review is never
        # replaced by an empty one.
        try:
            text = ""
            for _attempt in range(2):
                text = await ai.generate_text(self.hass, self.ai_entity, "NHS record review", f"{ai.INSTRUCTIONS}\n\n{prompt}")
                if text:
                    break
            if text:
                self.ai_review = {"text": text, "updated": dt_util.utcnow().isoformat()}
                self.ai_error = None
                await self._ai_store.async_save({"review": self.ai_review})
            else:
                self.ai_error = "The AI returned an empty answer twice. Try again."
                _LOGGER.warning("The AI review came back empty twice")
        except Exception as err:  # noqa: BLE001
            self.ai_error = f"The AI review failed: {err}"
            _LOGGER.warning("The AI review failed: %s", err)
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
