"""Base entity for Milwaukee ONE-KEY BLE."""
from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DEFAULT_MODEL, DOMAIN, MANUFACTURER
from .coordinator import MilwaukeeOneKeyCoordinator


class MilwaukeeOneKeyEntity(CoordinatorEntity[MilwaukeeOneKeyCoordinator]):
    """Common base entity for Milwaukee ONE-KEY tracking tags."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: MilwaukeeOneKeyCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.address}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.address)},
            connections={(CONNECTION_BLUETOOTH, coordinator.address)},
            name=coordinator.state.name,
            manufacturer=MANUFACTURER,
            model=DEFAULT_MODEL,
            sw_version=coordinator.state.fw_version,
        )

    @property
    def available(self) -> bool:
        """Entities remain available from Store persistence across 60-90 s beacons."""
        return True
