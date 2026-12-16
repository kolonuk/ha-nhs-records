"""Daily refresh of one person's NHS record, with silent session renewal."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import aiohttp
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import NhsApi, NhsAuthExpired
from .const import (
    CONF_STATE, CONF_EMAIL, CONF_INTERVAL_HOURS, CONF_PASSWORD, CONF_SIDECAR_URL,
    DEFAULT_INTERVAL_HOURS, DOMAIN,
)

MAX_RESULTS = 50
from .login_client import SidecarLogin, SidecarUnavailable

_LOGGER = logging.getLogger(__name__)


class NhsCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        hours = entry.options.get(CONF_INTERVAL_HOURS, DEFAULT_INTERVAL_HOURS)
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {entry.title}",
                         update_interval=timedelta(hours=hours))
        self._entry = entry
        self._store: Store[dict[str, str]] = Store(hass, 1, f"{DOMAIN}_{entry.entry_id}_details")
        self._details: dict[str, str] | None = None

    async def _fetch(self, state: dict) -> dict[str, Any]:
        api = NhsApi(async_get_clientsession(self.hass), state)
        record = await api.record()
        try:
            appointments = await api.appointments()
        except aiohttp.ClientError:
            appointments = {}  # hospital appointments are optional; keep the GP data
        return {
            "test_results": await self._results(api, record.get("testResults", {}).get("data", [])),
            "appointments": appointments,
            "updated": dt_util.utcnow().isoformat(),
        }

    async def _results(self, api: NhsApi, raw: list[dict]) -> list[dict]:
        """Normalise results, newest first, attaching cached detail text (fetched once per id)."""
        if self._details is None:
            self._details = await self._store.async_load() or {}
        changed = False
        out = []
        for item in raw:
            rid = item["id"]
            if rid not in self._details:
                try:
                    self._details[rid] = await api.test_result_detail(rid)
                    changed = True
                except NhsAuthExpired:
                    raise
                except Exception:  # noqa: BLE001 - one bad detail must not lose the whole refresh
                    _LOGGER.debug("could not fetch detail for a test result; will retry next refresh")
            date = item.get("date")
            out.append({
                "id": rid,
                "date": date.get("value") if isinstance(date, dict) else date,
                "description": item.get("description"),
                "detail": self._details.get(rid),
            })
        if changed:
            await self._store.async_save(self._details)
        out.sort(key=lambda r: r["date"] or "", reverse=True)
        return out[:MAX_RESULTS]

    async def _renew(self) -> dict:
        """One login attempt via the sidecar. Password only when the device is still trusted."""
        d = self._entry.data
        login = SidecarLogin(async_get_clientsession(self.hass), d[CONF_SIDECAR_URL])
        try:
            res = await login.start(d[CONF_EMAIL], d[CONF_PASSWORD], d.get(CONF_STATE))
        except SidecarUnavailable as err:
            raise UpdateFailed(f"NHS login service unavailable: {err}") from err
        status = res["status"]
        if status == "ok":
            self.hass.config_entries.async_update_entry(
                self._entry, data={**d, CONF_STATE: res["state"]}
            )
            return res["state"]
        if status == "needs_code":
            persistent_notification.async_create(
                self.hass,
                f"NHS login for {self._entry.title} needs a new text message code. "
                "Open Settings > Devices & services > NHS Records and select Reconfigure/Re-authenticate.",
                title="NHS Records",
                notification_id=f"{DOMAIN}_{self._entry.entry_id}_code",
            )
            raise ConfigEntryAuthFailed("NHS login requires a security code")
        if status == "rate_limited":
            raise UpdateFailed(res.get("message") or "NHS login rate limited; wait 15 minutes")
        raise ConfigEntryAuthFailed("NHS login rejected the stored email or password")

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self._fetch(self._entry.data[CONF_STATE])
        except NhsAuthExpired:
            pass
        state = await self._renew()
        try:
            return await self._fetch(state)
        except NhsAuthExpired as err:
            raise UpdateFailed("NHS session rejected straight after login") from err
