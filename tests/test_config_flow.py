"""Config flow tests against real Home Assistant core, Bluetooth faked."""
from __future__ import annotations

from unittest.mock import patch

import pytest

pytest.importorskip("homeassistant")

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from .conftest import OTHER_ADDRESS, TAG_ADDRESS, make_info

DOMAIN = "milwaukee_onekey"


@pytest.fixture(autouse=True)
def _no_entry_setup():
    with patch(
        "custom_components.milwaukee_onekey.async_setup_entry", return_value=True
    ):
        yield


async def test_discovery_is_one_confirm_with_no_fields(hass) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=make_info()
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "bluetooth_confirm"
    assert result["description_placeholders"] == {"name": "ONE-KEY tag BBCC"}
    assert not result["data_schema"] or not result["data_schema"].schema
    flows = hass.config_entries.flow.async_progress()
    assert flows[0]["context"]["title_placeholders"] == {"name": "ONE-KEY tag BBCC"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "ONE-KEY tag BBCC"
    assert result["data"] == {"address": TAG_ADDRESS, "tag_id_hex": "aabbcc"}
    assert result["description"] == "ready"
    assert result["description_placeholders"] == {"name": "ONE-KEY tag BBCC"}


async def test_discovery_rejects_other_devices(hass) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_BLUETOOTH},
        data=make_info(payload=bytes.fromhex("ffff")),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_supported"


async def test_discovery_already_configured(hass) -> None:
    entry = config_entries.ConfigEntry(
        version=1, minor_version=1, domain=DOMAIN, title="Tag", data={"address": TAG_ADDRESS},
        source="user", unique_id=TAG_ADDRESS, options={}, discovery_keys={}, subentries_data=None,
    )
    await hass.config_entries.async_add(entry)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=make_info()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_user_without_bluetooth_aborts_with_link(hass, fake_bt) -> None:
    fake_bt.scanners = 0
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_bluetooth"
    assert "domain=bluetooth" in result["description_placeholders"]["url"]


async def test_user_one_tag_goes_straight_to_confirm(hass, fake_bt) -> None:
    fake_bt.heard = [make_info()]
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["step_id"] == "bluetooth_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_several_tags_shows_picker(hass, fake_bt) -> None:
    fake_bt.heard = [
        make_info(),
        make_info(OTHER_ADDRESS, bytes.fromhex("0100ddeeff110080000000000064"), rssi=-40, age=25),
    ]
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["step_id"] == "pick"
    options = result["data_schema"].schema["address"].config["options"]
    assert options[0] == {"value": OTHER_ADDRESS, "label": "ONE-KEY tag EEFF, heard 25 seconds ago"}
    assert options[1]["label"] == "ONE-KEY tag BBCC, heard just now"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"address": TAG_ADDRESS}
    )
    assert result["step_id"] == "bluetooth_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["address"] == TAG_ADDRESS


async def test_user_nothing_heard_listens_then_aborts(hass, fake_bt) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    assert result["progress_action"] == "searching"
    assert result["description_placeholders"] == {"seconds": "90"}
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"


async def test_user_search_finds_a_tag(hass, fake_bt) -> None:
    fake_bt.next_advert = make_info()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["step_id"] == "bluetooth_confirm"


async def _entry(hass, options=None):
    entry = config_entries.ConfigEntry(
        version=1, minor_version=1, domain=DOMAIN, title="ONE-KEY tag BBCC",
        data={"address": TAG_ADDRESS, "tag_id_hex": "aabbcc"}, source="bluetooth",
        unique_id=TAG_ADDRESS, options=options or {}, discovery_keys={}, subentries_data=None,
    )
    await hass.config_entries.async_add(entry)
    return entry


async def test_options_flow_validates_owner_key(hass) -> None:
    entry = await _entry(hass, {"presence_timeout": 600, "owner_key": ""})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    assert result["description_placeholders"] == {"name": "ONE-KEY tag BBCC"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"presence_timeout": 300, "owner_key": "not-hex"}
    )
    assert result["errors"] == {"owner_key": "invalid_owner_key"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"presence_timeout": 300.0, "owner_key": " 0011223344556677 "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        "presence_timeout": 300,
        "owner_key": "0011223344556677",
        "motion_check_minutes": 30,
    }
    # 0 turns movement checks off and stays 0.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"presence_timeout": 300, "owner_key": "0011223344556677", "motion_check_minutes": 0},
    )
    assert entry.options["motion_check_minutes"] == 0


async def test_options_keep_old_entries_working(hass) -> None:
    """An entry from 0.1.0 with no options still opens with the defaults."""
    entry = await _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    schema = result["data_schema"].schema
    defaults = {str(k): k.default() for k in schema if hasattr(k, "default") and callable(k.default)}
    assert defaults["presence_timeout"] == 600
    assert defaults["motion_check_minutes"] == 30


async def test_reconfigure_updates_settings_not_identity(hass, caplog) -> None:
    entry = await _entry(hass, {"presence_timeout": 600, "owner_key": ""})
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
    )
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"presence_timeout": 900}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.options["presence_timeout"] == 900
    assert entry.unique_id == TAG_ADDRESS
    assert entry.data == {"address": TAG_ADDRESS, "tag_id_hex": "aabbcc"}
    assert "update listener" not in caplog.text


async def test_user_only_added_tags_heard_still_listens(hass, fake_bt) -> None:
    await _entry(hass)
    fake_bt.heard = [make_info()]
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    assert result["step_id"] == "searching"


def _owner_key_field(result):
    for marker, selector in result["data_schema"].schema.items():
        if str(marker) == "owner_key":
            return marker, selector
    raise AssertionError("owner_key is not on the form")


@pytest.mark.parametrize("flow_kind", ["options", "reconfigure"])
async def test_owner_key_field_is_a_password_field(hass, caplog, flow_kind) -> None:
    """The owner key is masked on screen, kept on a save that leaves it alone, and never shown back."""
    from homeassistant.helpers.selector import TextSelectorType

    entry = await _entry(hass, {"presence_timeout": 600, "owner_key": "0011223344556677"})
    if flow_kind == "options":
        manager = hass.config_entries.options
        result = await manager.async_init(entry.entry_id)
    else:
        manager = hass.config_entries.flow
        result = await manager.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
        )
    marker, selector = _owner_key_field(result)
    assert selector.config["type"] == TextSelectorType.PASSWORD
    assert selector.config["autocomplete"] == "off"
    # The frontend sends the suggested value back when the field is left alone.
    assert marker.description == {"suggested_value": "0011223344556677"}
    assert "0011223344556677" not in repr(result.get("description_placeholders"))

    typed = "typed-owner-key-not-hex"
    result = await manager.async_configure(
        result["flow_id"], {"presence_timeout": 600, "owner_key": typed}
    )
    assert result["errors"] == {"owner_key": "invalid_owner_key"}
    assert typed not in repr(result.get("errors")) + repr(result.get("description_placeholders"))
    assert typed not in caplog.text
    assert entry.options["owner_key"] == "0011223344556677"
