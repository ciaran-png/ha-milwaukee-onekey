"""Serve the ONE-KEY tag card from the integration and load it on every dashboard."""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

CARD_FILE = Path(__file__).parent / "frontend" / "milwaukee-tag-card.js"
CARD_URL = f"/{DOMAIN}/frontend/milwaukee-tag-card.js"
_REGISTERED = f"{DOMAIN}_card_registered"


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


async def async_register_card(hass: HomeAssistant) -> None:
    """Register the card once per Home Assistant run. Safe to call again."""
    if hass.data.get(_REGISTERED):
        return
    hass.data[_REGISTERED] = True
    integration = await async_get_integration(hass, DOMAIN)
    digest = await hass.async_add_executor_job(_file_hash, CARD_FILE)
    try:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(CARD_URL, str(CARD_FILE), True)]
        )
    except RuntimeError:
        _LOGGER.debug("Card path %s was already registered", CARD_URL)
    add_extra_js_url(hass, f"{CARD_URL}?v={integration.version}-{digest}")
