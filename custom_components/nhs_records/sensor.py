"""Test-result sensors: one pair per linked person."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import NhsConfigEntry
from .const import DOMAIN
from .coordinator import NhsCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: NhsConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    async_add_entities([TestResultsSensor(c, entry), LatestTestResultSensor(c, entry)])


class _Base(CoordinatorEntity[NhsCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry, key: str, name: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=f"NHS {entry.title}", manufacturer="NHS")

    @property
    def _results(self) -> list[dict[str, Any]]:
        return self.coordinator.data["test_results"]


class TestResultsSensor(_Base):
    # Result lists carry full detail text; keep them out of the recorder database.
    _unrecorded_attributes = frozenset({"results"})

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry) -> None:
        super().__init__(coordinator, entry, "test_results", "Test results")

    @property
    def native_value(self) -> int:
        return len(self._results)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"results": self._results, "updated": self.coordinator.data["updated"]}


class LatestTestResultSensor(_Base):
    _unrecorded_attributes = frozenset({"detail"})

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry) -> None:
        super().__init__(coordinator, entry, "latest_test_result", "Latest test result")

    @property
    def native_value(self) -> str | None:
        return self._results[0]["description"] if self._results else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        latest = self._results[0] if self._results else {}
        return {"date": latest.get("date"), "detail": latest.get("detail")}
