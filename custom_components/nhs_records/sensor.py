"""Sensors: one device per linked person, one sensor per kind of record."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import NhsConfigEntry
from .const import DOMAIN
from .coordinator import NhsCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: NhsConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    async_add_entities([
        TestResultsSensor(c, entry), LatestTestResultSensor(c, entry), NextAppointmentSensor(c, entry),
        MessagesSensor(c, entry), ActionsSensor(c, entry), AiReviewSensor(c, entry), PrescriptionsSensor(c, entry), MedicinesSensor(c, entry),
        DocumentsSensor(c, entry),
    ])


def to_datetime(value: str | None):
    """NHS appointment times have no time zone; they are in the Home Assistant time zone."""
    parsed = dt_util.parse_datetime(value) if value else None
    if parsed is None:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt_util.get_default_time_zone())


class _Base(CoordinatorEntity[NhsCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({"items", "upcoming", "past", "detail", "text"})
    kind = ""

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry, key: str, name: str, icon: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_name = name
        self._attr_icon = icon
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=f"NHS {entry.title}",
                                            manufacturer="NHS")

    @property
    def _data(self) -> dict[str, Any]:
        return self.coordinator.data


class _ListSensor(_Base):
    """State is how many items there are; the items themselves are in the `items` attribute."""

    @property
    def items(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    @property
    def native_value(self) -> int:
        return len(self.items)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"kind": self.kind, "items": self.items, "updated": self._data["updated"]}


class TestResultsSensor(_ListSensor):
    kind = "test_results"

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "test_results", "Test results", "mdi:test-tube")

    @property
    def items(self) -> list[dict[str, Any]]:
        return self._data["test_results"]


class LatestTestResultSensor(_Base):
    kind = "latest_test_result"

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "latest_test_result", "Latest test result", "mdi:test-tube")

    @property
    def native_value(self) -> str | None:
        results = self._data["test_results"]
        return results[0]["description"] if results else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        latest = self._data["test_results"][0] if self._data["test_results"] else {}
        return {"kind": self.kind, "date": latest.get("date"), "detail": latest.get("detail")}


class NextAppointmentSensor(_Base):
    kind = "appointments"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "next_appointment", "Next appointment", "mdi:calendar-clock")

    @property
    def native_value(self):
        times = [t for a in self._data["appointments"]["upcoming"] if (t := to_datetime(a["start"]))]
        return min(times) if times else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        a = self._data["appointments"]
        return {"kind": self.kind, "upcoming": a["upcoming"], "past": a["past"]}


class PrescriptionsSensor(_ListSensor):
    kind = "prescriptions"

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "repeat_prescriptions", "Repeat prescriptions", "mdi:pill")

    @property
    def items(self) -> list[dict[str, Any]]:
        return self._data["courses"]


class MedicinesSensor(_ListSensor):
    kind = "medicines"

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "medicines", "Current medicines", "mdi:medication")

    @property
    def items(self) -> list[dict[str, Any]]:
        m = self._data["medications"]
        return m["current"] + m["acute"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {**super().extra_state_attributes, "past": self._data["medications"]["past"]}


class DocumentsSensor(_ListSensor):
    kind = "documents"

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "documents", "Documents", "mdi:file-document-outline")

    @property
    def items(self) -> list[dict[str, Any]]:
        return self._data["documents"]


class MessagesSensor(_Base):
    """Messages from your GP surgery and hospitals. State is how many are unread."""

    kind = "messages"

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "messages", "Unread messages", "mdi:email-outline")

    @property
    def native_value(self) -> int:
        return sum(1 for m in self._data["messages"] if not m["read"])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"kind": self.kind, "items": self._data["messages"], "updated": self._data["updated"]}


class ActionsSensor(_ListSensor):
    """Things that need doing; the same list as the to-do entity, handy for automations."""

    kind = "actions"

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "actions", "Actions needed", "mdi:clipboard-alert-outline")

    @property
    def items(self) -> list[dict[str, Any]]:
        return self._data["actions"]


class AiReviewSensor(_Base):
    """The AI's plain-English review of the record. The text is in the `text` attribute."""

    kind = "ai_review"

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "ai_review", "AI review", "mdi:robot-outline")

    @property
    def native_value(self) -> str:
        c = self.coordinator
        if not c.ai_entity:
            return "Off"
        return "Working" if c.ai_busy else "Ready" if c.ai_review else "Not yet written"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        return {"kind": self.kind, "enabled": bool(c.ai_entity), "busy": c.ai_busy,
                "text": (c.ai_review or {}).get("text"), "written": (c.ai_review or {}).get("updated")}
