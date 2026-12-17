"""The receiver sensor names the room of the adapter or proxy that heard the tag."""
from __future__ import annotations

import pytest

pytest.importorskip("homeassistant")

from bleak.backends.device import BLEDevice
from homeassistant import config_entries
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.milwaukee_onekey.coordinator import scanner_room_name
from custom_components.milwaukee_onekey.models import OneKeyTagState

from .conftest import TAG_ADDRESS, TELEMETRY
from .test_setup_entities import DOMAIN, _setup

BLE = "AA:AA:AA:00:00:FA"
WIFI = "AA:AA:AA:00:00:F8"


def _info(source: str, age: float = 0.0) -> BluetoothServiceInfoBleak:
    return BluetoothServiceInfoBleak(
        name="", address=TAG_ADDRESS, rssi=-60, manufacturer_data={0x0165: TELEMETRY},
        service_data={}, service_uuids=[], source=source,
        device=BLEDevice(TAG_ADDRESS, None, {}), advertisement=None, connectable=False,
        time=bluetooth.MONOTONIC_TIME() - age, tx_power=None,
    )


def _entry(hass, domain: str) -> str:
    entry = config_entries.ConfigEntry(
        version=1, minor_version=1, domain=domain, title=domain, data={}, source="user",
        unique_id=domain, options={}, discovery_keys={}, subentries_data=None,
    )
    hass.config_entries._entries[entry.entry_id] = entry
    return entry.entry_id


def _proxy(hass):
    """A proxy as the owner's registry has it: ESPHome device plus bluetooth device."""
    reg = dr.async_get(hass)
    esp = reg.async_get_or_create(
        config_entry_id=_entry(hass, "esphome"),
        connections={(dr.CONNECTION_NETWORK_MAC, WIFI.lower())},
        name="Hallway Relay",
    )
    bt = reg.async_get_or_create(
        config_entry_id=_entry(hass, "bluetooth"),
        connections={(dr.CONNECTION_BLUETOOTH, BLE)},
        name="Hallway Relay (AA:AA:AA:00:00:FA)",
        via_device_id=esp.id,
    )
    return reg, esp, bt


async def test_area_on_bluetooth_device(hass, fake_bt) -> None:
    reg, _esp, bt = _proxy(hass)
    area = ar.async_get(hass).async_create("Bathroom")
    reg.async_update_device(bt.id, area_id=area.id)
    assert scanner_room_name(hass, BLE) == "Bathroom"


async def test_area_only_on_parent_device(hass, fake_bt) -> None:
    reg, esp, bt = _proxy(hass)
    assert bt.via_device_id == esp.id
    area = ar.async_get(hass).async_create("Kitchen")
    reg.async_update_device(esp.id, area_id=area.id)
    assert scanner_room_name(hass, BLE) == "Kitchen"


async def test_no_area_and_local_adapter(hass, fake_bt) -> None:
    _proxy(hass)
    assert scanner_room_name(hass, BLE) is None
    assert scanner_room_name(hass, "hci0") is None
    assert scanner_room_name(hass, None) is None


async def test_attribute_follows_rename_and_move_and_stays_when_away(hass, fake_bt) -> None:
    reg, esp, bt = _proxy(hass)
    areas = ar.async_get(hass)
    bedroom = areas.async_create("Bedroom")
    reg.async_update_device(esp.id, area_id=bedroom.id)
    entry = await _setup(hass, fake_bt)
    coord = entry.runtime_data
    sensor_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{TAG_ADDRESS}_nearest_scanner")

    coord._ingest_service_info(_info(BLE), from_cache=False)
    await hass.async_block_till_done()
    first = hass.states.get(sensor_id)
    assert first.attributes["room"] == "Bedroom"

    # Same room again: no new state row.
    coord._ingest_service_info(_info(BLE), from_cache=False)
    await hass.async_block_till_done()
    assert hass.states.get(sensor_id).last_updated == first.last_updated

    areas.async_update(bedroom.id, name="Back bedroom")
    coord._ingest_service_info(_info(BLE), from_cache=False)
    await hass.async_block_till_done()
    assert hass.states.get(sensor_id).attributes["room"] == "Back bedroom"

    kitchen = areas.async_create("Kitchen")
    reg.async_update_device(bt.id, area_id=kitchen.id)
    coord._ingest_service_info(_info(BLE), from_cache=False)
    await hass.async_block_till_done()
    assert hass.states.get(sensor_id).attributes["room"] == "Kitchen"

    # Out of range: the receiver clears, the last room stays.
    coord._ingest_service_info(_info(BLE, age=10_000), from_cache=True)
    await hass.async_block_till_done()
    away = hass.states.get(sensor_id)
    assert away.state == "unknown"
    assert away.attributes["room"] == "Kitchen"

    # A receiver with no area drops the attribute.
    coord._ingest_service_info(_info("placeholder-proxy"), from_cache=False)
    await hass.async_block_till_done()
    assert "room" not in hass.states.get(sensor_id).attributes


def test_room_survives_a_restart_and_old_stores_load() -> None:
    state = OneKeyTagState(address=TAG_ADDRESS, name="tag")
    state.room = "Bedroom"
    again = OneKeyTagState(address=TAG_ADDRESS, name="tag")
    again.restore_from_store(state.to_store())
    assert again.room == "Bedroom"
    old = OneKeyTagState(address=TAG_ADDRESS, name="tag")
    old.restore_from_store({"address": TAG_ADDRESS, "room": 5})
    assert old.room is None
