"""The add-card step in a real config flow, Bluetooth faked. Values are invented."""
from __future__ import annotations

from unittest.mock import patch

import pytest

pytest.importorskip("homeassistant")

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from .conftest import make_info

DOMAIN = "milwaukee_onekey"
FLOW = "custom_components.milwaukee_onekey.config_flow"


@pytest.fixture(autouse=True)
def _no_entry_setup():
    with patch("custom_components.milwaukee_onekey.async_setup_entry", return_value=True):
        yield


def _choices(choices):
    async def fake(hass):
        return choices

    return patch(f"{FLOW}.async_dashboard_choices", fake)


async def _confirm(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=make_info()
    )
    assert result["step_id"] == "bluetooth_confirm"
    return await hass.config_entries.flow.async_configure(result["flow_id"], {})


async def test_confirm_then_card_step_then_card_added(hass) -> None:
    seen = []

    async def fake_finish(hass_, result, key, card_type):
        seen.append((key, card_type, result["result"].entry_id))
        result["description"] = "ready_card"
        return result

    with _choices([("wall", "Wall"), ("lovelace", "Home")]), patch(f"{FLOW}.async_finish_card", fake_finish):
        form = await _confirm(hass)
        assert form["type"] is FlowResultType.FORM and form["step_id"] == "add_card"
        assert form["last_step"] is True
        schema = form["data_schema"].schema
        (key,) = schema
        assert key.default() == "lovelace"
        assert [o["value"] for o in schema[key].config["options"]] == ["wall", "lovelace", "not_now"]
        done = await hass.config_entries.flow.async_configure(form["flow_id"], {"dashboard": "wall"})
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["description"] == "ready_card"
    assert done["data"] == {"address": "60:F0:AA:00:00:01", "tag_id_hex": "aabbcc"}
    assert not done["options"]
    assert seen == [("wall", "custom:milwaukee-tag-card", done["result"].entry_id)]


async def test_no_dashboard_that_qualifies_skips_the_step(hass) -> None:
    with _choices([]):
        done = await _confirm(hass)
    assert done["type"] is FlowResultType.CREATE_ENTRY and done["description"] == "ready"


async def test_listing_dashboards_failing_never_stops_setup(hass) -> None:
    async def boom(hass_):
        raise RuntimeError("store locked")

    with patch(f"{FLOW}.async_dashboard_choices", boom):
        done = await _confirm(hass)
    assert done["type"] is FlowResultType.CREATE_ENTRY and done["description"] == "ready"


async def test_not_now_keeps_the_plain_done_screen(hass) -> None:
    with _choices([("lovelace", "Home")]):
        form = await _confirm(hass)
        done = await hass.config_entries.flow.async_configure(form["flow_id"], {"dashboard": "not_now"})
    assert done["type"] is FlowResultType.CREATE_ENTRY and done["description"] == "ready"


async def test_adding_the_card_failing_never_fails_setup(hass) -> None:
    async def boom(*_a):
        raise RuntimeError("anything")

    with _choices([("lovelace", "Home")]), patch(f"{FLOW}.async_finish_card", boom):
        form = await _confirm(hass)
        done = await hass.config_entries.flow.async_configure(form["flow_id"], {"dashboard": "lovelace"})
    assert done["type"] is FlowResultType.CREATE_ENTRY and done["description"] == "ready"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
