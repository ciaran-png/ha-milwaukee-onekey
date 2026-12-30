"""Entry setup, entities, Find it errors, card registration and diagnostics."""
from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("homeassistant")

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.util.file import WriteError

from .conftest import TAG_ADDRESS, make_info

DOMAIN = "milwaukee_onekey"
COMP = Path(__file__).resolve().parent.parent / "custom_components" / DOMAIN

# Unique-id suffixes that existed in 0.1.0. They must never change.
V010_KEYS = {
    "moving", "in_range", "activated", "ring_tone_1", "ring_tone_2", "ring_tone_3",
    "sync_telemetry", "battery", "nearest_scanner", "motion_count", "last_motion",
    "last_seen", "sensor_byte", "rssi",
}


async def _setup(hass, fake_bt, options=None):
    fake_bt.heard = [make_info(age=1)]
    entry = config_entries.ConfigEntry(
        version=1, minor_version=1, domain=DOMAIN, title="ONE-KEY tag BBCC",
        data={"address": TAG_ADDRESS, "tag_id_hex": "aabbcc"}, source="bluetooth",
        unique_id=TAG_ADDRESS, options=options or {}, discovery_keys={}, subentries_data=None,
    )
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


KEY = "0011223344556677"
MOTION_KEYS = {"moving", "motion_count", "last_motion"}


async def test_setup_keeps_every_old_unique_id(hass, fake_bt) -> None:
    """With the owner key every 0.1.0 unique id is still there."""
    entry = await _setup(hass, fake_bt, {"presence_timeout": 600, "owner_key": KEY})
    reg = er.async_get(hass)
    ents = er.async_entries_for_config_entry(reg, entry.entry_id)
    keys = {e.unique_id.removeprefix(f"{TAG_ADDRESS}_") for e in ents}
    assert V010_KEYS <= keys
    assert keys - V010_KEYS == {"ring_status"}


async def test_no_key_has_no_motion_entities(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt)
    reg = er.async_get(hass)
    ents = er.async_entries_for_config_entry(reg, entry.entry_id)
    keys = {e.unique_id.removeprefix(f"{TAG_ADDRESS}_") for e in ents}
    assert keys == (V010_KEYS - MOTION_KEYS) | {"ring_status"}
    battery = next(e for e in ents if e.unique_id.endswith("_battery"))
    assert battery.translation_key == "battery"
    assert hass.states.get(battery.entity_id).state == "100"


async def test_ring_status_sensor_and_away_error(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt)
    reg = er.async_get(hass)
    status_id = reg.async_get_entity_id("sensor", DOMAIN, f"{TAG_ADDRESS}_ring_status")
    assert hass.states.get(status_id).state == "idle"
    coord = entry.runtime_data

    # Tag not heard for longer than the away time: fail at once, in plain words.
    coord.state.in_range = False
    coord._started_mono -= 10_000
    with pytest.raises(HomeAssistantError) as err:
        await coord.async_ring_tag(1)
    assert err.value.translation_key == "tag_away"
    assert err.value.translation_placeholders["name"] == "ONE-KEY tag BBCC"
    await hass.async_block_till_done()
    assert hass.states.get(status_id).state == "failed"


async def test_ring_waits_then_says_the_tag_is_asleep(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt)
    coord = entry.runtime_data
    seen: list[str] = []
    orig = coord._set_ring_status

    def _track(status):
        seen.append(status)
        orig(status)

    fake_bt.heard = []  # nothing fresh to connect to
    with (
        patch.object(coord, "_set_ring_status", _track),
        patch("custom_components.milwaukee_onekey.coordinator.WAKE_WAIT_TIMEOUT_SECONDS", 0.6),
        pytest.raises(HomeAssistantError) as err,
    ):
        await coord.async_ring_tag(2)
    assert err.value.translation_key == "tag_asleep"
    assert seen == ["waiting", "failed"]


async def test_ring_without_connectable_proxy(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt)
    fake_bt.connectable_scanners = 0
    with pytest.raises(HomeAssistantError) as err:
        await entry.runtime_data.async_ring_tag(1)
    assert err.value.translation_key == "no_connectable_bluetooth"


async def test_card_is_registered_once_with_a_versioned_url(hass, fake_bt) -> None:
    await _setup(hass, fake_bt)
    extra = hass.data["test_extra_js"]
    assert extra.call_count == 1
    url = extra.call_args.args[1]
    version = json.loads((COMP / "manifest.json").read_text())["version"]
    assert re.fullmatch(
        rf"/{DOMAIN}/frontend/milwaukee-tag-card\.js\?v={re.escape(version)}-[0-9a-f]{{8}}", url
    )
    hass.http.async_register_static_paths.assert_awaited_once()
    from custom_components.milwaukee_onekey.frontend import async_register_card

    await async_register_card(hass)
    assert extra.call_count == 1


