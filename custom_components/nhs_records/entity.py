"""What every NHS Records entity shares: one device per linked person."""
from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import NhsCoordinator

if TYPE_CHECKING:
    from . import NhsConfigEntry


class NhsEntity(CoordinatorEntity[NhsCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: NhsCoordinator, entry: NhsConfigEntry, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=f"NHS {entry.title}",
                                            manufacturer="NHS")
