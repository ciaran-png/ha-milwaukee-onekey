"""Motion from the tag's own counter (register 0xA056), never from adverts.

Measured on a real tag, Thu 12/17/2026: the advert bytes 7..12 stay
80 00 00 00 00 00 while still and while shaken, the counter read 99, 105
during a shake and 106 after it, and every second read sent soon after the
first got no reply. The fake tag below copies that last part.
"""
from __future__ import annotations

import struct
import time
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.milwaukee_onekey.protocol import (
    decode_onekey_advertisement,
    motion_counter_step,
)


def test_counter_step_baseline_up_same_reset_and_wrap() -> None:
    assert motion_counter_step(None, 99) == ("baseline", 0)
    assert motion_counter_step(99, 99) == ("same", 0)
    assert motion_counter_step(99, 105) == ("up", 6)
    # Down by a lot: the tag was reset. New baseline, not a movement.
    assert motion_counter_step(105, 3) == ("reset", 0)
    assert motion_counter_step(65534, 2) == ("wrap", 4)
    assert motion_counter_step(65535, 0) == ("wrap", 1)


def test_status_advert_says_nothing_about_motion() -> None:
    still = decode_onekey_advertisement({0x0165: bytes.fromhex("0100aabbcc730080000000000064")})
    assert still is not None and still.battery_pct == 100
    assert not hasattr(still, "motion_active")


pytest.importorskip("homeassistant")

from bleak.backends.device import BLEDevice  # noqa: E402
from homeassistant import config_entries  # noqa: E402
from homeassistant.config_entries import ConfigEntryState  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402
from homeassistant.helpers.storage import Store  # noqa: E402

from .conftest import TAG_ADDRESS, make_info  # noqa: E402

DOMAIN = "milwaukee_onekey"
KEY = "0011223344556677"
COORD = "custom_components.milwaukee_onekey.coordinator"
ENTRY_ID = "01JTESTMILWAUKEEMOTION0000"
MOTION = (("binary_sensor", "moving"), ("sensor", "motion_count"), ("sensor", "last_motion"))


class FakeTag:
    """Bleak client stand-in for the command pipe."""

    def __init__(self, counter: int = 99, drop_every_second: bool = True, counter_answers: bool = True, key_ok: bool = True) -> None:
        self.counter = counter
        self.drop_every_second = drop_every_second
        self.counter_answers = counter_answers
        self.key_ok = key_ok
        self.sent = 0
        self.counter_reads = 0
        self.commands: list[bytes] = []
        self.is_connected = True
        self._cb = None

    async def start_notify(self, _uuid, cb) -> None:
        self._cb = cb

    async def read_gatt_char(self, _uuid) -> bytes:
        return bytes([2, 2, 2, 0])

    async def disconnect(self) -> None:
        self.is_connected = False

    async def clear_cache(self) -> None:
        return None

    def _reply(self, rtype: int, seq: int, body: bytes = b"") -> None:
        if rtype == 0x80:
            frame = bytes([0x80, seq])
        else:
            hb = bytes([rtype, seq, len(body)]) + body
            frame = hb + struct.pack(">H", sum(hb) & 0xFFFF)
        self._cb(None, bytearray(frame))

    async def write_gatt_char(self, _uuid, data: bytes, response: bool = False) -> None:
        self.sent += 1
        self.commands.append(bytes(data))
        cmd, seq, ln = data[0], data[1], data[2]
        body = data[3 : 3 + ln]
        if cmd == 0x01 and body[:2] == b"\xa0\x56":
            self.counter_reads += 1
        if self.drop_every_second and self.sent % 2 == 0:
            return
        if cmd == 0x01 and body[:2] == b"\x00\x3b":
            if self.key_ok:
                self._reply(0x80, seq)
            else:
                self._reply(0x83, seq, struct.pack(">H", 0x1004))
        elif cmd == 0x01 and body[:2] == b"\xa0\x56":
            if self.counter_answers:
                self._reply(0x81, seq, struct.pack(">HBBHH", self.counter, 0x73, 0x73, 0x0D08, 2) + bytes(4))
        elif cmd in (0x7E, 0x7F):
            self._reply(0x81, seq, bytes([2, 2, 2, 0]))
        else:
            self._reply(0x80, seq)


