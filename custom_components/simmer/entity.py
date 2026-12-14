"""What every Simmer entity shares: one device for the household."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SimmerCoordinator


class SimmerEntity(CoordinatorEntity[SimmerCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: SimmerCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.unique_id or entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id or entry.entry_id)},
            name="Simmer",
            manufacturer="Simmer",
            model=entry.title,
            sw_version=(coordinator.data or {}).get("version"),
            configuration_url=coordinator.client.url,
            entry_type=DeviceEntryType.SERVICE,
        )
