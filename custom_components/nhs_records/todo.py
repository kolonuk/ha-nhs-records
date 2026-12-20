"""A to-do list per person: things that need doing, worked out from the record. Ticking a message marks it read."""
from __future__ import annotations

from homeassistant.components.todo import TodoItem, TodoItemStatus, TodoListEntity, TodoListEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import NhsConfigEntry
from .coordinator import NhsCoordinator
from .entity import NhsEntity


async def async_setup_entry(hass: HomeAssistant, entry: NhsConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([NhsTodo(entry.runtime_data, entry)])


class NhsTodo(NhsEntity, TodoListEntity):
    """Items appear and disappear as the NHS record changes. Ticking one off marks a message read on the NHS
    side, and hides anything else (a prescription you have collected, an appointment you have rebooked)."""

    _attr_name = "To do"
    _attr_icon = "mdi:clipboard-check-outline"
    _attr_supported_features = TodoListEntityFeature.UPDATE_TODO_ITEM

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry) -> None:
        super().__init__(coordinator, entry, "todo")

    @property
    def todo_items(self) -> list[TodoItem]:
        return [TodoItem(uid=a["uid"], summary=a["summary"], description=a.get("description"),
                         status=TodoItemStatus.NEEDS_ACTION) for a in self.coordinator.data["actions"]]

    async def async_update_todo_item(self, item: TodoItem) -> None:
        if item.status == TodoItemStatus.COMPLETED:
            await self.coordinator.async_complete_action(item.uid)