async def _setup(hass, fake_bt, options=None, store=None, old_entities=False):
    fake_bt.heard = [make_info(age=1, connectable=True)]
    entry = config_entries.ConfigEntry(
        version=1, minor_version=1, domain=DOMAIN, title="ONE-KEY tag BBCC",
        data={"address": TAG_ADDRESS, "tag_id_hex": "aabbcc"}, source="bluetooth",
        unique_id=TAG_ADDRESS, options=options or {}, discovery_keys={}, subentries_data=None,
        entry_id=ENTRY_ID,
    )
    if store is not None:
        await Store(hass, 1, f"{DOMAIN}.{ENTRY_ID}").async_save(store)
    if old_entities:
        reg = er.async_get(hass)
        for platform, key in MOTION:
            reg.async_get_or_create(platform, DOMAIN, f"{TAG_ADDRESS}_{key}")
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


def _entity(hass, platform, key):
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{TAG_ADDRESS}_{key}")


# Store as 0.1.0 left it: a count made from adverts and restarts.
POLLUTED = {
    "address": TAG_ADDRESS, "tag_id_hex": "aabbcc", "is_activated": True,
    "battery_pct": 100, "motion_count": 21,
    "last_seen": "2026-12-17T18:00:00+00:00", "last_motion": "2026-12-17T18:00:00+00:00",
}


async def test_upgrade_with_key_drops_the_polluted_count(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY}, store=POLLUTED, old_entities=True)
    coord = entry.runtime_data
    assert coord.state.motion_count is None
    assert coord.state.last_motion is None
    assert coord.state.battery_pct == 100
    # Same entity ids as before the upgrade, now with no made-up values.
    assert hass.states.get(_entity(hass, "sensor", "motion_count")).state == "unknown"
    assert hass.states.get(_entity(hass, "sensor", "last_motion")).state == "unknown"
    assert hass.states.get(_entity(hass, "binary_sensor", "moving")).state == "unknown"
    # The first read after the upgrade is a baseline, not a movement.
    coord._apply_counter_read(99)
    assert coord.state.motion_count == 99 and coord.state.is_moving is False
    assert coord.state.last_motion is None


async def test_upgrade_without_key_removes_motion_entities(hass, fake_bt) -> None:
    await _setup(hass, fake_bt, store=POLLUTED, old_entities=True)
    for platform, key in MOTION:
        assert _entity(hass, platform, key) is None
    assert _entity(hass, "sensor", "battery") is not None


async def test_counter_survives_restart_once_read(hass, fake_bt) -> None:
    from custom_components.milwaukee_onekey.models import OneKeyTagState

    st = OneKeyTagState(address=TAG_ADDRESS, name="t")
    st.motion_count = 106
    back = OneKeyTagState(address=TAG_ADDRESS, name="t")
    back.restore_from_store(st.to_store())
    assert back.motion_count == 106


