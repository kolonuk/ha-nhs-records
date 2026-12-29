"""NHS Records: link NHS App accounts and expose their records in Home Assistant."""
from __future__ import annotations

from pathlib import Path

from homeassistant.components import panel_custom
from homeassistant.components.frontend import async_remove_panel
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .const import DOMAIN
from .coordinator import NhsCoordinator
from .device import remove_device

PLATFORMS = ["sensor", "calendar", "todo", "button", "event"]
_DRDOCTOR_ENTITIES = (("sensor", "drdoctor_letters"), ("sensor", "drdoctor_latest_letter"), ("event", "drdoctor_new_letter"))
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PANEL_PATH = "nhs-records"
STATIC_URL = "/nhs_records_static"
_PANEL_KEY = f"{DOMAIN}_panel"

type NhsConfigEntry = ConfigEntry[NhsCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "frontend"), cache_headers=False)])

    def entry_for(call: ServiceCall) -> NhsConfigEntry:
        entity = er.async_get(hass).async_get(call.data["entity_id"])
        entry = hass.config_entries.async_get_entry(entity.config_entry_id) if entity and entity.platform == DOMAIN else None
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            raise ServiceValidationError("Choose an entity from a loaded NHS Records person")
        return entry

    async def preview_ai_prompt(call: ServiceCall) -> ServiceResponse:
        return await entry_for(call).runtime_data.async_preview_prompt()

    async def mark_message_read(call: ServiceCall) -> None:
        message_id = call.data.get("message_id")
        await entry_for(call).runtime_data.async_mark_messages_read([message_id] if message_id else None)

    hass.services.async_register(DOMAIN, "mark_message_read", mark_message_read, schema=vol.Schema(
        {vol.Required("entity_id"): cv.entity_id, vol.Optional("message_id"): cv.string}))
    hass.services.async_register(DOMAIN, "preview_ai_prompt", preview_ai_prompt, supports_response=SupportsResponse.ONLY,
                                 schema=vol.Schema({vol.Required("entity_id"): cv.entity_id}))
    return True


async def _ensure_panel(hass: HomeAssistant) -> None:
    if hass.data.get(_PANEL_KEY):
        return
    version = (await async_get_integration(hass, DOMAIN)).version  # busts the browser cache after an update
    await panel_custom.async_register_panel(
        hass, webcomponent_name="nhs-records-panel", frontend_url_path=PANEL_PATH,
        module_url=f"{STATIC_URL}/nhs-records-panel.js?v={version}", sidebar_title="NHS",
        sidebar_icon="mdi:heart-pulse", require_admin=False)
    hass.data[_PANEL_KEY] = True


async def async_setup_entry(hass: HomeAssistant, entry: NhsConfigEntry) -> bool:
    coordinator = NhsCoordinator(hass, entry)
    # Saved state first: the first refresh needs the ticked-off to-do items, or they come back after a restart.
    await coordinator.async_load_state()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    if not coordinator.drdoctor_on:
        registry = er.async_get(hass)
        for platform, key in _DRDOCTOR_ENTITIES:  # turned off: remove them rather than leave them unavailable
            if entity_id := registry.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{key}"):
                registry.async_remove(entity_id)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await _ensure_panel(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NhsConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    others = [e for e in hass.config_entries.async_entries(DOMAIN)
              if e.entry_id != entry.entry_id and e.state is ConfigEntryState.LOADED]
    if unloaded and not others and hass.data.pop(_PANEL_KEY, None):
        async_remove_panel(hass, PANEL_PATH)
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: NhsConfigEntry) -> None:
    """Delete everything kept for this person: the device cookie and the cached record."""
    from homeassistant.helpers.storage import Store

    await remove_device(hass, entry.entry_id)
    for name in ("details", "documents", "ai", "state"):
        await Store(hass, 1, f"{DOMAIN}_{entry.entry_id}_{name}").async_remove()
