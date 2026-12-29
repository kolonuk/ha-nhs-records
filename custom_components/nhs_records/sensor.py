"""Sensors: one device per linked person, one sensor per kind of record."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import NhsConfigEntry, normalise
from .coordinator import NhsCoordinator
from .entity import NhsEntity


async def async_setup_entry(hass: HomeAssistant, entry: NhsConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    letters = [LettersSensor(c, entry), LatestLetterSensor(c, entry)] if c.drdoctor_on else []
    async_add_entities([
        *letters, TestResultsSensor(c, entry), LatestTestResultSensor(c, entry), NextAppointmentSensor(c, entry),
        MessagesSensor(c, entry), ActionsSensor(c, entry), AiReviewSensor(c, entry), PrescriptionsSensor(c, entry), MedicinesSensor(c, entry),
        DocumentsSensor(c, entry), HeightSensor(c, entry), WeightRecordSensor(c, entry), BmiRecordSensor(c, entry),
        BloodPressureRecordSensor(c, entry), TestValuesSensor(c, entry),
    ])


def to_datetime(value: str | None):
    """NHS appointment times have no time zone; they are in the Home Assistant time zone."""
    parsed = dt_util.parse_datetime(value) if value else None
    if parsed is None:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt_util.get_default_time_zone())


class _Base(NhsEntity, SensorEntity):
    _unrecorded_attributes = frozenset({"items", "upcoming", "past", "detail", "text", "history"})
    kind = ""

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry, key: str, name: str, icon: str) -> None:
        super().__init__(coordinator, entry, key)
        self._attr_name = name
        self._attr_icon = icon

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
        times = [t for a in self._data["appointments"]["upcoming"]
                 if (a.get("status") or "").lower() != "cancelled" and (t := to_datetime(a["start"]))]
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
        """Repeat medicines and one-off courses prescribed in the last 30 days. Older courses have finished."""
        return normalise.current_medicines(self._data["medications"], dt_util.now().date())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {**super().extra_state_attributes, "past": normalise.past_medicines(self._data["medications"], dt_util.now().date())}


class DocumentsSensor(_ListSensor):
    kind = "documents"

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "documents", "Documents", "mdi:file-document-outline")

    @property
    def items(self) -> list[dict[str, Any]]:
        return self._data["documents"]


class LettersSensor(_Base):
    """Hospital letters from DrDoctor. State is how many, or unknown if they have never been read."""

    kind = "letters"

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "drdoctor_letters", "DrDoctor", "mdi:email-newsletter")

    @property
    def native_value(self) -> int | None:
        items = self._data["letters"]["items"]
        return None if items is None else len(items)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        letters = self._data["letters"]
        return {"kind": self.kind, "items": letters["items"] or [], "error": letters["error"], "updated": self._data["updated"]}


class LatestLetterSensor(_Base):
    """The date of the newest hospital letter."""

    kind = "latest_letter"
    _attr_device_class = SensorDeviceClass.DATE

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "drdoctor_latest_letter", "DrDoctor latest", "mdi:email-newsletter")

    @property
    def _latest(self) -> dict[str, Any]:
        return next(iter(self._data["letters"]["items"] or []), {})

    @property
    def native_value(self):
        return dt_util.parse_date(self._latest.get("date") or "")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self._latest.get("name"), "hospital": self._latest.get("hospital"),
                "text": self._latest.get("text")}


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
        if c.ai_busy:
            return "Working"
        return "Failed" if c.ai_error else "Ready" if c.ai_review else "Not yet written"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        return {"kind": self.kind, "enabled": bool(c.ai_entity), "busy": c.ai_busy,
                "text": (c.ai_review or {}).get("text"), "written": (c.ai_review or {}).get("updated"),
                "sensors_without_a_value": (c.ai_review or {}).get("no_value") or [],
                "sensors_without_room": (c.ai_review or {}).get("no_room") or [],
                "error": c.ai_error}


class _Measurement(_Base):
    """A value your GP practice has recorded (height, weight, BMI). History is in the `history` attribute."""

    key = ""
    factor = 1.0

    @property
    def _history(self) -> list[dict[str, Any]]:
        return self._data["measurements"][self.key]

    @property
    def native_value(self) -> float | None:
        return round(self._history[0]["value"] * self.factor, 2) if self._history else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        latest = self._history[0] if self._history else {}
        return {"kind": self.kind, "recorded": latest.get("date"), "history": self._history[:20]}


class HeightSensor(_Measurement):
    kind, key, factor = "height", "height_m", 100.0
    _attr_native_unit_of_measurement = "cm"
    _attr_device_class = SensorDeviceClass.DISTANCE

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "height", "Height (GP record)", "mdi:human-male-height")


class WeightRecordSensor(_Measurement):
    kind, key = "weight_record", "weight_kg"
    _attr_native_unit_of_measurement = "kg"
    _attr_device_class = SensorDeviceClass.WEIGHT

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "weight_record", "Weight (GP record)", "mdi:scale-bathroom")


class BmiRecordSensor(_Measurement):
    kind, key = "bmi_record", "bmi"
    _attr_native_unit_of_measurement = "kg/m\u00b2"

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "bmi_record", "BMI (GP record)", "mdi:human")


class BloodPressureRecordSensor(_Base):
    """The latest blood pressure your GP practice has recorded, as "126/73". Earlier readings are in `history`."""

    kind = "bp_record"
    # A "126/73" state is text, so Home Assistant rejects it if a unit is set.

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "bp_record", "Blood pressure (GP record)", "mdi:heart-pulse")

    @property
    def _history(self) -> list[dict[str, Any]]:
        return self._data["measurements"]["bp"]

    @property
    def native_value(self) -> str | None:
        return f"{self._history[0]['systolic']}/{self._history[0]['diastolic']}" if self._history else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        latest = self._history[0] if self._history else {}
        return {"kind": self.kind, "unit": "mmHg", "systolic": latest.get("systolic"), "diastolic": latest.get("diastolic"),
                "recorded": latest.get("date"), "history": self._history[:20]}


class TestValuesSensor(_ListSensor):
    """Every measured value in the GP record (HbA1c, ferritin, cholesterol...) with its range and earlier values."""

    kind = "test_values"

    def __init__(self, c: NhsCoordinator, e: NhsConfigEntry) -> None:
        super().__init__(c, e, "test_values", "Test values", "mdi:flask-outline")

    @property
    def items(self) -> list[dict[str, Any]]:
        return self._data["test_values"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        out = super().extra_state_attributes
        out["out_of_range"] = sum(1 for v in self.items if v["flag"])
        return out
