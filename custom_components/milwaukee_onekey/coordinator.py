"""Passive BLE & brief connect-act-disconnect coordinator for Milwaukee ONE-KEY tags."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
import datetime as dt
from datetime import timedelta
import logging
import re
import time
from typing import Any

from bleak import BleakClient
from bleak.exc import BleakCharacteristicNotFoundError, BleakError
from bleak_retry_connector import (
    BleakClientWithServiceCache,
    establish_connection,
)

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from homeassistant.util.file import WriteError

from .const import (
    CACHE_REFRESH_INTERVAL_SECONDS,
    CHECK_CONNECT_MAX_ATTEMPTS,
    CONF_MOTION_CHECK_MINUTES,
    CONF_OWNER_KEY,
    CONF_PRESENCE_TIMEOUT,
    CONNECT_MAX_ATTEMPTS,
    CONNECT_TIMEOUT_SECONDS,
    CONNECTABLE_RECENT_SECONDS,
    DEFAULT_MODEL,
    DEFAULT_MOTION_CHECK_MINUTES,
    DEFAULT_PRESENCE_TIMEOUT,
    DOMAIN,
    FIRST_MOTION_CHECK_DELAY_SECONDS,
    GATT_COOLDOWN_SECONDS,
    GATT_SESSION_TIMEOUT_SECONDS,
    KEYED_READ_ATTEMPTS,
    KEYED_READ_PAUSE_SECONDS,
    MOTION_CHECK_MAX_BACKOFF,
    MOTION_HOLD_SECONDS,
    MOTION_UNKNOWN_AFTER_INTERVALS,
    REPLY_TIMEOUT_SECONDS,
    STORAGE_VERSION,
    UUID_CHAR_FIRMWARE_REV,
    WAKE_WAIT_TIMEOUT_SECONDS,
)
from .models import OneKeyTagState
from .protocol import (
    CMD_ATTR_RW,
    CMD_READ_FIRMWARE,
    CMD_READ_STATUS,
    ERROR_BUSY,
    ERROR_CODES,
    ERROR_DENIED,
    OneKeyProtocolError,
    REG_MOTION_SUMMARY,
    RESP_ACK,
    RESP_DATA,
    RESP_ERROR,
    UUID_CHAR_COMMAND_PIPE,
    build_attr_read_command,
    build_play_tone_command,
    build_rtc_sync_command,
    build_session_auth_command,
    decode_onekey_advertisement,
    decode_reply,
    encode_command,
    format_firmware_bytes,
    motion_counter_step,
    parse_motion_summary_a056,
    parse_owner_key_hex,
)

_LOGGER = logging.getLogger(__name__)
_TRAILING_MAC_RE = re.compile(r"\s*\((?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\)\s*$")


def _scanner_friendly_name(hass: HomeAssistant, source: str | None) -> str | None:
    """Return scanner friendly name with trailing adapter MAC parenthetical stripped."""
    if not source:
        return None
    scanner = bluetooth.async_scanner_by_source(hass, source)
    if scanner is not None and getattr(scanner, "name", None):
        cleaned = _TRAILING_MAC_RE.sub("", str(scanner.name)).strip()
        return cleaned or "Bluetooth Scanner"
    return "Bluetooth Adapter"


def _entry_ids(device: dr.DeviceEntry) -> list[str]:
    """Return the config entry ids of a device, on newer and older Home Assistant."""
    if hasattr(type(device), "config_entry_id") or "config_entry_id" in vars(device):
        return [device.config_entry_id] if device.config_entry_id else []
    return list(getattr(device, "config_entries", ()) or ())


def _receiver_devices(registry: dr.DeviceRegistry, source: str) -> list[dr.DeviceEntry]:
    """Return the registry devices that carry the receiver's address."""
    found: list[dr.DeviceEntry] = []
    for connection in (
        (dr.CONNECTION_BLUETOOTH, source.upper()),
        (dr.CONNECTION_NETWORK_MAC, source.lower()),
    ):
        if hasattr(registry, "async_get_devices"):  # Home Assistant 2026.12 and later.
            matches = registry.async_get_devices(connections={connection})
        else:
            matches = [d for d in [registry.async_get_device(connections={connection})] if d]
        found.extend(d for d in matches if d not in found)
    return found