async def test_diagnostics_hide_identifiers(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"presence_timeout": 600, "owner_key": "0011223344556677"})
    from custom_components.milwaukee_onekey.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    diag = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(diag, default=str)
    assert TAG_ADDRESS not in text
    assert "0011223344556677" not in text
    assert "aabbcc" not in text
    assert diag["owner_key_set"] is True


async def test_unload(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_unload_when_the_storage_cannot_be_written(hass, fake_bt, caplog) -> None:
    """Home Assistant 2027.1 raises a failed direct save. Earlier releases only log it."""
    entry = await _setup(hass, fake_bt)
    no_space = WriteError("No space left on device")
    with patch.object(Store, "_async_write_data", side_effect=no_space):
        assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert "No space left on device" in caplog.text


async def test_options_apply_in_place_without_reload(hass, fake_bt, caplog) -> None:
    entry = await _setup(hass, fake_bt, {"presence_timeout": 600, "owner_key": ""})
    coordinator = entry.runtime_data
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"presence_timeout": 900}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.runtime_data is coordinator
    assert coordinator.presence_timeout_s == 900
    assert "update listener" not in caplog.text


async def test_in_range_adverts_write_no_state_rows(hass, fake_bt) -> None:
    """While in range nothing on In Bluetooth Range moves, so adverts write no rows."""
    import datetime as dt

    from homeassistant.const import EVENT_STATE_CHANGED

    entry = await _setup(hass, fake_bt)
    coordinator = entry.runtime_data
    reg = er.async_get(hass)
    in_range_id = reg.async_get_entity_id("binary_sensor", DOMAIN, f"{TAG_ADDRESS}_in_range")
    assert "last_heard" not in hass.states.get(in_range_id).attributes
    changes = []
    hass.bus.async_listen(
        EVENT_STATE_CHANGED,
        lambda event: changes.append(event)
        if event.data["entity_id"] == in_range_id
        else None,
    )
    base = coordinator.state.last_seen
    for seconds in (20, 61, 125, 300):
        coordinator.state.last_seen = base + dt.timedelta(seconds=seconds)
        coordinator.async_update_listeners()
        await hass.async_block_till_done()
    assert changes == []
    # Going away shows the exact time, in the same write as the state change.
    coordinator.state.last_seen = base + dt.timedelta(seconds=310)
    coordinator.state.in_range = False
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert len(changes) == 1
    state = hass.states.get(in_range_id)
    assert state.state == "off"
    assert state.attributes["last_heard"] == (base + dt.timedelta(seconds=310)).isoformat()
    # Nothing more is written while it stays away.
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert len(changes) == 1


async def test_sync_says_when_the_owner_key_is_refused(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt)
    coord = entry.runtime_data

    async def _session(*, tone):
        coord._owner_key_rejected = True

    with (
        patch.object(coord, "_run_short_gatt_session", _session),
        pytest.raises(HomeAssistantError) as err,
    ):
        await coord.async_sync_telemetry()
    assert err.value.translation_key == "owner_key_rejected"

    async def _ok(*, tone):
        return None

    with patch.object(coord, "_run_short_gatt_session", _ok):
        await coord.async_sync_telemetry()


async def test_away_error_names_the_day_when_not_today(hass, fake_bt) -> None:
    import datetime as dt

    from homeassistant.util import dt as dt_util

    entry = await _setup(hass, fake_bt)
    coord = entry.runtime_data
    coord.state.in_range = False
    coord.state.last_seen = dt_util.utcnow() - dt.timedelta(days=3)
    coord._started_mono -= 10_000
    with pytest.raises(HomeAssistantError) as err:
        await coord.async_ring_tag(1)
    expected = dt_util.as_local(coord.state.last_seen)
    assert err.value.translation_placeholders["last_seen"].startswith(
        f"{expected.strftime('%b')} {expected.day}, "
    )


async def test_sync_is_diagnostic_not_config(hass, fake_bt) -> None:
    """Sync reads the tag (and with the owner key sets its clock), so it is a diagnostic button."""
    from homeassistant.const import EntityCategory

    entry = await _setup(hass, fake_bt)
    reg = er.async_get(hass)
    entity_id = reg.async_get_entity_id("button", DOMAIN, f"{TAG_ADDRESS}_sync_telemetry")
    assert entity_id is not None
    assert reg.async_get(entity_id).entity_category is EntityCategory.DIAGNOSTIC
    assert reg.async_get(entity_id).config_entry_id == entry.entry_id
