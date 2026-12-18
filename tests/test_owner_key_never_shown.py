"""The saved owner key never goes to the browser, and the settings form keeps, replaces or forgets it."""
from __future__ import annotations

import json
import logging
from unittest.mock import patch

import pytest

pytest.importorskip("homeassistant")

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.data_entry_flow import _BaseFlowManagerView
from homeassistant.helpers.selector import TextSelectorType

from .conftest import TAG_ADDRESS

DOMAIN = "milwaukee_onekey"
SAVED = "0011223344556677"
NEW = "8899aabbccddeeff"


@pytest.fixture(autouse=True)
def _no_entry_setup():
    with patch(
        "custom_components.milwaukee_onekey.async_setup_entry", return_value=True
    ):
        yield


async def _entry(hass, options=None, data_key=None):
    data = {"address": TAG_ADDRESS, "tag_id_hex": "aabbcc"}
    if data_key is not None:
        data["owner_key"] = data_key
    entry = config_entries.ConfigEntry(
        version=1, minor_version=1, domain=DOMAIN, title="ONE-KEY tag BBCC",
        data=data, source="bluetooth", unique_id=TAG_ADDRESS,
        options=options if options is not None else {},
        discovery_keys={}, subentries_data=None,
    )
    await hass.config_entries.async_add(entry)
    return entry


async def _open(hass, entry, flow_kind):
    if flow_kind == "options":
        manager = hass.config_entries.options
        result = await manager.async_init(entry.entry_id)
    else:
        manager = hass.config_entries.flow
        result = await manager.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
        )
    assert result["type"] is FlowResultType.FORM
    return manager, result


def _sent_to_browser(result) -> str:
    """Everything the frontend gets for a form, through Home Assistant's own serializer."""
    shown = _BaseFlowManagerView(None)._prepare_result_json(result)
    return json.dumps(shown, default=repr)


def _assert_never_shown(result, *secrets) -> None:
    sent = _sent_to_browser(result)
    for secret in secrets:
        assert secret not in sent
        assert secret.upper() not in sent
    for marker in result["data_schema"].schema:
        if str(marker) == "owner_key":
            assert marker.default is vol.UNDEFINED
            assert not (marker.description or {}).get("suggested_value")


def _field_names(result) -> list[str]:
    return [str(marker) for marker in result["data_schema"].schema]


def _finish(flow_kind, result) -> None:
    if flow_kind == "options":
        assert result["type"] is FlowResultType.CREATE_ENTRY
    else:
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reconfigure_successful"


@pytest.mark.parametrize("flow_kind", ["options", "reconfigure"])
async def test_saved_key_is_never_sent_to_the_browser(hass, caplog, flow_kind) -> None:
    caplog.set_level(logging.DEBUG)
    entry = await _entry(hass, {"presence_timeout": 600, "owner_key": SAVED})
    manager, result = await _open(hass, entry, flow_kind)

    # Masked, empty, and the form says a key is saved through the forget switch.
    for marker, selector in result["data_schema"].schema.items():
        if str(marker) == "owner_key":
            assert selector.config["type"] == TextSelectorType.PASSWORD
            assert selector.config["autocomplete"] == "off"
            assert "placeholder" not in selector.config
    assert _field_names(result) == [
        "presence_timeout", "owner_key", "forget_owner_key", "motion_check_minutes",
    ]
    _assert_never_shown(result, SAVED)

    # A bad new key re-shows the form: the saved key and the typed one stay out of it.
    typed = "typed-owner-key-not-hex"
    result = await manager.async_configure(
        result["flow_id"], {"presence_timeout": 600, "owner_key": typed}
    )
    assert result["errors"] == {"owner_key": "invalid_owner_key"}
    _assert_never_shown(result, SAVED, typed)
    assert entry.options["owner_key"] == SAVED

    # Saving keeps the key and still never logs it.
    result = await manager.async_configure(result["flow_id"], {"presence_timeout": 600})
    _finish(flow_kind, result)
    await hass.async_block_till_done()
    for secret in (SAVED, typed):
        assert secret not in caplog.text
        assert secret.upper() not in caplog.text


