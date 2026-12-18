"""Speaker ring and status sync buttons for Milwaukee ONE-KEY BLE tags."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MilwaukeeOneKeyConfigEntry
from .coordinator import MilwaukeeOneKeyCoordinator
from .entity import MilwaukeeOneKeyEntity


@dataclass(frozen=True, kw_only=True)
class OneKeyButtonDescription(ButtonEntityDescription):
    """Describe a Milwaukee ONE-KEY action button."""

    press_fn: Callable[[MilwaukeeOneKeyCoordinator], Awaitable[None]]


BUTTONS: tuple[OneKeyButtonDescription, ...] = (
    OneKeyButtonDescription(
        key="ring_tone_1",
        translation_key="ring_tone_1",
        device_class=ButtonDeviceClass.IDENTIFY,
        icon="mdi:volume-high",
        press_fn=lambda c: c.async_ring_tag(1),
    ),
    OneKeyButtonDescription(
        key="ring_tone_2",
        translation_key="ring_tone_2",
        icon="mdi:bell-ring-outline",
        press_fn=lambda c: c.async_ring_tag(2),
    ),
    OneKeyButtonDescription(
        key="ring_tone_3",
        translation_key="ring_tone_3",
        icon="mdi:bullhorn-outline",
        press_fn=lambda c: c.async_ring_tag(3),
    ),
    OneKeyButtonDescription(
        key="sync_telemetry",
        translation_key="sync_telemetry",
        icon="mdi:sync",
        entity_category=EntityCategory.DIAGNOSTIC,
        press_fn=lambda c: c.async_sync_telemetry(),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MilwaukeeOneKeyConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Milwaukee ONE-KEY buttons."""
    coordinator = entry.runtime_data
    async_add_entities(
        MilwaukeeOneKeyButton(coordinator, desc) for desc in BUTTONS
    )


class MilwaukeeOneKeyButton(MilwaukeeOneKeyEntity, ButtonEntity):
    """Button entity to ring the built-in speaker or sync tag firmware/status."""

    entity_description: OneKeyButtonDescription

    def __init__(
        self,
        coordinator: MilwaukeeOneKeyCoordinator,
        desc: OneKeyButtonDescription,
    ) -> None:
        super().__init__(coordinator, desc.key)
        self.entity_description = desc

    async def async_press(self) -> None:
        await self.entity_description.press_fn(self.coordinator)
