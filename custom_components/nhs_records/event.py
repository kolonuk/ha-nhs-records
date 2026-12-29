"""An event for each new hospital letter, for automations such as a phone notification."""
from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import NhsConfigEntry
from .coordinator import NhsCoordinator
from .entity import NhsEntity

NEW_LETTER = "new_letter"


async def async_setup_entry(hass: HomeAssistant, entry: NhsConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    if entry.runtime_data.drdoctor_on:
        async_add_entities([NewLetterEvent(entry.runtime_data, entry)])


class NewLetterEvent(NhsEntity, EventEntity):
    _attr_name = "DrDoctor new"
    _attr_icon = "mdi:email-alert-outline"
    _attr_event_types = [NEW_LETTER]

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry) -> None:
        super().__init__(coordinator, entry, "drdoctor_new_letter")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._announce()  # letters found by the refresh that ran before this entity existed

    @callback
    def _handle_coordinator_update(self) -> None:
        self._announce()
        super()._handle_coordinator_update()

    @callback
    def _announce(self) -> None:
        for letter in self.coordinator.take_new_letters():
            # The letter's text stays out of the event, because events are kept in Home Assistant's history.
            self._trigger_event(NEW_LETTER, {k: letter[k] for k in ("date", "name", "hospital")})
            self.async_write_ha_state()
