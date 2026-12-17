"""Diagnostics for Milwaukee ONE-KEY tags."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant

from . import MilwaukeeOneKeyConfigEntry
from .const import CONF_OWNER_KEY

TO_REDACT = {CONF_ADDRESS, CONF_OWNER_KEY, "tag_id_hex", "title", "name", "nearest_scanner"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: MilwaukeeOneKeyConfigEntry
) -> dict[str, Any]:
    """Return diagnostics with the address, tag id, owner key and names removed."""
    coordinator = entry.runtime_data
    state = coordinator.state.to_store()
    state.update(
        {
            "name": coordinator.state.name,
            "in_range": coordinator.state.in_range,
            "is_moving": coordinator.state.is_moving,
            "rssi": coordinator.state.rssi,
            "nearest_scanner": coordinator.state.nearest_scanner,
        }
    )
    return {
        "entry": async_redact_data(
            {
                "title": entry.title,
                "version": entry.version,
                "minor_version": entry.minor_version,
                "data": dict(entry.data),
                "options": dict(entry.options),
            },
            TO_REDACT,
        ),
        "presence_timeout_s": coordinator.presence_timeout_s,
        "owner_key_set": coordinator._owner_key is not None,  # noqa: SLF001
        "ring_status": coordinator.ring_status,
        "state": async_redact_data(state, TO_REDACT),
    }
