"""The debug log explains each connection to the tag, and never holds the owner key."""
from __future__ import annotations

import logging
import struct
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

pytest.importorskip("homeassistant")

from bleak.exc import BleakCharacteristicNotFoundError  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402

from .conftest import TAG_ADDRESS  # noqa: E402
from .test_motion import COORD, KEY, FakeTag, _connect, _setup  # noqa: E402

LOGGER = "custom_components.milwaukee_onekey"


def _log(caplog) -> str:
    return "\n".join(r.getMessage() for r in caplog.records if r.name.startswith(LOGGER))


@pytest.fixture
def debug(caplog):
    caplog.set_level(logging.DEBUG)
    return caplog


async def _press(coord, tag, action, fails: bool = False):
    tag.is_connected = True
    a, b = _connect(tag)
    fast = patch.multiple(COORD, KEYED_READ_PAUSE_SECONDS=0.01, REPLY_TIMEOUT_SECONDS=0.05)
    receiver = patch(
        "homeassistant.components.bluetooth.async_scanner_by_source",
        return_value=SimpleNamespace(name=f"Garage proxy ({TAG_ADDRESS})"),
    )
    with a, b, fast, receiver:
        if fails:
            with pytest.raises(HomeAssistantError):
                await action()
        else:
            await action()


async def test_ring_and_sync_are_logged(hass, fake_bt, debug) -> None:
    coord = (await _setup(hass, fake_bt)).runtime_data
    debug.clear()
    await _press(coord, FakeTag(drop_every_second=False), lambda: coord.async_ring_tag(2))
    log = _log(debug)
    assert "Find it (tone 2) for ONE-KEY tag BBCC: connecting, last heard by Garage proxy\n" in log
    assert "connected in 0.0 s" in log
    assert "command 0x77: accepted (0x80)" in log
    assert "Find it (tone 2) for ONE-KEY tag BBCC: done, " in log
    debug.clear()
    await _press(coord, FakeTag(drop_every_second=False), coord.async_sync_telemetry)
    log = _log(debug)
    assert "command 0x7E: data (0x81), 4 bytes" in log
    assert "Sync for ONE-KEY tag BBCC: done, " in log


@pytest.mark.parametrize(
    ("code", "line"),
    [
        (0x1005, "command 0x77: error (0x83), code 0x1005 unsupported_opcode"),
        (0x1006, "Find it (tone 1) for ONE-KEY tag BBCC: failed, speaker_busy"),
    ],
)
async def test_a_refused_ring_is_logged(hass, fake_bt, debug, code, line) -> None:
    coord = (await _setup(hass, fake_bt)).runtime_data
    tag = FakeTag()

    async def _refuse(_uuid, data, response=False):
        tag._reply(0x83, data[1], struct.pack(">H", code))

    tag.write_gatt_char = _refuse
    await _press(coord, tag, lambda: coord.async_ring_tag(1), fails=True)
    assert line in _log(debug)


async def test_failures_before_the_first_command_are_logged(hass, fake_bt, debug) -> None:
    coord = (await _setup(hass, fake_bt)).runtime_data
    tag = FakeTag()
    tag.start_notify = AsyncMock(side_effect=BleakCharacteristicNotFoundError("x"))
    await _press(coord, tag, lambda: coord.async_ring_tag(1), fails=True)
    assert "failed, the tag's command characteristic was not found" in _log(debug)
    coord.state.in_range = False
    coord._started_mono -= 10_000
    await _press(coord, tag, lambda: coord.async_ring_tag(1), fails=True)
    assert "failed, tag_away" in _log(debug)


async def test_a_skipped_check_gives_its_reason_once(hass, fake_bt, debug) -> None:
    coord = (await _setup(hass, fake_bt, {"owner_key": KEY})).runtime_data
    fake_bt.connectable_scanners = 0
    coord._next_check_mono = 0
    for _ in range(3):
        coord._maybe_start_motion_check()
    assert coord._check_task is None
    assert _log(debug).count("due but skipped: no Bluetooth adapter or proxy can connect") == 1


async def test_the_owner_key_is_never_logged(hass, fake_bt, debug) -> None:
    coord = (await _setup(hass, fake_bt, {"owner_key": KEY})).runtime_data

    async def _check():
        coord._next_check_mono = 0
        coord._maybe_start_motion_check()
        await coord._check_task

    def _garbled():
        # Echoes the frame it was sent, key included, behind an unknown header.
        tag = FakeTag()

        async def _echo(_uuid, data, response=False):
            tag._cb(None, bytearray(b"\x99" + bytes(data[1:])))

        tag.write_gatt_char = _echo
        return tag

    good, refused = FakeTag(drop_every_second=False), FakeTag(drop_every_second=False, key_ok=False)
    for tag, sync_fails in ((good, False), (refused, True), (FakeTag(), False), (_garbled(), True)):
        coord._last_sync_mono = 0
        await _press(coord, tag, coord.async_sync_telemetry, fails=sync_fails)
        await _press(coord, tag, _check)
        await _press(coord, tag, lambda: coord.async_ring_tag(1), fails=sync_fails and tag is not refused)
    log = _log(debug)
    assert "register 0x003B: accepted (0x80)" in log
    assert "register 0x003B: error (0x83), code 0x1004 write_only_or_denied" in log
    assert "register 0x003B: unreadable reply" in log
    assert "failed (owner_key_rejected)" in log
    raw = bytes.fromhex(KEY)
    everything = debug.text.lower()
    for secret in (KEY, raw.hex(" "), raw.hex(":"), repr(raw)[2:-1], str(list(raw))[1:-1]):
        assert secret.lower() not in everything


async def test_an_unexpected_error_is_not_logged_as_cancelled(hass, fake_bt, debug) -> None:
    coord = (await _setup(hass, fake_bt)).runtime_data
    a, b = _connect(FakeTag())
    with a, b, patch(f"{COORD}.establish_connection", AsyncMock(side_effect=RuntimeError("boom"))):
        with pytest.raises(RuntimeError):
            await coord.async_ring_tag(1)
    assert "failed, RuntimeError" in _log(debug)
    assert "cancelled" not in _log(debug)