async def test_adverts_never_turn_motion_on(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    coord = entry.runtime_data
    for age in (0.5, 0.2, 0.0):
        coord._ingest_service_info(make_info(age=age), from_cache=False)
    assert coord.state.is_moving is None  # nothing read yet, so not "off" either
    assert coord.state.motion_count is None


async def test_counter_reads_set_motion_and_handle_reset(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    coord = entry.runtime_data
    coord._apply_counter_read(99)
    assert not coord.state.is_moving
    coord._apply_counter_read(105)
    assert coord.state.is_moving and coord.state.last_motion is not None
    coord.async_update_listeners()
    assert hass.states.get(_entity(hass, "sensor", "motion_count")).state == "105"
    assert hass.states.get(_entity(hass, "binary_sensor", "moving")).state == "on"
    first = coord.state.last_motion
    coord.state.is_moving = False
    coord._apply_counter_read(4)  # reset: new baseline
    assert not coord.state.is_moving and coord.state.last_motion == first
    assert coord.state.motion_count == 4


def _connect(tag):
    return (
        patch(f"{COORD}.establish_connection", AsyncMock(return_value=tag)),
        patch(
            "homeassistant.components.bluetooth.async_ble_device_from_address",
            return_value=BLEDevice(TAG_ADDRESS, None, {}),
        ),
    )


def _clock_writes(tag: FakeTag) -> list[bytes]:
    """Writes to register 0x0037: command 0x01, the register, four bytes of time."""
    return [c for c in tag.commands if c[0] == 0x01 and c[2] == 6 and c[3:5] == b"\x00\x37"]


async def test_sync_retries_the_counter_read_like_the_real_tag(hass, fake_bt) -> None:
    """Every second command unanswered: 0.1.0 reported success without the count."""
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    coord = entry.runtime_data
    coord.state.motion_count = 21
    tag = FakeTag(counter=99)
    a, b = _connect(tag)
    with a, b, patch(f"{COORD}.KEYED_READ_PAUSE_SECONDS", 0.01), patch(f"{COORD}.REPLY_TIMEOUT_SECONDS", 0.05):
        await coord.async_sync_telemetry()
    assert tag.counter_reads >= 2
    assert coord.state.motion_count == 99
    assert coord.state.is_moving  # 21 to 99: the counter went up


async def test_sync_never_says_done_when_the_counter_was_not_read(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    coord = entry.runtime_data
    tag = FakeTag(drop_every_second=False, counter_answers=False)
    a, b = _connect(tag)
    with a, b, patch(f"{COORD}.KEYED_READ_PAUSE_SECONDS", 0.01), patch(f"{COORD}.REPLY_TIMEOUT_SECONDS", 0.05), pytest.raises(HomeAssistantError) as err:
        await coord.async_sync_telemetry()
    assert err.value.translation_key == "motion_not_read"
    assert tag.counter_reads == 3
    assert coord.state.motion_count is None
    # No counter, no clock write.
    assert not _clock_writes(tag)


async def test_sync_with_the_owner_key_sets_the_tags_clock(hass, fake_bt) -> None:
    """Once the counter is read, Sync writes the current time to register 0x0037."""
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    tag = FakeTag(counter=99, drop_every_second=False)
    a, b = _connect(tag)
    before = int(time.time())
    with a, b:
        await entry.runtime_data.async_sync_telemetry()
    writes = _clock_writes(tag)
    assert len(writes) == 1
    sent_time = struct.unpack(">I", writes[0][5:9])[0]
    assert before <= sent_time <= int(time.time())
    # In the owner-key session: after the counter read, before the session closes.
    registers = [c[3:5] for c in tag.commands if c[0] == 0x01]
    assert registers == [b"\x00\x3b", b"\xa0\x56", b"\x00\x37", b"\x00\x3b"]


async def test_sync_without_the_owner_key_only_reads(hass, fake_bt) -> None:
    """No owner key: status and firmware reads, and no register command at all."""
    entry = await _setup(hass, fake_bt)
    tag = FakeTag(drop_every_second=False)
    a, b = _connect(tag)
    with a, b:
        await entry.runtime_data.async_sync_telemetry()
    assert [c[0] for c in tag.commands] == [0x7E, 0x7F]


async def test_movement_check_never_sets_the_clock(hass, fake_bt) -> None:
    """A timed check opens the session, reads the counter and closes. Nothing else."""
    entry = await _setup(hass, fake_bt, {"owner_key": KEY, "motion_check_minutes": 30})
    coord = entry.runtime_data
    tag = FakeTag(counter=99, drop_every_second=False)
    a, b = _connect(tag)
    with a, b:
        coord._next_check_mono = 0
        coord._maybe_start_motion_check()
        await coord._check_task
    assert coord.state.motion_count == 99
    assert not _clock_writes(tag)
    assert [c[3:5] for c in tag.commands] == [b"\x00\x3b", b"\xa0\x56", b"\x00\x3b"]


async def test_sync_with_a_wrong_key_says_so(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    tag = FakeTag(drop_every_second=False, key_ok=False)
    a, b = _connect(tag)
    with a, b, pytest.raises(HomeAssistantError) as err:
        await entry.runtime_data.async_sync_telemetry()
    assert err.value.translation_key == "owner_key_rejected"


async def test_movement_check_baseline_then_movement(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY, "motion_check_minutes": 30})
    coord = entry.runtime_data
    tag = FakeTag(counter=99, drop_every_second=False)
    a, b = _connect(tag)
    with a, b:
        coord._next_check_mono = 0
        coord._maybe_start_motion_check()
        await coord._check_task
        assert coord.state.motion_count == 99 and not coord.state.is_moving
        # Not due again for 30 minutes.
        assert coord._next_check_mono > time.monotonic() + 29 * 60
        coord._maybe_start_motion_check()
        assert coord._check_task.done()
        tag.counter = 100
        coord._next_check_mono = 0
        coord._maybe_start_motion_check()
        await coord._check_task
    assert coord.state.is_moving
    assert coord.state.last_motion_check is not None


async def test_movement_check_skips_quietly(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    coord = entry.runtime_data
    coord._next_check_mono = 0
    with patch(f"{COORD}.establish_connection", AsyncMock()) as connect:
        # Find it or Sync holds the connection.
        async with coord._gatt_lock:
            coord._maybe_start_motion_check()
        assert coord._check_task is None
        # Out of range.
        coord.state.in_range = False
        coord._maybe_start_motion_check()
        assert coord._check_task is None
        coord.state.in_range = True
        # No scanner that can connect heard it lately (the device lookup is None).
        coord._maybe_start_motion_check()
        assert coord._check_task is None
        # Turned off.
        coord.motion_check_minutes = 0
        coord._maybe_start_motion_check()
        assert coord._check_task is None
    connect.assert_not_called()


async def test_movement_check_backs_off_after_failures(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY, "motion_check_minutes": 10})
    coord = entry.runtime_data
    a, b = _connect(FakeTag())
    with a, b, patch(f"{COORD}.establish_connection", AsyncMock(side_effect=TimeoutError)):
        for expected in (2, 4, 8, 8):
            coord._next_check_mono = 0
            coord._maybe_start_motion_check()
            await coord._check_task  # never raises
            wait_min = (coord._next_check_mono - time.monotonic()) / 60
            assert expected * 10 - 1 < wait_min <= expected * 10
    assert coord._check_failures == 4


async def test_find_it_cancels_a_running_check(hass, fake_bt) -> None:
    import asyncio

    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    coord = entry.runtime_data
    started = asyncio.Event()

    async def _slow_connect(*_a, **_k):
        started.set()
        await asyncio.sleep(30)

    a, b = _connect(FakeTag())
    with a, b, patch(f"{COORD}.establish_connection", _slow_connect):
        coord._next_check_mono = 0
        coord._maybe_start_motion_check()
        await started.wait()
    ring_tag = FakeTag(drop_every_second=False)
    a, b = _connect(ring_tag)
    with a, b:
        await coord.async_ring_tag(1)
    assert coord._check_task.cancelled()
    assert coord.ring_status == "rang"


async def test_adding_and_clearing_the_key_adds_and_removes_motion(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"presence_timeout": 600, "owner_key": ""})
    assert _entity(hass, "sensor", "motion_count") is None
    hass.config_entries.async_update_entry(entry, options={**entry.options, "owner_key": KEY})
    await hass.async_block_till_done()
    assert _entity(hass, "sensor", "motion_count") is not None
    assert entry.runtime_data.has_owner_key
    hass.config_entries.async_update_entry(entry, options={**entry.options, "owner_key": ""})
    await hass.async_block_till_done()
    for platform, key in MOTION:
        assert _entity(hass, platform, key) is None


async def test_restart_keeps_the_count_and_notices_movement(hass, fake_bt) -> None:
    stored = {**POLLUTED, "motion_source": "counter", "motion_count": 106, "last_motion": None}
    entry = await _setup(hass, fake_bt, {"owner_key": KEY}, store=stored)
    coord = entry.runtime_data
    assert coord.state.motion_count == 106
    coord._apply_counter_read(110)
    assert coord.state.is_moving


async def test_timer_tick_starts_a_due_check(hass, fake_bt) -> None:
    from homeassistant.util import dt as dt_util

    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    coord = entry.runtime_data
    tag = FakeTag(counter=7, drop_every_second=False)
    a, b = _connect(tag)
    with a, b:
        coord._async_refresh_cache_and_timeouts(dt_util.utcnow())
        assert coord._check_task is None  # first check waits 2 minutes after start
        coord._next_check_mono = 0
        coord._async_refresh_cache_and_timeouts(dt_util.utcnow())
        await coord._check_task
    assert coord.state.motion_count == 7


def _motion(hass) -> str:
    return hass.states.get(_entity(hass, "binary_sensor", "moving")).state


def _issue(hass):
    from homeassistant.helpers import issue_registry as ir

    return ir.async_get(hass).async_get_issue(DOMAIN, f"owner_key_rejected_{ENTRY_ID}")


async def _check(coord) -> None:
    coord._next_check_mono = 0
    coord._maybe_start_motion_check()
    await coord._check_task


async def test_motion_is_unknown_until_the_counter_is_read(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    assert _motion(hass) == "unknown"
    a, b = _connect(FakeTag(drop_every_second=False))
    with a, b:
        await _check(entry.runtime_data)
    await hass.async_block_till_done()
    assert _motion(hass) == "off"


async def test_motion_after_a_restart_depends_on_the_age_of_the_last_read(hass, fake_bt) -> None:
    """A recent read stands. An old one does not: Motion is unknown until the next read."""
    import datetime as dt

    from homeassistant.util import dt as dt_util

    read = dt_util.utcnow() - dt.timedelta(minutes=40)
    stored = {
        **POLLUTED, "motion_source": "counter", "motion_count": 106, "last_motion": None,
        "last_motion_check": read.isoformat(),
    }
    entry = await _setup(hass, fake_bt, {"owner_key": KEY}, store=stored)
    coord = entry.runtime_data
    assert _motion(hass) == "off"
    # Six intervals of 30 minutes without a read, whatever the reason.
    coord.state.last_motion_check = dt_util.utcnow() - dt.timedelta(minutes=181)
    coord._async_refresh_cache_and_timeouts(dt_util.utcnow())
    assert _motion(hass) == "unknown"
    # With the timed checks off there is no interval, so the last read stands.
    coord.motion_check_minutes = 0
    coord._async_refresh_cache_and_timeouts(dt_util.utcnow())
    assert _motion(hass) == "off"


async def test_rejected_key_in_a_timed_check_shows_under_repairs(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    coord = entry.runtime_data
    a, b = _connect(FakeTag(drop_every_second=False, key_ok=False))
    with a, b:
        await _check(coord)
    await hass.async_block_till_done()
    assert _motion(hass) == "unknown"
    issue = _issue(hass)
    assert issue is not None and issue.translation_key == "owner_key_rejected"
    assert issue.translation_placeholders == {"name": "ONE-KEY tag BBCC"}
    assert KEY not in repr(issue)
    # A good read clears it.
    a, b = _connect(FakeTag(drop_every_second=False))
    with a, b:
        await _check(coord)
    assert _issue(hass) is None


async def test_a_new_key_or_unload_clears_the_repair(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    coord = entry.runtime_data
    coord._raise_owner_key_issue()
    hass.config_entries.async_update_entry(entry, options={"owner_key": "8899aabbccddeeff"})
    await hass.async_block_till_done()
    assert _issue(hass) is None
    coord._raise_owner_key_issue()
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert _issue(hass) is None


async def test_a_failed_connection_is_not_a_rejected_key(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    a, b = _connect(FakeTag())
    with a, b, patch(f"{COORD}.establish_connection", AsyncMock(side_effect=TimeoutError)):
        await _check(entry.runtime_data)
    assert _issue(hass) is None


async def test_sync_with_a_denied_counter_read_names_the_key(hass, fake_bt) -> None:
    """The tag accepts the open but then denies the read (error 0x1004)."""
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    tag = FakeTag(drop_every_second=False)
    answer = tag.write_gatt_char

    async def _deny(uuid, data, response=False):
        if data[3:5] == b"\xa0\x56":
            tag._reply(0x83, data[1], struct.pack(">H", 0x1004))
        else:
            await answer(uuid, data, response)

    tag.write_gatt_char = _deny
    a, b = _connect(tag)
    with a, b, patch(f"{COORD}.KEYED_READ_PAUSE_SECONDS", 0.01), pytest.raises(HomeAssistantError) as err:
        await entry.runtime_data.async_sync_telemetry()
    assert err.value.translation_key == "owner_key_rejected"


async def _count_off_to_on(hass) -> list:
    """Home Assistant's own state trigger, set up as in the README example."""
    from homeassistant.components.homeassistant.triggers import state as state_trigger

    config = await state_trigger.async_validate_trigger_config(hass, {
        "platform": "state", "entity_id": _entity(hass, "binary_sensor", "moving"),
        "from": "off", "to": "on",
    })
    fired: list = []

    async def _action(variables, context=None) -> None:
        fired.append(variables["trigger"])

    await state_trigger.async_attach_trigger(hass, config, _action, {
        "trigger_data": {"id": "0", "idx": "0", "alias": None}, "name": "test",
        "domain": "automation", "home_assistant_start": False, "variables": {},
    })
    return fired


def _read_minutes_ago(minutes: int) -> dict:
    """Store as 0.2.8 left it, with the counter last read this long ago."""
    import datetime as dt

    from homeassistant.util import dt as dt_util

    read = (dt_util.utcnow() - dt.timedelta(minutes=minutes)).isoformat()
    return {**POLLUTED, "motion_source": "counter", "motion_count": 106,
            "last_motion": None, "last_motion_check": read}


@pytest.mark.parametrize("minutes", [40, 200])
@pytest.mark.parametrize(("counter", "times"), [(110, 1), (106, 0), (3, 0)])
async def test_off_to_on_automation_after_an_upgrade(hass, fake_bt, minutes, counter, times) -> None:
    """Fires once for real movement, also when Motion was unknown before the read."""
    entry = await _setup(hass, fake_bt, {"owner_key": KEY}, store=_read_minutes_ago(minutes))
    assert _motion(hass) == ("off" if minutes == 40 else "unknown")
    fired = await _count_off_to_on(hass)
    a, b = _connect(FakeTag(counter=counter, drop_every_second=False))
    with a, b:
        await _check(entry.runtime_data)
    await hass.async_block_till_done()
    assert len(fired) == times
    assert _motion(hass) == ("on" if times else "off")


async def test_off_to_on_automation_after_a_gap_in_reads(hass, fake_bt) -> None:
    """Read, then nothing for over 6 intervals, then a read that finds movement."""
    import datetime as dt

    from homeassistant.util import dt as dt_util

    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    coord = entry.runtime_data
    fired = await _count_off_to_on(hass)
    tag = FakeTag(counter=99, drop_every_second=False)
    a, b = _connect(tag)
    with a, b:
        await _check(coord)  # the very first read is a baseline, not a movement
        assert _motion(hass) == "off" and not fired
        coord.state.last_motion_check -= dt.timedelta(minutes=181)
        coord._async_refresh_cache_and_timeouts(dt_util.utcnow())
        assert _motion(hass) == "unknown"
        tag.counter, tag.is_connected = 100, True
        await _check(coord)
    await hass.async_block_till_done()
    assert len(fired) == 1


async def test_movement_shows_even_when_the_rest_of_a_sync_fails(hass, fake_bt) -> None:
    """The counter was read, then the link dropped. Motion does not wait for a later update."""
    from bleak.exc import BleakError

    entry = await _setup(hass, fake_bt, {"owner_key": KEY}, store=_read_minutes_ago(200))
    fired = await _count_off_to_on(hass)
    tag = FakeTag(counter=110, drop_every_second=False)
    answer = tag.write_gatt_char

    async def _drop(uuid, data, response=False):
        if data[0] == 0x7E:
            raise BleakError("link lost")
        await answer(uuid, data, response)

    tag.write_gatt_char = _drop
    a, b = _connect(tag)
    with a, b, pytest.raises(HomeAssistantError):
        await entry.runtime_data.async_sync_telemetry()
    await hass.async_block_till_done()
    assert _motion(hass) == "on" and len(fired) == 1


@pytest.mark.parametrize("old_key_ok", [False, True])
async def test_key_changed_during_a_check(hass, fake_bt, old_key_ok) -> None:
    """The check ends with the old key: no message about it, and the new key is still tried soon."""
    import asyncio

    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    coord = entry.runtime_data
    tag = FakeTag(drop_every_second=False, key_ok=old_key_ok)
    answer = tag.write_gatt_char
    sent, go = asyncio.Event(), asyncio.Event()

    async def _slow(uuid, data, response=False):
        sent.set()
        await go.wait()
        await answer(uuid, data, response)

    tag.write_gatt_char = _slow
    a, b = _connect(tag)
    with a, b:
        coord._next_check_mono = 0
        coord._maybe_start_motion_check()
        await sent.wait()
        hass.config_entries.async_update_entry(entry, options={"owner_key": "8899aabbccddeeff"})
        await asyncio.sleep(0.01)
        go.set()
        await coord._check_task
    assert entry.runtime_data is coord  # changed in place, not reloaded
    assert _issue(hass) is None
    assert coord._check_failures == 0
    assert coord._next_check_mono <= time.monotonic() + 120
    # The session is closed with the key that opened it.
    sessions = [c[5:13] for c in tag.commands if c[3:5] == b"\x00\x3b"]
    assert sessions == [bytes.fromhex(KEY)] * (2 if old_key_ok else 1)


async def test_a_busy_tag_is_not_a_rejected_key(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    tag = FakeTag()

    async def _busy(_uuid, data, response=False):
        tag._reply(0x83, data[1], struct.pack(">H", 0x1006))

    tag.write_gatt_char = _busy
    a, b = _connect(tag)
    with a, b:
        await _check(entry.runtime_data)
    assert entry.runtime_data._check_failures == 1
    assert _issue(hass) is None


async def test_turning_the_checks_off_clears_the_repair(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    entry.runtime_data._raise_owner_key_issue()
    hass.config_entries.async_update_entry(entry, options={"owner_key": KEY, "motion_check_minutes": 0})
    await hass.async_block_till_done()
    assert _issue(hass) is None


async def test_a_refused_key_after_the_checks_were_turned_off_shows_no_repair(hass, fake_bt) -> None:
    """The checks are turned off while one is still running, then the tag refuses the key."""
    entry = await _setup(hass, fake_bt, {"owner_key": KEY})
    coord = entry.runtime_data
    tag = FakeTag(drop_every_second=False, key_ok=False)
    answer = tag.write_gatt_char

    async def _turned_off_meanwhile(*args, **kwargs):
        coord.motion_check_minutes = 0
        return await answer(*args, **kwargs)

    tag.write_gatt_char = _turned_off_meanwhile
    a, b = _connect(tag)
    with a, b:
        await _check(coord)
    assert coord._check_failures == 1
    assert _issue(hass) is None
