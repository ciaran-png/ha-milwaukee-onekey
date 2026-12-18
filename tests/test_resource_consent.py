"""The card resource is added only by a tag the user actually added.

A tag that is only discovered, rejected, already added, ignored, or never
added in the Add dialog must leave Settings > Dashboards > Resources alone.
Home Assistant up to 2026.11 ran async_setup when the user pressed Ignore
(core PR 191256 stopped that in 2026.12) and never calls async_remove_entry
for an ignored entry, so nothing may be written there either.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("homeassistant")

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component

from .conftest import OTHER_ADDRESS, TAG_ADDRESS, make_info

DOMAIN = "milwaukee_onekey"
CARD_REGISTERED = f"{DOMAIN}_card_registered"
CARD_PATH = f"/{DOMAIN}/frontend/milwaukee-tag-card.js"


class FakeResources:
    """Storage-mode dashboard resources, as the lovelace integration keeps them."""

    def __init__(self) -> None:
        self.items: list[dict] = [{"id": "theirs", "res_type": "module", "url": "/local/other.js"}]
        self._next = 0

    async def async_get_info(self) -> dict:
        return {"resources": len(self.items)}

    def async_items(self) -> list[dict]:
        return list(self.items)

    async def async_create_item(self, data: dict) -> dict:
        self._next += 1
        item = {"id": f"r{self._next}", **data}
        self.items.append(item)
        return item

    async def async_update_item(self, item_id: str, data: dict) -> dict:
        for item in self.items:
            if item["id"] == item_id:
                item.update(data)
                return item
        raise KeyError(item_id)

    async def async_delete_item(self, item_id: str) -> None:
        self.items = [item for item in self.items if item["id"] != item_id]

    def card_items(self) -> list[dict]:
        return [item for item in self.items if item["url"].split("?")[0] == CARD_PATH]


@pytest.fixture
def resources(hass) -> FakeResources:
    res = FakeResources()
    hass.data["lovelace"] = SimpleNamespace(resource_mode="storage", resources=res, dashboards={})
    return res


def _untouched(hass, resources: FakeResources) -> None:
    assert resources.card_items() == []
    assert [item["id"] for item in resources.items] == ["theirs"]
    assert CARD_REGISTERED not in hass.data
    hass.data["test_extra_js"].assert_not_called()
    hass.http.async_register_static_paths.assert_not_called()


async def _add_tag(hass, fake_bt, address: str = TAG_ADDRESS):
    fake_bt.heard = [make_info(address=address, age=1)]
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_BLUETOOTH},
        data=make_info(address=address),
    )
    assert result["step_id"] == "bluetooth_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = hass.config_entries.async_get_entry(result["result"].entry_id)
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def test_discovery_and_the_add_dialog_never_touch_resources(
    hass, fake_bt, resources
) -> None:
    """Every way a setup dialog can open, stop or be closed writes nothing."""
    flow = hass.config_entries.flow
    # Not a ONE-KEY tag.
    result = await flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_BLUETOOTH},
        data=make_info(payload=bytes.fromhex("ffff")),
    )
    assert result["reason"] == "not_supported"
    # Discovered, shown, then closed without adding.
    result = await flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=make_info()
    )
    assert result["step_id"] == "bluetooth_confirm"
    flow.async_abort(result["flow_id"])
    # Add dialog with a tag heard: the first call shows the confirm, then closed.
    fake_bt.heard = [make_info(age=1)]
    result = await flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["step_id"] == "bluetooth_confirm"
    flow.async_abort(result["flow_id"])
    # Add dialog with nothing heard: it searches, hears nothing and stops.
    fake_bt.heard = []
    result = await flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    await hass.async_block_till_done()
    result = await flow.async_configure(result["flow_id"])
    assert result["reason"] == "no_devices_found"
    # Add dialog with no Bluetooth at all.
    fake_bt.scanners = 0
    result = await flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["reason"] == "no_bluetooth"
    await hass.async_block_till_done()
    _untouched(hass, resources)


async def test_ignore_adds_no_resource(hass, fake_bt, resources) -> None:
    """Ignore on the Discovered card loads the integration but writes nothing."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_IGNORE},
        data={"unique_id": TAG_ADDRESS, "title": "ONE-KEY tag BBCC"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    # The tests run a core that no longer loads an integration for an ignored
    # entry; the minimum supported release still does, so do what it does.
    assert await async_setup_component(hass, DOMAIN, {})
    assert DOMAIN in hass.config.components
    _untouched(hass, resources)

    # The ignored tag found again is already handled, still nothing written.
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=make_info()
    )
    assert result["reason"] == "already_configured"
    await hass.async_block_till_done()
    _untouched(hass, resources)


async def test_a_real_tag_adds_it_once_and_the_last_one_removes_it(
    hass, fake_bt, resources
) -> None:
    first = await _add_tag(hass, fake_bt)
    assert len(resources.card_items()) == 1
    second = await _add_tag(hass, fake_bt, OTHER_ADDRESS)
    assert len(resources.card_items()) == 1
    hass.data["test_extra_js"].assert_not_called()

    assert (await hass.config_entries.async_remove(first.entry_id))["require_restart"] is False
    await hass.async_block_till_done()
    assert len(resources.card_items()) == 1
    await hass.config_entries.async_remove(second.entry_id)
    await hass.async_block_till_done()
    assert resources.card_items() == []
    assert [item["id"] for item in resources.items] == ["theirs"]


async def test_an_ignored_tag_does_not_keep_the_resource(hass, fake_bt, resources) -> None:
    """Removing the last real tag removes the resource even with a tag ignored."""
    await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_IGNORE},
        data={"unique_id": OTHER_ADDRESS, "title": "ONE-KEY tag BBCD"},
    )
    entry = await _add_tag(hass, fake_bt)
    assert len(resources.card_items()) == 1
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert resources.card_items() == []
