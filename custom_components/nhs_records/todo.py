"""A to-do list per person: things that need doing, worked out from the record. Ticking a message marks it read."""
from __future__ import annotations

from homeassistant.components.todo import TodoItem, TodoItemStatus, TodoListEntity, TodoListEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import NhsConfigEntry
from .const import DOMAIN
from .coordinator import NhsCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: NhsConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([NhsTodo(entry.runtime_data, entry)])


class NhsTodo(CoordinatorEntity[NhsCoordinator], TodoListEntity):
    """Items appear and disappear as the NHS record changes. Ticking one off marks a message read on the NHS
    side, and hides anything else (a prescription you have collected, an appointment you have rebooked)."""

    _attr_has_entity_name = True
    _attr_name = "To do"
    _attr_icon = "mdi:clipboard-check-outline"
    _attr_supported_features = TodoListEntityFeature.UPDATE_TODO_ITEM

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_todo"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=f"NHS {entry.title}",
                                            manufacturer="NHS")

    @property
    def todo_items(self) -> list[TodoItem]:
        return [TodoItem(uid=a["uid"], summary=a["summary"], description=a.get("description"),
                         status=TodoItemStatus.NEEDS_ACTION) for a in self.coordinator.data["actions"]]

    async def async_update_todo_item(self, item: TodoItem) -> None:
        if item.status == TodoItemStatus.COMPLETED:
            await self.coordinator.async_complete_action(item.uid)
