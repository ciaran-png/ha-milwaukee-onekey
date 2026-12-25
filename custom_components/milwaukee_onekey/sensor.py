"""Sensors for Milwaukee ONE-KEY BLE tracking tags."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import datetime as dt
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MilwaukeeOneKeyConfigEntry
from .coordinator import MilwaukeeOneKeyCoordinator
from .entity import MilwaukeeOneKeyEntity
from .models import OneKeyTagState


@dataclass(frozen=True, kw_only=True)
class OneKeySensorDescription(SensorEntityDescription):
    """Describe a Milwaukee ONE-KEY sensor entity."""

    value_fn: Callable[[OneKeyTagState], int | float | str | dt.datetime | None]
    attrs_fn: Callable[[OneKeyTagState], dict[str, Any]] | None = None
    # Comes from the tag's motion counter, so only exists with the owner key.
    needs_owner_key: bool = False


SENSORS: tuple[OneKeySensorDescription, ...] = (
    OneKeySensorDescription(
        key="battery",
        translation_key="battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.battery_pct,
    ),
    OneKeySensorDescription(
        key="nearest_scanner",
        translation_key="nearest_scanner",
        icon="mdi:access-point-network",
        value_fn=lambda s: s.nearest_scanner,
        attrs_fn=lambda s: {"room": s.room} if s.room else {},
    ),
    OneKeySensorDescription(
        key="motion_count",
        translation_key="motion_count",
        needs_owner_key=True,
        icon="mdi:vibrate",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda s: s.motion_count,
    ),
    OneKeySensorDescription(
        key="last_motion",
        translation_key="last_motion",
        needs_owner_key=True,
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:motion-outline",
        value_fn=lambda s: s.last_motion,
    ),
    OneKeySensorDescription(
        key="last_seen",
        translation_key="last_seen",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda s: s.last_seen,
    ),
    OneKeySensorDescription(
        key="sensor_byte",
        translation_key="sensor_byte",
        icon="mdi:chip",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda s: s.sensor_byte,
    ),
    OneKeySensorDescription(
        key="rssi",
        translation_key="rssi",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda s: s.rssi,
        attrs_fn=lambda s: (
            {"calibrated_rssi_1m_dbm": s.calibrated_rssi_1m}
            if s.calibrated_rssi_1m is not None
            else {}
        ),
    ),
)


RING_STATUS_OPTIONS = ["idle", "waiting", "connecting", "ringing", "rang", "failed"]

RING_STATUS = SensorEntityDescription(
    key="ring_status",
    translation_key="ring_status",
    device_class=SensorDeviceClass.ENUM,
    options=RING_STATUS_OPTIONS,
    icon="mdi:bell-badge-outline",
    entity_category=EntityCategory.DIAGNOSTIC,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MilwaukeeOneKeyConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Milwaukee ONE-KEY sensor entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(
                MilwaukeeOneKeySensor(coordinator, desc)
                for desc in SENSORS
                if coordinator.has_owner_key or not desc.needs_owner_key
            ),
            MilwaukeeOneKeyRingStatusSensor(coordinator, RING_STATUS),
        ]
    )


class MilwaukeeOneKeySensor(MilwaukeeOneKeyEntity, SensorEntity):
    """Sensor entity for a Milwaukee ONE-KEY tracking tag."""

    entity_description: OneKeySensorDescription

    def __init__(
        self,
        coordinator: MilwaukeeOneKeyCoordinator,
        desc: OneKeySensorDescription,
    ) -> None:
        super().__init__(coordinator, desc.key)
        self.entity_description = desc

    @property
    def native_value(self) -> int | float | str | dt.datetime | None:
        return self.entity_description.value_fn(self.coordinator.state)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        attrs = self.entity_description.attrs_fn(self.coordinator.state)
        return attrs or None


class MilwaukeeOneKeyRingStatusSensor(MilwaukeeOneKeyEntity, SensorEntity):
    """What Find it is doing right now: waiting for the tag, connecting, ringing, done or failed."""

    def __init__(
        self,
        coordinator: MilwaukeeOneKeyCoordinator,
        desc: SensorEntityDescription,
    ) -> None:
        super().__init__(coordinator, desc.key)
        self.entity_description = desc

    @property
    def native_value(self) -> str:
        return self.coordinator.ring_status

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        changed = self.coordinator.ring_status_changed
        return {"changed": changed.isoformat()} if changed else None