def scanner_room_name(hass: HomeAssistant, source: str | None) -> str | None:
    """Return the room (area) of the adapter or proxy that heard the tag.

    A proxy shows up as an ESPHome device and a bluetooth device, and the
    room can sit on either. Look at the devices with the receiver's address
    first, then the device they hang off (via_device_id), then the other
    devices of the same config entry. Every step is an indexed lookup, so
    this is cheap enough to run on each advert, and a proxy moved to another
    room shows at once.
    """
    if not source:
        return None
    registry = dr.async_get(hass)
    devices = _receiver_devices(registry, source)
    area_id = next((d.area_id for d in devices if d.area_id), None)
    if area_id is None:
        for device in devices:
            via = getattr(device, "via_device_id", None)
            parent = registry.async_get(via) if via else None
            if parent is not None and parent.area_id:
                area_id = parent.area_id
                break
    if area_id is None:
        for device in devices:
            for entry_id in _entry_ids(device):
                area_id = next(
                    (
                        d.area_id
                        for d in dr.async_entries_for_config_entry(registry, entry_id)
                        if d.area_id
                    ),
                    None,
                )
                if area_id:
                    break
            if area_id:
                break
    if area_id is None:
        return None
    area = ar.async_get(hass).async_get_area(area_id)
    return area.name if area else None


def _when(moment: dt.datetime) -> str:
    """Plain local time, with the date when it was not today."""
    local = dt_util.as_local(moment)
    clock = local.strftime("%-I:%M %p")
    if local.date() == dt_util.now().date():
        return clock
    return f"{local.strftime('%b')} {local.day}, {clock}"


def _describe_reply(packet: bytes | None) -> str:
    """Reply type and error code of a tag reply, for the debug log. Never its bytes."""
    if packet is None:
        return "no reply"
    try:
        reply = decode_reply(packet)
    except OneKeyProtocolError as err:
        return f"unreadable reply ({err})"
    if reply.reply_type == RESP_ACK:
        return "accepted (0x80)"
    if reply.reply_type == RESP_DATA:
        return f"data (0x81), {len(reply.payload)} bytes"
    code = reply.error_code
    if code is None:
        return "error (0x83), no code"
    return f"error (0x83), code 0x{code:04X} {ERROR_CODES.get(code, 'unknown')}"


