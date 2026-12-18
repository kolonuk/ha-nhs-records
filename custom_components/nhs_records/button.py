"""A button to ask the chosen AI for a plain-English review of the record."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import NhsConfigEntry
from .const import DOMAIN
from .coordinator import NhsCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: NhsConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([NhsAiReviewButton(entry.runtime_data, entry), NhsMarkReadButton(entry.runtime_data, entry)])


class NhsAiReviewButton(CoordinatorEntity[NhsCoordinator], ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Review with AI"
    _attr_icon = "mdi:robot-outline"

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_ai_review_button"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=f"NHS {entry.title}",
                                            manufacturer="NHS")

    @property
    def available(self) -> bool:
        return super().available and bool(self.coordinator.ai_entity) and not self.coordinator.ai_busy

    async def async_press(self) -> None:
        await self.coordinator.async_ai_review()


class NhsMarkReadButton(CoordinatorEntity[NhsCoordinator], ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Mark all messages as read"
    _attr_icon = "mdi:email-check-outline"

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_mark_read_button"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=f"NHS {entry.title}",
                                            manufacturer="NHS")

    @property
    def available(self) -> bool:
        return super().available and any(not m["read"] for m in self.coordinator.data["messages"])

    async def async_press(self) -> None:
        await self.coordinator.async_mark_messages_read()
