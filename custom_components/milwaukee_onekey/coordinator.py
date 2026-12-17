"""Passive BLE & brief connect-act-disconnect coordinator for Milwaukee ONE-KEY tags."""
from __future__ import annotations

import asyncio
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
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CACHE_REFRESH_INTERVAL_SECONDS,
    CONF_OWNER_KEY,
    CONF_PRESENCE_TIMEOUT,
    CONNECT_MAX_ATTEMPTS,
    DEFAULT_MODEL,
    DEFAULT_PRESENCE_TIMEOUT,
    DOMAIN,
    GATT_COOLDOWN_SECONDS,
    GATT_SESSION_TIMEOUT_SECONDS,
    MOTION_HOLD_SECONDS,
    STORAGE_VERSION,
    UUID_CHAR_FIRMWARE_REV,
    WAKE_WAIT_TIMEOUT_SECONDS,
)
from .models import OneKeyTagState
from .protocol import (
    CMD_READ_FIRMWARE,
    CMD_READ_STATUS,
    ERROR_CODES,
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
        by_entry = getattr(getattr(registry, "devices", None), "get_devices_for_config_entry_id", None)
        if by_entry is not None:
            for device in devices:
                for entry_id in getattr(device, "config_entries", ()) or ():
                    area_id = next((d.area_id for d in by_entry(entry_id) if d.area_id), None)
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


class MilwaukeeOneKeyCoordinator(DataUpdateCoordinator[OneKeyTagState]):
    """Passive BLE tracker + wake-aware connect-act-disconnect GATT controller."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.address: str = entry.data["address"].upper()
        self.presence_timeout_s: int = int(
            entry.options.get(CONF_PRESENCE_TIMEOUT, DEFAULT_PRESENCE_TIMEOUT)
        )
        self._owner_key: bytes | None = self._load_owner_key(entry)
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
        self._last_adv_mono: float = 0.0
        self._last_motion_mono: float = 0.0
        self._last_sync_mono: float = 0.0
        self._unsub_adv: CALLBACK_TYPE | None = None
        self._unsub_timer: CALLBACK_TYPE | None = None
        self._unsub_stop: CALLBACK_TYPE | None = None
        self._unsub_registry: list[CALLBACK_TYPE] = []
        self._stopping: bool = False
        self._started_mono: float = time.monotonic()
        self._owner_key_rejected: bool = False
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

    @callback
    def apply_options(self) -> None:
        """Apply updated options in place without duplicating the GATT lock."""
        self.presence_timeout_s = int(
            self.entry.options.get(CONF_PRESENCE_TIMEOUT, DEFAULT_PRESENCE_TIMEOUT)
        )
        self._owner_key = self._load_owner_key(self.entry)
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
        stored = await self._store.async_load()
        self.state.restore_from_store(stored)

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
        self._stopping = True
        self._wake_event.set()
        if self._active_gatt_task and not self._active_gatt_task.done():
            self._active_gatt_task.cancel()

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
        if self._active_gatt_task and not self._active_gatt_task.done():
            self._active_gatt_task.cancel()
            try:
                await self._active_gatt_task
            except (asyncio.CancelledError, HomeAssistantError):
                pass
        self._active_gatt_task = None
        if not was_stopping:
            await self._store.async_save(self.state.to_store())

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

            # Only transition motion / timestamps on genuinely new live advertisements!
            if is_new_advert:
                if decoded.motion_active is True and adv_age <= MOTION_HOLD_SECONDS:
                    if not self.state.is_moving and not from_cache:
                        self.state.motion_count += 1
                    self.state.is_moving = True
                    self._last_motion_mono = effective_adv_mono
                    self.state.last_motion = dt_util.utcnow() - timedelta(seconds=adv_age)
                    dirty_store = True
                elif decoded.motion_active is False and self.state.is_moving:
                    self.state.is_moving = False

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
        if self.state.in_range and self._last_adv_mono > 0:
            if (now_mono - self._last_adv_mono) > float(self.presence_timeout_s):
                self.state.in_range = False
                self.state.rssi = None
                self.state.nearest_scanner = None
                changed = True
        if self.state.is_moving and self._last_motion_mono > 0:
            if (now_mono - self._last_motion_mono) > MOTION_HOLD_SECONDS:
                self.state.is_moving = False
                changed = True
        if changed:
            self.async_update_listeners()

    async def _await_fresh_connectable_device(self) -> Any:
        """Wait up to WAKE_WAIT_TIMEOUT_SECONDS for a fresh (<6s) connectable advert."""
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

        baseline_svc = bluetooth.async_last_service_info(
            self.hass, self.address, connectable=True
        )
        if baseline_svc is not None and (bluetooth.MONOTONIC_TIME() - baseline_svc.time) < 6.0:
            dev = bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True
            )
            if dev is not None:
                return dev
        baseline_time = baseline_svc.time if baseline_svc is not None else 0.0

        # Poll connectable service_info every 0.5 s alongside _wake_event so identical
        # payloads deduplicated by habluetooth still wake us immediately!
        deadline = time.monotonic() + WAKE_WAIT_TIMEOUT_SECONDS
        self._wake_event.clear()
        while time.monotonic() < deadline:
            if self._stopping:
                raise self._error("unloading")
            svc = bluetooth.async_last_service_info(
                self.hass, self.address, connectable=True
            )
            if svc is not None and (
                svc.time > baseline_time or (bluetooth.MONOTONIC_TIME() - svc.time) < 6.0
            ):
                dev = bluetooth.async_ble_device_from_address(
                    self.hass, self.address, connectable=True
                )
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

    async def _run_short_gatt_session(self, *, tone: int | None) -> None:
        """Connect briefly on wake, act, and disconnect immediately to protect the coin cell."""
        if self._stopping:
            raise self._error("unloading")
        if self._gatt_lock.locked():
            raise self._error("busy")
        if tone is None and self._last_sync_mono > 0:
            elapsed = time.monotonic() - self._last_sync_mono
            if elapsed < GATT_COOLDOWN_SECONDS:
                wait_rem = int(GATT_COOLDOWN_SECONDS - elapsed) + 1
                raise self._error("cooldown", seconds=str(wait_rem))

        async with self._gatt_lock:
            self._active_gatt_task = asyncio.current_task()
            client: BleakClient | None = None
            dirty = False
            ok = False
            if tone is not None:
                self._set_ring_status("waiting")
            try:
                ble_device = await self._await_fresh_connectable_device()
                if self._stopping:
                    raise self._error("unloading")
                if tone is not None:
                    self._set_ring_status("connecting")
                client = await establish_connection(
                    BleakClientWithServiceCache,
                    ble_device,
                    self.state.name,
                    max_attempts=CONNECT_MAX_ATTEMPTS,
                )
                async with asyncio.timeout(GATT_SESSION_TIMEOUT_SECONDS):
                    dirty = await self._execute_pipe_commands(client, tone=tone)
                if tone is None:
                    self._last_sync_mono = time.monotonic()
                ok = True
            except BleakCharacteristicNotFoundError as err:
                if client is not None:
                    try:
                        await client.clear_cache()
                    except Exception:
                        pass
                raise self._error("cannot_connect") from err
            except HomeAssistantError:
                raise
            except (BleakError, TimeoutError, OSError, OneKeyProtocolError) as err:
                detail = str(err) or type(err).__name__
                _LOGGER.debug(
                    "Milwaukee ONE-KEY GATT session failed for %s: %s",
                    self.state.name,
                    detail,
                )
                raise self._error("cannot_connect") from err
            finally:
                self._active_gatt_task = None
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
        self, client: BleakClient, *, tone: int | None
    ) -> bool:
        """Execute either an immediate ring (tone != None) or a status/telemetry sync."""
        rx_queue: asyncio.Queue[bytes] = asyncio.Queue()
        await client.start_notify(
            UUID_CHAR_COMMAND_PIPE,
            lambda _, b: rx_queue.put_nowait(bytes(b)),
        )
        seq = 0

        async def _xfer(raw_cmd: bytes, expected_seq: int, timeout: float = 1.5) -> bytes | None:
            while not rx_queue.empty():
                rx_queue.get_nowait()
            await client.write_gatt_char(UUID_CHAR_COMMAND_PIPE, raw_cmd, response=False)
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
            raw_rep = await _xfer(build_play_tone_command(s_tone, tone), s_tone)
            if raw_rep is None:
                raise OneKeyProtocolError("No ACK received from tag speaker")
            rep = decode_reply(raw_rep)
            if rep.reply_type == RESP_ERROR:
                if rep.error_code == 0x1006:
                    raise self._error("speaker_busy")
                err_lbl = ERROR_CODES.get(rep.error_code or 0, "error")
                raise OneKeyProtocolError(
                    f"Tag rejected ring command ({err_lbl})", rep.error_code
                )
            if rep.reply_type != RESP_ACK:
                raise OneKeyProtocolError("Unexpected reply to speaker ring command")
            return False

        # Path B: On-Demand Telemetry Sync (zero-key commands + optional owner_key commands)
        got_any = False
        dirty = False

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
        r_st = await _xfer(encode_command(CMD_READ_STATUS, s_st), s_st, timeout=1.2)
        if r_st:
            dec_st = decode_reply(r_st)
            if dec_st.reply_type == RESP_DATA and dec_st.payload:
                got_any = True
                if self.state.status_flags != dec_st.payload[0]:
                    self.state.status_flags = dec_st.payload[0]
                    dirty = True

        s_fw = _next_seq()
        r_fw = await _xfer(encode_command(CMD_READ_FIRMWARE, s_fw), s_fw, timeout=1.2)
        if r_fw:
            dec_fw = decode_reply(r_fw)
            if dec_fw.reply_type == RESP_DATA:
                got_any = True
                fw_s = format_firmware_bytes(dec_fw.payload)
                if fw_s and fw_s != self.state.fw_version:
                    self.state.fw_version = fw_s
                    dirty = True

        # Optional 8-byte 0x003B owner key unlocks RTC write (0x0037) and hardware 0xA056 wake counter
        if self._owner_key is not None:
            s_open = _next_seq()
            r_open = await _xfer(build_session_auth_command(s_open, self._owner_key), s_open, timeout=1.0)
            self._owner_key_rejected = bool(r_open) and decode_reply(r_open).reply_type != RESP_ACK
            if r_open and decode_reply(r_open).reply_type == RESP_ACK:
                now_epoch = int(time.time())
                if now_epoch > 1_700_000_000:
                    s_rtc = _next_seq()
                    await _xfer(build_rtc_sync_command(s_rtc, now_epoch), s_rtc, timeout=1.0)
                s_ms = _next_seq()
                r_ms = await _xfer(build_attr_read_command(s_ms, REG_MOTION_SUMMARY, 0), s_ms, timeout=1.2)
                if r_ms:
                    dec_ms = decode_reply(r_ms)
                    if dec_ms.reply_type == RESP_DATA:
                        summary = parse_motion_summary_a056(dec_ms.payload)
                        if summary is not None:
                            got_any = True
                            if summary.wake_count > self.state.motion_count:
                                self.state.motion_count = summary.wake_count
                                dirty = True
                            if summary.sensor_current != self.state.sensor_byte:
                                self.state.sensor_byte = summary.sensor_current
                                dirty = True
                s_close = _next_seq()
                await _xfer(build_session_auth_command(s_close, self._owner_key), s_close, timeout=0.8)

        if not got_any:
            raise OneKeyProtocolError("Tag did not respond to status/firmware queries")
        return dirty

    async def async_ring_tag(self, tone: int = 1) -> None:
        """Ring the tag's built-in speaker with Tone 1, 2, or 3 (zero key required)."""
        await self._run_short_gatt_session(tone=tone)

    async def async_sync_telemetry(self) -> None:
        """Query tag firmware/status (and sync RTC + hardware counter if owner_key is set)."""
        self._owner_key_rejected = False
        await self._run_short_gatt_session(tone=None)
        if self._owner_key_rejected:
            # The rest of the sync worked; only the owner key part was refused.
            raise self._error("owner_key_rejected")
