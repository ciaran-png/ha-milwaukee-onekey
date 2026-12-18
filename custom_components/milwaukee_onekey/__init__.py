"""The Milwaukee ONE-KEY BLE integration."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, STORAGE_VERSION
from .coordinator import MilwaukeeOneKeyCoordinator
from .frontend import async_register_card, async_unregister_card

_LOGGER = logging.getLogger(__name__)

type MilwaukeeOneKeyConfigEntry = ConfigEntry[MilwaukeeOneKeyCoordinator]

# Entities that read the tag's motion counter. They need the owner key.
# (platform, unique id suffix); the unique ids are the same as in 0.1.0.
OWNER_KEY_ENTITIES: tuple[tuple[str, str], ...] = (
    ("binary_sensor", "moving"),
    ("sensor", "motion_count"),
    ("sensor", "last_motion"),
)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SENSOR,
]


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Nothing to set up for the whole integration.

    The card is registered from async_setup_entry, not here: Home Assistant
    up to 2026.11 also runs async_setup when a discovered tag is ignored, and
    an ignored tag must not touch the dashboard resources.
    """
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: MilwaukeeOneKeyConfigEntry
) -> bool:
    """Set up Milwaukee ONE-KEY from a config entry."""
    try:
        # Serves the card and adds its resource once a tag exists. Safe to
        # repeat per tag; also puts the resource back if the last tag was
        # removed and a new one added in this run.
        await async_register_card(hass)
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Could not load the card", exc_info=True)
    coordinator = MilwaukeeOneKeyCoordinator(hass, entry)
    if not coordinator.has_owner_key:
        _remove_owner_key_entities(hass, coordinator.address)
    await coordinator.async_start()
    entry.runtime_data = coordinator
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await coordinator.async_stop()
        raise
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


def _remove_owner_key_entities(hass: HomeAssistant, address: str) -> None:
    """Without the owner key there is no motion data, so drop those entities.

    0.1.0 made them for everyone from adverts that never carried motion.
    """
    registry = er.async_get(hass)
    for platform, key in OWNER_KEY_ENTITIES:
        entity_id = registry.async_get_entity_id(platform, DOMAIN, f"{address}_{key}")
        if entity_id is not None:
            registry.async_remove(entity_id)


async def _async_update_listener(
    hass: HomeAssistant, entry: MilwaukeeOneKeyConfigEntry
) -> None:
    """Apply options in place without duplicating the coordinator's GATT lock.

    Adding or clearing the owner key changes which entities exist, so only
    then the entry reloads.
    """
    coordinator = entry.runtime_data
    had_key = coordinator.has_owner_key
    coordinator.apply_options()
    if coordinator.has_owner_key != had_key:
        hass.config_entries.async_schedule_reload(entry.entry_id)


async def async_unload_entry(
    hass: HomeAssistant, entry: MilwaukeeOneKeyConfigEntry
) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_stop()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Clean up the saved Store file. The last tag removed takes the card resource too."""
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()
    await async_unregister_card(hass, entry.entry_id)
