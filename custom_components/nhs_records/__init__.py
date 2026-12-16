"""NHS Records: link NHS App accounts and expose their records in Home Assistant."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .coordinator import NhsCoordinator

PLATFORMS = ["sensor"]

type NhsConfigEntry = ConfigEntry[NhsCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: NhsConfigEntry) -> bool:
    coordinator = NhsCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NhsConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
