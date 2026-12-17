"""Binary sensors for Milwaukee ONE-KEY BLE tracking tags."""
from __future__ import annotations

import datetime as dt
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

LAST_HEARD_STEP = dt.timedelta(seconds=30)


@dataclass(frozen=True, kw_only=True)
class OneKeyBinarySensorDescription(BinarySensorEntityDescription):
    """Describe a Milwaukee ONE-KEY binary sensor entity."""

    value_fn: Callable[[OneKeyTagState], bool | None]
    # Comes from the tag's motion counter, so only exists with the owner key.
    needs_owner_key: bool = False


BINARY_SENSORS: tuple[OneKeyBinarySensorDescription, ...] = (
    OneKeyBinarySensorDescription(
        key="moving",
        translation_key="moving",
        needs_owner_key=True,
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
        MilwaukeeOneKeyBinarySensor(coordinator, desc)
        for desc in BINARY_SENSORS
        if coordinator.has_owner_key or not desc.needs_owner_key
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
    _last_heard: dt.datetime | None = None

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value_fn(self.coordinator.state)

    @property
    def extra_state_attributes(self) -> dict[str, str] | None:
        """When the tag was last heard, for the card. Kept out of history.

        A moving tag is heard every few seconds. Moving this value on every
        advert would write a state row each time, so while the tag is in range
        it only moves every 30 seconds. When the tag goes away the exact time is
        shown, since the state changes then anyway.
        """
        if self.entity_description.key != "in_range":
            return None
        state = self.coordinator.state
        seen = state.last_seen
        if seen is None:
            return None
        shown = self._last_heard
        if (
            not state.in_range
            or shown is None
            or seen < shown
            or seen - shown >= LAST_HEARD_STEP
        ):
            self._last_heard = shown = seen
        return {"last_heard": shown.isoformat()}
