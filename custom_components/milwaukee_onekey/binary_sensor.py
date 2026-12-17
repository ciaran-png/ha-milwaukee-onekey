"""Binary sensors for Milwaukee ONE-KEY BLE tracking tags."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MilwaukeeOneKeyConfigEntry
from .coordinator import MilwaukeeOneKeyCoordinator
from .entity import MilwaukeeOneKeyEntity
from .models import OneKeyTagState


@dataclass(frozen=True, kw_only=True)
class OneKeyBinarySensorDescription(BinarySensorEntityDescription):
    """Describe a Milwaukee ONE-KEY binary sensor entity."""

    value_fn: Callable[[OneKeyTagState], bool | None]


BINARY_SENSORS: tuple[OneKeyBinarySensorDescription, ...] = (
    OneKeyBinarySensorDescription(
        key="moving",
        translation_key="moving",
        device_class=BinarySensorDeviceClass.MOVING,
        value_fn=lambda s: s.is_moving,
    ),
    OneKeyBinarySensorDescription(
        key="in_range",
        translation_key="in_range",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.in_range,
    ),
    OneKeyBinarySensorDescription(
        key="activated",
        translation_key="activated",
        icon="mdi:check-decagram-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.is_activated,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MilwaukeeOneKeyConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Milwaukee ONE-KEY binary sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        MilwaukeeOneKeyBinarySensor(coordinator, desc) for desc in BINARY_SENSORS
    )


class MilwaukeeOneKeyBinarySensor(MilwaukeeOneKeyEntity, BinarySensorEntity):
    """Binary sensor entity for a Milwaukee ONE-KEY tracking tag."""

    entity_description: OneKeyBinarySensorDescription

    def __init__(
        self,
        coordinator: MilwaukeeOneKeyCoordinator,
        desc: OneKeyBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator, desc.key)
        self.entity_description = desc

    _unrecorded_attributes = frozenset({"last_heard"})

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value_fn(self.coordinator.state)

    @property
    def extra_state_attributes(self) -> dict[str, str] | None:
        """When the tag was last heard, for the card. Kept out of history."""
        if self.entity_description.key != "in_range":
            return None
        seen = self.coordinator.state.last_seen
        return {"last_heard": seen.isoformat()} if seen else None
