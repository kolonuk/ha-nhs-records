"""One calendar per person: GP appointments and test results."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import NhsConfigEntry
from .const import DOMAIN
from .coordinator import NhsCoordinator
from .sensor import to_datetime


async def async_setup_entry(hass: HomeAssistant, entry: NhsConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([NhsCalendar(entry.runtime_data, entry)])


def build_events(data: dict[str, Any]) -> list[CalendarEvent]:
    events: list[CalendarEvent] = []
    for a in data["appointments"]["upcoming"] + data["appointments"]["past"]:
        start = to_datetime(a["start"])
        if not start:
            continue
        end = to_datetime(a["end"]) or start + timedelta(minutes=10)
        cancelled = (a.get("status") or "").lower() == "cancelled"
        summary = a["title"] or "Appointment"
        note = "No longer in your NHS App appointments." if a.get("source") == "reminder" else a["session"]
        events.append(CalendarEvent(start=start, end=end, summary=f"Cancelled: {summary}" if cancelled else summary,
                                    location=a["location"], description=note))
    for r in data["test_results"]:
        parsed = dt_util.parse_datetime(r["date"]) if r["date"] else None
        if not parsed:
            continue
        day: date = parsed.date()
        events.append(CalendarEvent(start=day, end=day + timedelta(days=1),
                                    summary=f"Test result: {r['description']}", description=r["detail"]))
    return events


def _start_as_datetime(event: CalendarEvent) -> datetime:
    s = event.start
    return s if isinstance(s, datetime) else datetime.combine(s, datetime.min.time(), dt_util.get_default_time_zone())


class NhsCalendar(CoordinatorEntity[NhsCoordinator], CalendarEntity):
    _attr_has_entity_name = True
    _attr_name = "Health calendar"
    _attr_icon = "mdi:calendar-heart"

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_calendar"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=f"NHS {entry.title}",
                                            manufacturer="NHS")

    @property
    def event(self) -> CalendarEvent | None:
        """The next appointment (or the one happening now); results are history, not 'next'."""
        now = dt_util.now()
        upcoming = [e for e in build_events(self.coordinator.data)
                    if isinstance(e.start, datetime) and e.end_datetime_local >= now]
        return min(upcoming, key=_start_as_datetime) if upcoming else None

    async def async_get_events(self, hass: HomeAssistant, start_date: datetime, end_date: datetime) -> list[CalendarEvent]:
        return [e for e in build_events(self.coordinator.data)
                if e.start_datetime_local < end_date and e.end_datetime_local > start_date]
