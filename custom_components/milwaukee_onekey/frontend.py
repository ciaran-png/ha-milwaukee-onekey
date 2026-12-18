"""Serve the ONE-KEY tag card from the integration folder.

The card is one plain JavaScript file, served as a static file. In storage
resource mode it is a dashboard resource, which the frontend reads when a
page first opens a dashboard, so a page that was open during setup still gets
it. In YAML resource mode it falls back to the extra module hook (see
card_setup.py). The URL carries the version and a short file hash so browsers
drop old copies after an update.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .card_setup import async_remove_resource, async_use_resource
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

CARD_FILE = Path(__file__).parent / "frontend" / "milwaukee-tag-card.js"
CARD_URL = f"/{DOMAIN}/frontend/milwaukee-tag-card.js"
CARD_TYPE = "custom:milwaukee-tag-card"
_REGISTERED = f"{DOMAIN}_card_registered"
_LOCK = f"{DOMAIN}_card_lock"
_URL = f"{DOMAIN}_card_url"


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


async def async_register_card(hass: HomeAssistant) -> None:
    """Serve the card and make sure dashboards load it.

    Safe to call often: only from each entry's setup, so nothing is written
    to the dashboard resources until a tag has been added. Never from a setup
    dialog or from async_setup, which also runs for an ignored tag. Storage
    resource mode gets one resource entry; YAML resource mode, or any
    failure, falls back to the extra module hook.
    """
    lock: asyncio.Lock = hass.data.setdefault(_LOCK, asyncio.Lock())
    async with lock:
        how = hass.data.get(_REGISTERED)
        if how == "extra":
            return
        if how is None:
            try:
                digest = await hass.async_add_executor_job(_file_hash, CARD_FILE)
            except OSError:
                _LOGGER.warning("The ONE-KEY tag card file is missing, so the card is not offered")
                hass.data[_REGISTERED] = "extra"
                return
            try:
                await hass.http.async_register_static_paths(
                    [StaticPathConfig(CARD_URL, str(CARD_FILE), True)]
                )
            except RuntimeError:
                _LOGGER.debug("Card path %s was already registered", CARD_URL)
            integration = await async_get_integration(hass, DOMAIN)
            hass.data[_URL] = f"{CARD_URL}?v={integration.version}-{digest}"
        url: str = hass.data[_URL]
        try:
            as_resource = await async_use_resource(hass, url)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Could not add the card as a dashboard resource", exc_info=True)
            as_resource = False
        if as_resource:
            hass.data[_REGISTERED] = "resource"
            return
        if how == "resource":
            # Already loading as a resource this run; the hook too would load it twice.
            return
        add_extra_js_url(hass, url)
        hass.data[_REGISTERED] = "extra"


async def async_unregister_card(hass: HomeAssistant, removed_entry_id: str) -> None:
    """Remove the card resource when the last tag is removed.

    Ignored tags do not count: they never added the resource.
    """
    others = [
        e
        for e in hass.config_entries.async_entries(DOMAIN, include_ignore=False)
        if e.entry_id != removed_entry_id
    ]
    if not others and hass.data.get(_REGISTERED) != "extra":
        await async_remove_resource(hass, CARD_URL)