class MilwaukeeOneKeyCoordinator(DataUpdateCoordinator[OneKeyTagState]):
    """Passive BLE tracker + wake-aware connect-act-disconnect GATT controller."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.address: str = entry.data["address"].upper()
        self.presence_timeout_s: int = int(
            entry.options.get(CONF_PRESENCE_TIMEOUT, DEFAULT_PRESENCE_TIMEOUT)
        )
        self._owner_key: bytes | None = self._load_owner_key(entry)
        self.motion_check_minutes: int = self._load_check_minutes(entry)
        self.state = OneKeyTagState(
            address=self.address,
            name=entry.title or DEFAULT_MODEL,
            tag_id_hex=entry.data.get("tag_id_hex"),
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=None,  # Purely passive BLE; zero background GATT polling!
        )
        self.data = self.state
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._gatt_lock = asyncio.Lock()
        self._wake_event = asyncio.Event()
        self._active_gatt_task: asyncio.Task[None] | None = None
        self._last_adv_mono: float = float("-inf")
        self._last_motion_mono: float = 0.0
        self._last_sync_mono: float = 0.0
        self._unsub_adv: CALLBACK_TYPE | None = None
        self._unsub_timer: CALLBACK_TYPE | None = None
        self._unsub_stop: CALLBACK_TYPE | None = None
        self._unsub_registry: list[CALLBACK_TYPE] = []
        self._stopping: bool = False
        self._started_mono: float = time.monotonic()
        self._owner_key_rejected: bool = False
        # Result of the keyed part of the last session: ok, rejected, busy or no_reply.
        self._keyed_result: str | None = None
        # Movement checks (owner key only): short keyed reads of the counter.
        self._check_task: asyncio.Task[None] | None = None
        self._checking: bool = False
        self._check_failures: int = 0
        self._check_skip_reason: str | None = None  # last one logged
        self._next_check_mono: float = time.monotonic() + FIRST_MOTION_CHECK_DELAY_SECONDS
        # Find it progress for the card and the ring status sensor (memory only).
        self.ring_status: str = "idle"
        self.ring_status_changed: dt.datetime | None = None

    @staticmethod
    def _load_owner_key(entry: ConfigEntry) -> bytes | None:
        raw = str(entry.options.get(CONF_OWNER_KEY, entry.data.get(CONF_OWNER_KEY, ""))).strip()
        if not raw:
            return None
        try:
            return parse_owner_key_hex(raw)
        except ValueError:
            return None

    @staticmethod
    def _load_check_minutes(entry: ConfigEntry) -> int:
        raw = entry.options.get(CONF_MOTION_CHECK_MINUTES)
        if raw is None:  # 0 is a real value: checks off.
            return DEFAULT_MOTION_CHECK_MINUTES
        try:
            return max(0, int(raw))
        except (TypeError, ValueError):
            return DEFAULT_MOTION_CHECK_MINUTES

    @property
    def has_owner_key(self) -> bool:
        """True when the owner key is set, so the motion counter can be read."""
        return self._owner_key is not None

    @callback
    def apply_options(self) -> None:
        """Apply updated options in place without duplicating the GATT lock."""
        self.presence_timeout_s = int(
            self.entry.options.get(CONF_PRESENCE_TIMEOUT, DEFAULT_PRESENCE_TIMEOUT)
        )
        old_key, old_minutes = self._owner_key, self.motion_check_minutes
        self._owner_key = self._load_owner_key(self.entry)
        self.motion_check_minutes = self._load_check_minutes(self.entry)
        if old_key != self._owner_key or self.motion_check_minutes <= 0:
            self._clear_owner_key_issue()
        if old_key != self._owner_key or old_minutes != self.motion_check_minutes:
            self._check_failures = 0
            self._next_check_mono = time.monotonic() + FIRST_MOTION_CHECK_DELAY_SECONDS
        self.async_update_listeners()

    async def _async_update_data(self) -> OneKeyTagState:
        """Return current passive state if homeassistant.update_entity is called."""
        return self.state

    @callback
    def _set_ring_status(self, status: str) -> None:
        self.ring_status = status
        self.ring_status_changed = dt_util.utcnow()
        if not self._stopping:
            self.async_update_listeners()

    def _error(self, key: str, **placeholders: str) -> HomeAssistantError:
        return HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key=key,
            translation_placeholders={"name": self.state.name, **placeholders},
        )

    async def async_start(self) -> None:
        """Restore persisted telemetry from Store and register passive BLE listeners."""
        self._stopping = False
        self._started_mono = time.monotonic()
        self._next_check_mono = self._started_mono + FIRST_MOTION_CHECK_DELAY_SECONDS
        stored = await self._store.async_load()
        self.state.restore_from_store(stored)
        self._update_motion_known()

        self._unsub_adv = bluetooth.async_register_callback(
            self.hass,
            self._async_on_advertisement,
            bluetooth.BluetoothCallbackMatcher(address=self.address, connectable=False),
            bluetooth.BluetoothScanningMode.PASSIVE,
        )
        self._unsub_timer = async_track_time_interval(
            self.hass,
            self._async_refresh_cache_and_timeouts,
            timedelta(seconds=CACHE_REFRESH_INTERVAL_SECONDS),
        )
        # A proxy moved to another room, or a room renamed: show it now.
        self._unsub_registry = [
            self.hass.bus.async_listen(event_type, self._async_registry_changed)
            for event_type in (dr.EVENT_DEVICE_REGISTRY_UPDATED, ar.EVENT_AREA_REGISTRY_UPDATED)
        ]
        self._unsub_stop = self.hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, self._async_on_hass_stop
        )

        svc_info = bluetooth.async_last_service_info(
            self.hass, self.address, connectable=False
        )
        if svc_info is not None:
            self._ingest_service_info(svc_info, from_cache=True)

        self._sync_device_registry_versions()

    @callback
    def _async_registry_changed(self, _event: Event) -> None:
        svc_info = bluetooth.async_last_service_info(
            self.hass, self.address, connectable=False
        )
        if svc_info is not None and not self._stopping:
            self._ingest_service_info(svc_info, from_cache=True)

    @callback
    def _async_on_hass_stop(self, _event: Event) -> None:
        self._unsub_stop = None
        # Home Assistant does not unload entries when it stops. This puts the
        # last heard time in its final write.
        self._schedule_store_save()
        self._stopping = True
        self._wake_event.set()
        if self._active_gatt_task and not self._active_gatt_task.done():
            self._active_gatt_task.cancel()
        if self._check_task and not self._check_task.done():
            self._check_task.cancel()

    async def async_stop(self) -> None:
        """Unsubscribe callbacks, cancel any pending GATT wait, and flush Store."""
        was_stopping = self._stopping
        self._stopping = True
        self._wake_event.set()
        if self._unsub_stop:
            self._unsub_stop()
            self._unsub_stop = None
        if self._unsub_adv:
            self._unsub_adv()
            self._unsub_adv = None
        for unsub in self._unsub_registry:
            unsub()
        self._unsub_registry = []
        if self._unsub_timer:
            self._unsub_timer()
            self._unsub_timer = None
        if self._check_task and not self._check_task.done():
            self._check_task.cancel()
            try:
                await self._check_task
            except (asyncio.CancelledError, HomeAssistantError):
                pass
        self._check_task = None
        if self._active_gatt_task and not self._active_gatt_task.done():
            self._active_gatt_task.cancel()
            try:
                await self._active_gatt_task
            except (asyncio.CancelledError, HomeAssistantError):
                pass
        self._active_gatt_task = None
        self._clear_owner_key_issue()
        if not was_stopping:
            try:
                await self._store.async_save(self.state.to_store())
            except WriteError as err:
                # Raised from Home Assistant 2027.1 on. The entry must unload all the same.
                _LOGGER.error("Could not save the state of %s: %s", self.entry.title, err)

    def _schedule_store_save(self) -> None:
        if not self._stopping:
            self._store.async_delay_save(self.state.to_store, 60.0)

    def _sync_device_registry_versions(self) -> None:
        if not self.state.fw_version:
            return
        dev_reg = dr.async_get(self.hass)
        if hasattr(dev_reg, "async_get_device_by_identifier"):
            device = dev_reg.async_get_device_by_identifier(
                (DOMAIN, self.address), self.entry.entry_id
            )
        else:
            device = dev_reg.async_get_device(identifiers={(DOMAIN, self.address)})
        if device is not None:
            dev_reg.async_update_device(device.id, sw_version=self.state.fw_version)

    @callback
    def _async_on_advertisement(
        self,
        service_info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        self._ingest_service_info(service_info, from_cache=False)

    @callback
    def _ingest_service_info(
        self,
        service_info: bluetooth.BluetoothServiceInfoBleak,
        *,
        from_cache: bool,
    ) -> None:
        if self._stopping:
            return
        adv_age = max(0.0, bluetooth.MONOTONIC_TIME() - service_info.time)
        now_mono = time.monotonic()
        effective_adv_mono = now_mono - adv_age
        is_new_advert = effective_adv_mono > self._last_adv_mono + 0.25

        if is_new_advert:
            self._last_adv_mono = effective_adv_mono
            self.state.last_seen = dt_util.utcnow() - timedelta(seconds=adv_age)
            if adv_age < 8.0:
                self._wake_event.set()

        dirty_store = False
        in_range = adv_age <= float(self.presence_timeout_s)
        if in_range or self.state.in_range is not None or not self._just_started():
            dirty_store = in_range != self.state.in_range
            self.state.in_range = in_range
        if in_range:
            self.state.rssi = service_info.rssi
            self.state.nearest_scanner = _scanner_friendly_name(
                self.hass, service_info.source
            )
            # Looked up on each advert, so a proxy moved to another room shows
            # without a restart. Kept when the tag goes out of range, so the
            # card can say where it was last heard.
            room = scanner_room_name(self.hass, service_info.source)
            if room != self.state.room:
                self.state.room = room
                dirty_store = True
        else:
            self.state.rssi = None
            self.state.nearest_scanner = None

        decoded = decode_onekey_advertisement(
            service_info.manufacturer_data, service_info.service_uuids
        )
        if decoded is not None:
            if decoded.is_activated is not None and decoded.is_activated != self.state.is_activated:
                self.state.is_activated = decoded.is_activated
                dirty_store = True
            if decoded.tag_id_hex and decoded.tag_id_hex != self.state.tag_id_hex:
                self.state.tag_id_hex = decoded.tag_id_hex
                dirty_store = True
            if decoded.sensor_byte is not None and decoded.sensor_byte != self.state.sensor_byte:
                self.state.sensor_byte = decoded.sensor_byte
                dirty_store = True
            if decoded.status_flags is not None and decoded.status_flags != self.state.status_flags:
                self.state.status_flags = decoded.status_flags
                dirty_store = True
            if decoded.calibrated_rssi_1m is not None and decoded.calibrated_rssi_1m != self.state.calibrated_rssi_1m:
                self.state.calibrated_rssi_1m = decoded.calibrated_rssi_1m
                dirty_store = True
            if decoded.battery_pct is not None and decoded.battery_pct != self.state.battery_pct:
                self.state.battery_pct = decoded.battery_pct
                dirty_store = True
            # Adverts carry no motion (measured 12/17/2026). Motion comes only
            # from the tag's counter, read with the owner key.

        if dirty_store:
            self._schedule_store_save()

        self.async_update_listeners()

    @callback
    def _async_refresh_cache_and_timeouts(self, _now: dt.datetime) -> None:
        """Memory-only cache check (never scans or connects to the tag)."""
        if self._stopping:
            return
        svc_info = bluetooth.async_last_service_info(
            self.hass, self.address, connectable=False
        )
        if svc_info is not None:
            self._ingest_service_info(svc_info, from_cache=True)

        now_mono = time.monotonic()
        changed = False
        if self.state.in_range is None and not self._just_started():
            self.state.in_range = False
            changed = True
        if self.state.in_range:
            if (now_mono - self._last_adv_mono) > float(self.presence_timeout_s):
                self.state.in_range = False
                self.state.rssi = None
                self.state.nearest_scanner = None
                changed = True
        if changed:
            self._schedule_store_save()
        if self._update_motion_known():
            changed = True
        if self.state.is_moving and self._last_motion_mono > 0:
            if (now_mono - self._last_motion_mono) > MOTION_HOLD_SECONDS:
                self.state.is_moving = False
                changed = True
        if changed:
            self.async_update_listeners()
        self._maybe_start_motion_check()

    def _just_started(self) -> bool:
        """True until the away time has passed since start, so silence means nothing yet."""
        return (time.monotonic() - self._started_mono) <= float(self.presence_timeout_s)

    # Movement checks ---------------------------------------------------------

    def _recent_connectable_device(self) -> Any:
        """The tag's BLE device if a scanner that can connect heard it lately.

        The tag beacons every 3 s, but scanners miss most packets and Home
        Assistant does not report a repeat of the same advert, so the time
        seen here can be a minute old while the tag is right there.
        """
        svc = bluetooth.async_last_service_info(self.hass, self.address, connectable=True)
        if svc is None or (bluetooth.MONOTONIC_TIME() - svc.time) > CONNECTABLE_RECENT_SECONDS:
            return None
        return bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )

    def _motion_known(self) -> bool:
        """True when the motion counter was read, and not too long ago.

        A read from before a restart counts. With the timed checks off there
        is no interval to measure against, so the last read stands.
        """
        if self.state.motion_count is None:
            return False
        if self.motion_check_minutes <= 0:
            return True
        if self.state.last_motion_check is None:
            return False
        limit = timedelta(minutes=self.motion_check_minutes * MOTION_UNKNOWN_AFTER_INTERVALS)
        return dt_util.utcnow() - self.state.last_motion_check <= limit

    @callback
    def _update_motion_known(self) -> bool:
        """Make Motion unknown, or off again, to match. Returns True on a change."""
        known = self._motion_known()
        if known == (self.state.is_moving is not None):
            return False
        self.state.is_moving = False if known else None
        return True

    @property
    def _owner_key_issue_id(self) -> str:
        return f"owner_key_rejected_{self.entry.entry_id}"

    @callback
    def _raise_owner_key_issue(self) -> None:
        """Tell the user under Repairs that the timed checks cannot use the key."""
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self._owner_key_issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="owner_key_rejected",
            translation_placeholders={"name": self.state.name},
        )

    @callback
    def _clear_owner_key_issue(self) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, self._owner_key_issue_id)

    def _check_blocked_by(self) -> str | None:
        """Why a due movement check cannot run now, or None when it can."""
        if self._gatt_lock.locked():
            return "Find it or Sync is running"
        if not self.state.in_range:
            return "the tag is not in range"
        if bluetooth.async_scanner_count(self.hass, connectable=True) == 0:
            return "no Bluetooth adapter or proxy can connect"
        if self._recent_connectable_device() is None:
            return "no adapter or proxy that can connect heard the tag lately"
        return None

    @callback
    def _maybe_start_motion_check(self) -> None:
        """Start a movement check when one is due. A skip only goes to the debug log."""
        if (
            self._stopping
            or self._owner_key is None
            or self.motion_check_minutes <= 0
            or time.monotonic() < self._next_check_mono
            or (self._check_task is not None and not self._check_task.done())
        ):
            return
        blocked = self._check_blocked_by()
        if blocked != self._check_skip_reason:  # runs every 15 s: log a reason once
            self._check_skip_reason = blocked
            if blocked is not None:
                _LOGGER.debug("Movement check for %s is due but skipped: %s", self.state.name, blocked)
        if blocked is not None:
            return
        self._check_task = self.hass.async_create_background_task(
            self._async_motion_check(), f"{DOMAIN} movement check {self.state.name}"
        )

    async def _async_motion_check(self) -> None:
        """One short keyed connection to read the motion counter. Never raises."""
        interval = max(1, self.motion_check_minutes) * 60.0
        key = self._owner_key
        self._checking = True
        try:
            await self._run_short_gatt_session(tone=None, check=True)
        except asyncio.CancelledError:
            # Find it or a stop took over. Try again at the next interval.
            self._next_check_mono = time.monotonic() + interval
            raise
        except Exception as err:  # noqa: BLE001 - a check must never surface
            if key != self._owner_key:
                # Says nothing about the new key, whose first check is already set.
                _LOGGER.debug(
                    "Movement check for %s failed, but the owner key was changed meanwhile",
                    self.state.name,
                )
                return
            self._check_failures += 1
            if (
                getattr(err, "translation_key", None) == "owner_key_rejected"
                and self.motion_check_minutes > 0  # Turned off while this one ran.
            ):
                self._raise_owner_key_issue()
            backoff = min(2**self._check_failures, MOTION_CHECK_MAX_BACKOFF)
            self._next_check_mono = time.monotonic() + interval * backoff
            _LOGGER.debug(
                "Movement check for %s failed (%s), next in %d min",
                self.state.name,
                getattr(err, "translation_key", None) or type(err).__name__,
                int(interval * backoff / 60),
            )
        else:
            self._check_failures = 0
            if key == self._owner_key:
                self._next_check_mono = time.monotonic() + interval
        finally:
            self._checking = False

    @callback
    def _apply_counter_read(self, counter: int) -> None:
        """Turn one read of the tag's motion counter into Motion and Last Motion.

        The counter says that the tag moved, not when. Last Motion is the time
        of the read that noticed the change.
        """
        kind, moves = motion_counter_step(self.state.motion_count, counter)
        now = dt_util.utcnow()
        self.state.motion_count = counter & 0xFFFF
        self.state.last_motion_check = now
        if moves > 0:
            self.state.last_motion = now
        if self._update_motion_known():
            # Show off before on, so an automation from off to on still fires
            # when Motion was unknown before this read.
            self.async_update_listeners()
        self._clear_owner_key_issue()
        if moves > 0:
            self.state.is_moving = True
            self._last_motion_mono = time.monotonic()
        # Now, not at the end of the session, which can still fail.
        self.async_update_listeners()
        _LOGGER.debug("Motion counter for %s: %s (%d)", self.state.name, kind, moves)
        self._schedule_store_save()

    async def _await_fresh_connectable_device(self) -> Any:
        """Return the tag's device at once if heard lately, else wait for it."""
        if self._stopping:
            raise self._error("unloading")
        if bluetooth.async_scanner_count(self.hass, connectable=True) == 0:
            raise self._error("no_connectable_bluetooth")
        # Fail fast when the tag has been away longer than the presence timeout,
        # but not right after a restart, before the first advert had a chance.
        if (
            not self.state.in_range
            and self.state.last_seen is not None
            and (time.monotonic() - self._started_mono) > float(self.presence_timeout_s)
        ):
            raise self._error(
                "tag_away",
                last_seen=_when(self.state.last_seen),
            )

        dev = self._recent_connectable_device()
        if dev is not None:
            return dev

        # Not heard lately by a scanner that can connect: poll every 0.5 s,
        # woken early by any new advert, until one does.
        deadline = time.monotonic() + WAKE_WAIT_TIMEOUT_SECONDS
        self._wake_event.clear()
        while time.monotonic() < deadline:
            if self._stopping:
                raise self._error("unloading")
            dev = self._recent_connectable_device()
            if dev is not None:
                return dev
            try:
                await asyncio.wait_for(self._wake_event.wait(), timeout=0.5)
                self._wake_event.clear()
            except TimeoutError:
                continue

        if self._stopping:
            raise self._error("unloading")
        raise self._error("tag_asleep", seconds=str(int(WAKE_WAIT_TIMEOUT_SECONDS)))

    async def _run_short_gatt_session(self, *, tone: int | None, check: bool = False) -> None:
        """Connect briefly, act, and disconnect at once to protect the coin cell.

        tone: ring the speaker. check: movement check (keyed counter read only,
        no waiting for the tag). Neither: Sync.
        """
        if self._stopping:
            raise self._error("unloading")
        if not check and self._check_task is not None and not self._check_task.done():
            # A movement check never holds up Find it or Sync.
            self._check_task.cancel()
            # asyncio.wait does not raise, so our own cancellation still propagates.
            await asyncio.wait([self._check_task])
        if self._gatt_lock.locked():
            raise self._error("busy")
        if tone is None and not check and self._last_sync_mono > 0:
            elapsed = time.monotonic() - self._last_sync_mono
            if elapsed < GATT_COOLDOWN_SECONDS:
                wait_rem = int(GATT_COOLDOWN_SECONDS - elapsed) + 1
                raise self._error("cooldown", seconds=str(wait_rem))

        what = "Movement check" if check else "Sync" if tone is None else f"Find it (tone {tone})"
        async with self._gatt_lock:
            started = time.monotonic()
            outcome = "cancelled"
            self._active_gatt_task = asyncio.current_task()
            client: BleakClient | None = None
            dirty = False
            ok = False
            if tone is not None:
                self._set_ring_status("waiting")
            try:
                if check:
                    ble_device = self._recent_connectable_device()
                    if ble_device is None:
                        raise self._error("cannot_connect")
                else:
                    ble_device = await self._await_fresh_connectable_device()
                if self._stopping:
                    raise self._error("unloading")
                if tone is not None:
                    self._set_ring_status("connecting")
                heard = bluetooth.async_last_service_info(
                    self.hass, self.address, connectable=True
                )
                _LOGGER.debug(
                    "%s for %s: connecting, last heard by %s",
                    what,
                    self.state.name,
                    _scanner_friendly_name(self.hass, heard.source if heard else None)
                    or "an unknown receiver",
                )
                connect_started = time.monotonic()
                async with asyncio.timeout(CONNECT_TIMEOUT_SECONDS):
                    client = await establish_connection(
                        BleakClientWithServiceCache,
                        ble_device,
                        self.state.name,
                        max_attempts=CHECK_CONNECT_MAX_ATTEMPTS if check else CONNECT_MAX_ATTEMPTS,
                    )
                _LOGGER.debug(
                    "%s for %s: connected in %.1f s",
                    what,
                    self.state.name,
                    time.monotonic() - connect_started,
                )
                async with asyncio.timeout(GATT_SESSION_TIMEOUT_SECONDS):
                    dirty = await self._execute_pipe_commands(client, tone=tone, check=check)
                if tone is None and not check:
                    self._last_sync_mono = time.monotonic()
                ok = True
                outcome = "done"
                if tone is None and self._keyed_result is not None:
                    outcome = f"done, motion counter read: {self._keyed_result}"
            except BleakCharacteristicNotFoundError as err:
                outcome = "failed, the tag's command characteristic was not found"
                if client is not None:
                    try:
                        await client.clear_cache()
                    except Exception:
                        pass
                raise self._error("cannot_connect") from err
            except HomeAssistantError as err:
                outcome = f"failed, {err.translation_key}"
                raise
            except (BleakError, TimeoutError, OSError, OneKeyProtocolError) as err:
                outcome = f"failed, {str(err) or type(err).__name__}"
                raise self._error("cannot_connect") from err
            except Exception as err:
                outcome = f"failed, {type(err).__name__}"
                raise
            finally:
                self._active_gatt_task = None
                _LOGGER.debug(
                    "%s for %s: %s, %.1f s in total",
                    what,
                    self.state.name,
                    outcome,
                    time.monotonic() - started,
                )
                if tone is not None and not self._stopping:
                    self._set_ring_status("rang" if ok else "failed")
                if client is not None and client.is_connected:
                    try:
                        async with asyncio.timeout(4.0):
                            await client.disconnect()
                    except Exception:
                        pass

            if not self._stopping:
                if dirty:
                    self._sync_device_registry_versions()
                    self._schedule_store_save()
                self.async_update_listeners()

    async def _execute_pipe_commands(
        self, client: BleakClient, *, tone: int | None, check: bool = False
    ) -> bool:
        """Execute either an immediate ring (tone != None) or a status/telemetry sync."""
        rx_queue: asyncio.Queue[bytes] = asyncio.Queue()
        await client.start_notify(
            UUID_CHAR_COMMAND_PIPE,
            lambda _, b: rx_queue.put_nowait(bytes(b)),
        )
        seq = 0

        async def _xfer(
            raw_cmd: bytes,
            expected_seq: int,
            timeout: float = REPLY_TIMEOUT_SECONDS,
            on_sent: Callable[[], None] | None = None,
        ) -> bytes | None:
            # Only the command and register number are logged, never the frame:
            # a write to register 0x003B holds the owner key.
            label = f"command 0x{raw_cmd[0]:02X}"
            if raw_cmd[0] == CMD_ATTR_RW:
                label += f" register 0x{raw_cmd[3:5].hex().upper()}"
            reply = await _send(raw_cmd, expected_seq, timeout, on_sent)
            _LOGGER.debug("%s: %s: %s", self.state.name, label, _describe_reply(reply))
            return reply

        async def _send(
            raw_cmd: bytes,
            expected_seq: int,
            timeout: float,
            on_sent: Callable[[], None] | None,
        ) -> bytes | None:
            while not rx_queue.empty():
                rx_queue.get_nowait()
            await client.write_gatt_char(UUID_CHAR_COMMAND_PIPE, raw_cmd, response=False)
            if on_sent is not None:
                on_sent()
            while True:
                try:
                    pkt = await asyncio.wait_for(rx_queue.get(), timeout=timeout)
                except TimeoutError:
                    return None
                if len(pkt) >= 2 and pkt[1] == expected_seq:
                    return pkt

        def _next_seq() -> int:
            nonlocal seq
            seq = (seq % 120) + 1
            return seq

        # Path A: Ring Speaker — send ONLY 0x77 and disconnect immediately (<0.5 s link time!)
        if tone is not None:
            s_tone = _next_seq()
            raw_rep = await _xfer(
                build_play_tone_command(s_tone, tone),
                s_tone,
                on_sent=lambda: self._set_ring_status("ringing"),
            )
            if raw_rep is None:
                raise OneKeyProtocolError("No ACK received from tag speaker")
            rep = decode_reply(raw_rep)
            if rep.reply_type == RESP_ERROR:
                if rep.error_code == ERROR_BUSY:
                    raise self._error("speaker_busy")
                raise self._error("ring_refused")
            if rep.reply_type != RESP_ACK:
                raise OneKeyProtocolError("Unexpected reply to speaker ring command")
            return False

        # Path B: movement check (keyed counter read only) or Sync. The keyed
        # part goes first, right after connecting, as in the 12/17/2026 test
        # where the open and the first read were answered.
        got_any = False
        dirty = False
        self._keyed_result = None
        if self._owner_key is not None:
            counter = await self._keyed_counter_read(_xfer, _next_seq, write_rtc=not check)
            if counter is not None:
                got_any = True
                self._apply_counter_read(counter)
        if check:
            if self._keyed_result == "rejected":
                raise self._error("owner_key_rejected")
            if self._keyed_result != "ok":
                raise self._error("motion_not_read")
            return False

        if self.state.fw_version is None:
            try:
                fw_b = bytes(await client.read_gatt_char(UUID_CHAR_FIRMWARE_REV))
                fw_s = format_firmware_bytes(fw_b)
                if fw_s:
                    self.state.fw_version = fw_s
                    got_any = True
                    dirty = True
            except Exception:
                pass

        s_st = _next_seq()
        r_st = await _xfer(encode_command(CMD_READ_STATUS, s_st), s_st)
        if r_st:
            dec_st = decode_reply(r_st)
            if dec_st.reply_type == RESP_DATA and dec_st.payload:
                got_any = True
                if self.state.status_flags != dec_st.payload[0]:
                    self.state.status_flags = dec_st.payload[0]
                    dirty = True

        s_fw = _next_seq()
        r_fw = await _xfer(encode_command(CMD_READ_FIRMWARE, s_fw), s_fw)
        if r_fw:
            dec_fw = decode_reply(r_fw)
            if dec_fw.reply_type == RESP_DATA:
                got_any = True
                fw_s = format_firmware_bytes(dec_fw.payload)
                if fw_s and fw_s != self.state.fw_version:
                    self.state.fw_version = fw_s
                    dirty = True

        if not got_any:
            raise OneKeyProtocolError("Tag did not respond to status/firmware queries")
        return dirty

    async def _keyed_counter_read(self, xfer, next_seq, *, write_rtc: bool) -> int | None:
        """Open the 0x003B owner-key session, read the 0xA056 counter, close.

        Sets self._keyed_result to ok, rejected, busy or no_reply. Every read is
        retried with a new sequence number after a short pause, because a
        second read sent soon after the first got no reply on the real tag.
        With write_rtc (Sync, not a movement check) and the counter read,
        the current time is then written to the tag's clock, register 0x0037.
        """
        key = self._owner_key  # kept, so the close uses the key of the open
        assert key is not None
        s_open = next_seq()
        r_open = await xfer(build_session_auth_command(s_open, key), s_open)
        if r_open is None:
            # Not retried: the same write also closes the session.
            self._keyed_result = "no_reply"
            return None
        dec_open = decode_reply(r_open)
        if dec_open.reply_type != RESP_ACK:
            # Busy or invalid state (0x1006) does not say the key is wrong.
            self._keyed_result = "busy" if dec_open.error_code == ERROR_BUSY else "rejected"
            return None
        counter: int | None = None
        denied = False
        try:
            for attempt in range(KEYED_READ_ATTEMPTS):
                if attempt:
                    await asyncio.sleep(KEYED_READ_PAUSE_SECONDS)
                s_ms = next_seq()
                r_ms = await xfer(build_attr_read_command(s_ms, REG_MOTION_SUMMARY, 0), s_ms)
                if r_ms is None:
                    continue
                dec_ms = decode_reply(r_ms)
                if dec_ms.reply_type != RESP_DATA:
                    # Denied although the open was accepted: the key did not unlock it.
                    denied = dec_ms.error_code == ERROR_DENIED
                    continue
                summary = parse_motion_summary_a056(dec_ms.payload)
                if summary is not None:
                    counter = summary.wake_count
                    if summary.sensor_current != self.state.sensor_byte:
                        self.state.sensor_byte = summary.sensor_current
                    break
            if write_rtc and counter is not None:
                now_epoch = int(time.time())
                if now_epoch > 1_700_000_000:
                    s_rtc = next_seq()
                    await xfer(build_rtc_sync_command(s_rtc, now_epoch), s_rtc)
        finally:
            s_close = next_seq()
            try:
                await xfer(build_session_auth_command(s_close, key), s_close, 1.0)
            except (BleakError, TimeoutError, OSError):
                pass
        if counter is not None:
            self._keyed_result = "ok"
        else:
            self._keyed_result = "rejected" if denied else "no_reply"
        return counter

    async def async_ring_tag(self, tone: int = 1) -> None:
        """Ring the tag's built-in speaker with Tone 1, 2, or 3 (zero key required)."""
        await self._run_short_gatt_session(tone=tone)

    async def async_sync_telemetry(self) -> None:
        """Read status and firmware, and with the owner key the motion counter.

        With a key set, Sync only reports success when the counter was read,
        and it sets the tag's clock (register 0x0037) once it has read it.
        """
        self._owner_key_rejected = False
        await self._run_short_gatt_session(tone=None)
        if self._keyed_result == "rejected":
            self._owner_key_rejected = True
        if self._owner_key_rejected:
            # The rest of the sync worked; only the owner key part was refused.
            raise self._error("owner_key_rejected")
        if self._owner_key is None:
            return
        if self._keyed_result != "ok":
            raise self._error("motion_not_read")
        # Counts as this interval's movement check.
        self._check_failures = 0
        self._next_check_mono = time.monotonic() + max(1, self.motion_check_minutes) * 60.0
