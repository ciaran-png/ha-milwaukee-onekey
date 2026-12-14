"""The Milwaukee ONE-KEY BLE integration."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_VERSION
from .coordinator import MilwaukeeOneKeyCoordinator

type MilwaukeeOneKeyConfigEntry = ConfigEntry[MilwaukeeOneKeyCoordinator]

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SENSOR,
]


async def async_setup_entry(
    hass: HomeAssistant, entry: MilwaukeeOneKeyConfigEntry
) -> bool:
    """Set up Milwaukee ONE-KEY from a config entry."""
    coordinator = MilwaukeeOneKeyCoordinator(hass, entry)
    await coordinator.async_start()
    entry.runtime_data = coordinator
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await coordinator.async_stop()
        raise
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(
    hass: HomeAssistant, entry: MilwaukeeOneKeyConfigEntry
) -> None:
    """Apply options in place without duplicating the coordinator's GATT lock."""
    entry.runtime_data.apply_options()


async def async_unload_entry(
    hass: HomeAssistant, entry: MilwaukeeOneKeyConfigEntry
) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_stop()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Clean up persisted Store file when entry is deleted."""
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()
