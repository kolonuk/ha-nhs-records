"""Daily refresh of one person's NHS record."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import aiohttp
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import documents as docs
from . import normalise
from .const import CONF_DEVICE, CONF_EMAIL, CONF_INTERVAL_HOURS, CONF_PASSWORD, DEFAULT_INTERVAL_HOURS, DOMAIN
from .nhs_client import (
    NhsAuthExpired, NhsBadCredentials, NhsClient, NhsError, NhsNeedsCode, NhsRateLimited, new_client,
)

_LOGGER = logging.getLogger(__name__)
MAX_RESULTS = 50
MAX_DOCUMENT_FETCHES = 25  # per refresh; the rest are picked up on the next one
IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "bmp", "tif", "tiff"}  # can't be read as text, so never downloaded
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

    def _remember_device(self, client: NhsClient) -> None:
        """NHS rotates the device cookie on every trusted login and the old one stops working,
        so the newest value is stored straight away, before anything else can fail."""
        new = client.device_cookie
        if new and new != self._entry.data.get(CONF_DEVICE):
            self.hass.config_entries.async_update_entry(self._entry, data={**self._entry.data, CONF_DEVICE: new})

    async def _async_update_data(self) -> dict[str, Any]:
        d = self._entry.data
        client = new_client()
        try:
            try:
                # send_code=False: a background refresh must never text the account owner.
                await client.begin(d[CONF_EMAIL], d[CONF_PASSWORD], d.get(CONF_DEVICE), send_code=False)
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
                self._remember_device(client)
            return await self._fetch(client)
        except (aiohttp.ClientError, NhsError) as err:
            raise UpdateFailed(f"NHS refresh failed: {err}") from err
        finally:
            await client.close()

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
        return {
            "test_results": await self._results(client, record.get("testResults", {}).get("data", [])),
            "medications": normalise.medications((record.get("medications") or {}).get("data")),
            "documents": await self._documents(client, normalise.documents((record.get("documents") or {}).get("data"))),
            "gp_appointments": gp,
            "hospital": hospital,
            "appointments": normalise.merge_appointments(gp, hospital),
            "courses": await self._optional(client.courses, normalise.courses, prev.get("courses", [])),
            "messages": messages,
            "actions": normalise.actions(messages, hospital, today=dt_util.now().date()),
            "updated": dt_util.utcnow().isoformat(),
        }

    async def _documents(self, client: NhsClient, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Attach readable text to each document. Each file is downloaded once and its text cached."""
        if self._doc_cache is None:
            self._doc_cache = await self._doc_store.async_load() or {}
        fetched, changed = 0, False
        out = []
        for d in items:
            did = d["id"]
            if did not in self._doc_cache and fetched < MAX_DOCUMENT_FETCHES and did:
                if (d["extension"] or "").lower() in IMAGE_EXTENSIONS:
                    self._doc_cache[did], changed = {"text": None, "kind": (d["extension"] or "").lower()}, True
                else:
                    try:
                        fetched += 1
                        kind = await client.document_type(did, d["extension"])
                        label = f"{d['type'] or 'Document'} added on {_long_date(d['date'])}"
                        data = await client.download_document(did, kind, label)
                        self._doc_cache[did] = {"text": docs.extract_text(data), "kind": docs.sniff(data)}
                        changed = True
                    except NhsAuthExpired:
                        raise
                    except Exception:  # noqa: BLE001 - one unreadable document must not lose the whole refresh
                        _LOGGER.debug("could not read a document; will retry next refresh")
            cached = self._doc_cache.get(did, {})
            out.append({**d, "text": cached.get("text"), "kind": cached.get("kind")})
        if changed:
            await self._doc_store.async_save(self._doc_cache)
        return out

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
