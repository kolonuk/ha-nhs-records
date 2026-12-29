"""One event for every new message or letter, wherever it came from, for automations such as a phone notification."""
from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import NhsConfigEntry
from .coordinator import NhsCoordinator
from .entity import NhsEntity


async def async_setup_entry(hass: HomeAssistant, entry: NhsConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([NewMessageEvent(entry.runtime_data, entry)])


class NewMessageEvent(NhsEntity, EventEntity):
    _attr_name = "New message or letter"
    _attr_icon = "mdi:email-alert-outline"
    _attr_event_types = ["message", "letter"]

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry) -> None:
        super().__init__(coordinator, entry, "new_message")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._announce()  # what was found by the refresh that ran before this entity existed

    @callback
    def _handle_coordinator_update(self) -> None:
        self._announce()
        super()._handle_coordinator_update()

    @callback
    def _announce(self) -> None:
        for m in self.coordinator.take_new():
            # The text stays out of the event, because events are kept in Home Assistant's history.
            self._trigger_event(m["kind"], {k: m[k] for k in ("source", "sender", "title", "date")})
            self.async_write_ha_state()
