"""The NHS "remember this device" cookie, kept in its own file and written the moment it changes.

NHS replaces the cookie on every trusted login and the old one stops working at once. Home Assistant
writes config entry changes to disk a little later, so a cookie kept only in the entry could be lost if
Home Assistant stopped in between, and the person would need a new text message code.
"""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import CONF_DEVICE, DOMAIN


def _store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, str]]:
    return Store(hass, 1, f"{DOMAIN}_{entry_id}_device")


async def load_device(hass: HomeAssistant, entry: ConfigEntry) -> str | None:
    """The newest cookie: the saved file, or the one from setup if nothing has been saved yet."""
    return (await _store(hass, entry.entry_id).async_load() or {}).get("cookie") or entry.data.get(CONF_DEVICE)


async def save_device(hass: HomeAssistant, entry_id: str, cookie: str) -> None:
    await _store(hass, entry_id).async_save({"cookie": cookie})


async def remove_device(hass: HomeAssistant, entry_id: str) -> None:
    await _store(hass, entry_id).async_remove()
