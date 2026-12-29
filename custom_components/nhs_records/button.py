"""A button to ask the chosen AI for a plain-English review of the record."""
from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import NhsConfigEntry
from .coordinator import NhsCoordinator
from .entity import NhsEntity


async def async_setup_entry(hass: HomeAssistant, entry: NhsConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([NhsAiReviewButton(entry.runtime_data, entry), NhsMarkReadButton(entry.runtime_data, entry)])


class NhsAiReviewButton(NhsEntity, ButtonEntity):
    _attr_name = "Review with AI"
    _attr_icon = "mdi:robot-outline"

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry) -> None:
        super().__init__(coordinator, entry, "ai_review_button")
        self._attr_extra_state_attributes: dict[str, Any] = {"kind": "ai_review_button"}  # how the page finds it

    @property
    def available(self) -> bool:
        return super().available and bool(self.coordinator.ai_entity) and not self.coordinator.ai_busy

    async def async_press(self) -> None:
        await self.coordinator.async_ai_review()


class NhsMarkReadButton(NhsEntity, ButtonEntity):
    _attr_name = "Mark all messages as read"
    _attr_icon = "mdi:email-check-outline"

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry) -> None:
        super().__init__(coordinator, entry, "mark_read_button")

    @property
    def available(self) -> bool:
        return super().available and any(not m["read"] for m in self.coordinator.data["messages"])

    async def async_press(self) -> None:
        await self.coordinator.async_mark_messages_read()
