"""Real Home Assistant core for tests, with all Bluetooth faked.

No adapter, proxy or Bluetooth stack is touched: the manifest dependencies are
never set up, and every bluetooth helper the integration calls is replaced.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

try:
    from bleak.backends.device import BLEDevice
    from homeassistant.components import bluetooth
    from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
except ImportError:  # CI runs the protocol tests without Home Assistant installed
    bluetooth = None

ROOT = Path(__file__).resolve().parent.parent
TAG_ADDRESS = "60:F0:AA:00:00:01"
OTHER_ADDRESS = "60:F0:AA:00:00:02"
# 0x0165 telemetry frame: 01 00, tag id aabbcc76, status bytes, battery 0x64.
TELEMETRY = bytes.fromhex("0100aabbcc760080000000000064")


def make_info(
    address: str = TAG_ADDRESS,
    payload: bytes = TELEMETRY,
    rssi: int = -60,
    age: float = 0.0,
    connectable: bool = False,
) -> BluetoothServiceInfoBleak:
    return BluetoothServiceInfoBleak(
        name="",
        address=address,
        rssi=rssi,
        manufacturer_data={0x0165: payload},
        service_data={},
        service_uuids=[],
        source="placeholder-proxy",
        device=BLEDevice(address, None, {}),
        advertisement=None,
        connectable=connectable,
        time=bluetooth.MONOTONIC_TIME() - age,
        tx_power=None,
    )


class FakeBluetooth:
    """State the patched bluetooth helpers read from."""

    def __init__(self) -> None:
        self.scanners = 1
        self.connectable_scanners = 1
        self.heard: list[BluetoothServiceInfoBleak] = []
        self.next_advert: BluetoothServiceInfoBleak | None = None

    def scanner_count(self, hass, connectable=True):
        return self.connectable_scanners if connectable else self.scanners

    def discovered(self, hass, connectable=True):
        return list(self.heard)

    async def process(self, hass, cb, matcher, mode, timeout):
        if self.next_advert is not None and cb(self.next_advert):
            return self.next_advert
        raise TimeoutError

    def last_info(self, hass, address, connectable=True):
        for info in self.heard:
            if info.address.upper() == address.upper():
                return info
        return None


@pytest.fixture
def fake_bt():
    if bluetooth is None:
        pytest.skip("Home Assistant is not installed")
    fb = FakeBluetooth()

    def _no_manager(*_a, **_k):
        raise AssertionError("the real Bluetooth manager must never be used in tests")

    with (
        patch.object(bluetooth, "async_scanner_count", fb.scanner_count),
        patch.object(bluetooth, "async_discovered_service_info", fb.discovered),
        patch.object(bluetooth, "async_process_advertisements", fb.process),
        patch.object(bluetooth, "async_last_service_info", fb.last_info),
        patch.object(bluetooth, "async_register_callback", MagicMock(return_value=lambda: None)),
        patch.object(bluetooth, "async_ble_device_from_address", MagicMock(return_value=None)),
        patch.object(bluetooth, "async_scanner_by_source", MagicMock(return_value=None), create=True),
        patch("homeassistant.components.bluetooth.api._get_manager", _no_manager),
    ):
        yield fb


@pytest.fixture
async def hass(fake_bt):
    from homeassistant import bootstrap, config_entries, loader
    from homeassistant.core import HomeAssistant

    tmp = tempfile.mkdtemp(prefix="onekey-test-")
    os.symlink(ROOT / "custom_components", Path(tmp) / "custom_components")
    hass = HomeAssistant(tmp)
    hass.config.skip_pip = True
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await bootstrap.async_load_base_functionality(hass)
    # Mark the manifest dependencies as loaded so none of them is set up.
    for dep in ("bluetooth", "bluetooth_adapters", "http", "frontend", "lovelace"):
        hass.config.components.add(dep)
    hass.http = MagicMock(async_register_static_paths=AsyncMock())
    with (
        patch("homeassistant.config_entries.async_process_deps_reqs", AsyncMock()),
        patch("homeassistant.setup.async_process_deps_reqs", AsyncMock()),
        patch("custom_components.milwaukee_onekey.frontend.add_extra_js_url") as extra_js,
    ):
        hass.data["test_extra_js"] = extra_js
        await hass.async_start()
        yield hass
        await hass.async_stop(force=True)
    import shutil

    shutil.rmtree(tmp, ignore_errors=True)