@pytest.mark.parametrize("flow_kind", ["options", "reconfigure"])
@pytest.mark.parametrize("empty", [None, "", "   "])
async def test_empty_save_keeps_the_saved_key(hass, flow_kind, empty) -> None:
    entry = await _entry(hass, {"presence_timeout": 600, "owner_key": SAVED})
    manager, result = await _open(hass, entry, flow_kind)
    user_input = {"presence_timeout": 300, "motion_check_minutes": 15}
    if empty is not None:
        user_input["owner_key"] = empty
    result = await manager.async_configure(result["flow_id"], user_input)
    _finish(flow_kind, result)
    assert entry.options == {
        "presence_timeout": 300,
        "owner_key": SAVED,
        "motion_check_minutes": 15,
    }


@pytest.mark.parametrize("flow_kind", ["options", "reconfigure"])
async def test_empty_save_keeps_a_key_from_an_old_entry(hass, flow_kind) -> None:
    """An entry that kept its key in data, as the coordinator still reads it."""
    entry = await _entry(hass, {"presence_timeout": 600}, data_key=SAVED)
    manager, result = await _open(hass, entry, flow_kind)
    assert "forget_owner_key" in _field_names(result)
    _assert_never_shown(result, SAVED)
    result = await manager.async_configure(result["flow_id"], {"presence_timeout": 600})
    _finish(flow_kind, result)
    assert entry.options["owner_key"] == SAVED


@pytest.mark.parametrize("flow_kind", ["options", "reconfigure"])
async def test_new_key_replaces_the_saved_key(hass, caplog, flow_kind) -> None:
    caplog.set_level(logging.DEBUG)
    entry = await _entry(hass, {"presence_timeout": 600, "owner_key": SAVED})
    manager, result = await _open(hass, entry, flow_kind)
    result = await manager.async_configure(
        result["flow_id"],
        {"presence_timeout": 600, "owner_key": f" {NEW} ", "forget_owner_key": False},
    )
    _finish(flow_kind, result)
    await hass.async_block_till_done()
    assert entry.options["owner_key"] == NEW
    assert "forget_owner_key" not in entry.options
    for secret in (SAVED, NEW):
        assert secret not in _sent_to_browser(result)
        assert secret not in caplog.text

    # The next form shows neither key.
    manager, result = await _open(hass, entry, flow_kind)
    _assert_never_shown(result, SAVED, NEW)


@pytest.mark.parametrize("flow_kind", ["options", "reconfigure"])
async def test_forget_removes_the_saved_key(hass, flow_kind) -> None:
    entry = await _entry(hass, {"presence_timeout": 600, "owner_key": SAVED})
    manager, result = await _open(hass, entry, flow_kind)
    result = await manager.async_configure(
        result["flow_id"], {"presence_timeout": 600, "forget_owner_key": True}
    )
    _finish(flow_kind, result)
    assert entry.options["owner_key"] == ""
    assert "forget_owner_key" not in entry.options

    # With no key saved, the form has no forget switch.
    manager, result = await _open(hass, entry, flow_kind)
    assert "forget_owner_key" not in _field_names(result)


@pytest.mark.parametrize("flow_kind", ["options", "reconfigure"])
async def test_forget_wins_over_a_typed_key(hass, flow_kind) -> None:
    entry = await _entry(hass, {"presence_timeout": 600, "owner_key": SAVED})
    manager, result = await _open(hass, entry, flow_kind)
    result = await manager.async_configure(
        result["flow_id"],
        {"presence_timeout": 600, "owner_key": NEW, "forget_owner_key": True},
    )
    _finish(flow_kind, result)
    assert entry.options["owner_key"] == ""


@pytest.mark.parametrize("flow_kind", ["options", "reconfigure"])
async def test_forget_removes_a_key_from_an_old_entry(hass, flow_kind) -> None:
    entry = await _entry(hass, {}, data_key=SAVED)
    manager, result = await _open(hass, entry, flow_kind)
    result = await manager.async_configure(
        result["flow_id"], {"presence_timeout": 600, "forget_owner_key": True}
    )
    _finish(flow_kind, result)
    # The coordinator reads options before data, so "" here means no key.
    assert entry.options["owner_key"] == ""


@pytest.mark.parametrize("flow_kind", ["options", "reconfigure"])
async def test_no_key_saved_means_no_forget_switch(hass, flow_kind) -> None:
    entry = await _entry(hass, {"presence_timeout": 600, "owner_key": ""})
    manager, result = await _open(hass, entry, flow_kind)
    assert _field_names(result) == [
        "presence_timeout", "owner_key", "motion_check_minutes",
    ]
    result = await manager.async_configure(result["flow_id"], {"presence_timeout": 600})
    _finish(flow_kind, result)
    assert entry.options["owner_key"] == ""
