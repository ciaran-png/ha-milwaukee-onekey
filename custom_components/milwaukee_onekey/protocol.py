"""BLE wire protocol and framing codec for Milwaukee ONE-KEY Tracking Tags (48-21-2301).

Independent Python implementation derived from live BLE traffic on user-owned 48-21-2301
hardware (STMicroelectronics BlueNRG-LP, firmware 02.02.02.00).

Implements:
  1. Dual-endianness Milwaukee Company ID (0x0165 / 0x6501) passive advertisement decoder:
     - 5-byte factory-unpaired frame:  01 00 || <tag_id_3B>
     - 14-byte activated status frame: 01 00 || <tag_id_3B> || <sensor_1B> || <flags_1B> || <6B, not motion> || <battery_1B>
     - 23-byte rolling proximity frame: 02 15 || <rolling_uuid_16B> || <major_2B> || <minor_2B> || <tx_power_1B>
  2. Service 0xFDF5 / Characteristic 80c7b47e-0d04-44d9-9fa7-245e83c4fc66 command & reply codec:
     - Request:       <cmd_u8> <seq_u8> <len_u8> <payload...> <sum16_be>
     - Simple ACK:    0x80 <seq_u8>
     - Data Reply:    0x81 <seq_u8> <len_u8> <payload...> <sum16_be>
     - Error Reply:   0x83 <seq_u8> <len_u8> <err_u16_be> <sum16_be>
  3. Zero-password local speaker ring commands (Tone 1 = 0x08, Tone 2 = 0x01, Tone 3 = 0x02),
     firmware/status/RTC queries (0x7E, 0x7F, 0x0037), and optional 8-byte owner-key session commands.
"""
from __future__ import annotations

from dataclasses import dataclass
import struct
from typing import Final

MILWAUKEE_COMPANY_ID: Final[int] = 0x0165     # 357 decimal (Bluetooth SIG: Milwaukee Electric Tool)
MILWAUKEE_COMPANY_ID_BE: Final[int] = 0x6501  # 25857 decimal (byte-swapped fallback)

UUID_SVC_ONEKEY_FDF5: Final[str] = "0000fdf5-0000-1000-8000-00805f9b34fb"
UUID_SVC_LEGACY_TAG: Final[str] = "a3e68a83-4c4d-4778-bd0a-829fb434a7a1"

UUID_CHAR_COMMAND_PIPE: Final[str] = "80c7b47e-0d04-44d9-9fa7-245e83c4fc66"
UUID_CHAR_AUX_WRITE: Final[str] = "0020fd5f-0000-1000-8000-00805f9b0165"
UUID_CHAR_AUX_READ: Final[str] = "0021fd5f-0000-1000-8000-00805f9b0165"

# Top-level command opcodes on 80c7b47e-0d04-44d9-9fa7-245e83c4fc66
CMD_ATTR_RW: Final[int] = 0x01
CMD_PLAY_TONE: Final[int] = 0x77
CMD_READ_STATUS: Final[int] = 0x7E
CMD_READ_FIRMWARE: Final[int] = 0x7F

# Reply header bytes
RESP_ACK: Final[int] = 0x80
RESP_DATA: Final[int] = 0x81
RESP_ERROR: Final[int] = 0x83

# Internal register / attribute IDs (uint16_be)
REG_DEVICE_STATE: Final[int] = 0x0000
REG_TAG_IDENTITY: Final[int] = 0x0004
REG_FIRMWARE_VER: Final[int] = 0x000D
REG_FACTORY_EPOCH: Final[int] = 0x0011
REG_CODENAME: Final[int] = 0x0023
REG_RTC_UNIX_BE: Final[int] = 0x0037
REG_SESSION_TOKEN: Final[int] = 0x003B
REG_BLE_MAC: Final[int] = 0x0063
REG_SENSOR_BYTE: Final[int] = 0xA048
REG_MOTION_SUMMARY: Final[int] = 0xA056

# Single ATT Write-Without-Response PDU payload limit at default MTU=23 (20 B ATT - 5 B frame overhead)
MAX_SINGLE_PDU_PAYLOAD: Final[int] = 15

# Verified speaker ring tone IDs (cmd 0x77, payload: 03 01 <tone_code> 01)
TONE_CODES: Final[dict[int, int]] = {
    1: 0x08,  # Tone 1
    2: 0x01,  # Tone 2
    3: 0x02,  # Tone 3
}

ERROR_DENIED: Final[int] = 0x1004
ERROR_BUSY: Final[int] = 0x1006

ERROR_CODES: Final[dict[int, str]] = {
    0x1001: "invalid_length",
    0x1002: "unknown_attribute",
    ERROR_DENIED: "write_only_or_denied",
    0x1005: "unsupported_opcode",
    ERROR_BUSY: "busy_or_invalid_state",
}

TAG_PRODUCT_HEADER: Final[bytes] = b"\x01\x00"
PROXIMITY_FRAME_HEADER: Final[bytes] = b"\x02\x15"


class OneKeyProtocolError(Exception):
    """Raised when the tag returns an 0x83 error frame or malformed reply."""

    def __init__(self, message: str, error_code: int | None = None) -> None:
        super().__init__(message)
        self.error_code = error_code


@dataclass(frozen=True)
class OneKeyAdvertisement:
    """Decoded passive BLE advertisement from a Milwaukee ONE-KEY tag."""

    frame_type: str  # "unactivated" | "telemetry" | "proximity" | "service_only"
    is_activated: bool | None = None
    tag_id_hex: str | None = None
    sensor_byte: int | None = None
    # Raw byte 6. Seen as 0x00 and, twice, 0x40. Meaning unknown.
    status_flags: int | None = None
    battery_pct: int | None = None
    calibrated_rssi_1m: int | None = None


@dataclass(frozen=True)
class OneKeyReply:
    """Decoded notification frame from 80c7b47e-0d04-44d9-9fa7-245e83c4fc66."""

    reply_type: int  # 0x80 ACK, 0x81 DATA, 0x83 ERROR
    seq: int
    payload: bytes
    error_code: int | None = None


COUNTER_MODULUS: Final[int] = 0x10000


@dataclass(frozen=True)
class OneKeyMotionSummary:
    """Decoded 12-byte register 0xA056 telemetry block.

    wake_count (first two bytes, big endian) is a motion counter: 99 before a
    shake, 105 during it and 106 after it on one tag, Thu 12/17/2026.
    """

    wake_count: int
    sensor_current: int
    sensor_reference: int
    bucket_interval_s: int
    mode_flags: int


def parse_owner_key_hex(raw_key: str) -> bytes:
    """Parse and validate an optional 8-byte (16-hex-character) 0x003B owner key."""
    cleaned = raw_key.strip()
    if cleaned.lower().startswith("0x"):
        cleaned = cleaned[2:]
    key = bytes.fromhex(cleaned)
    if len(key) != 8:
        raise ValueError(f"Owner key must be 8 bytes (16 hex characters), got {len(key)} bytes")
    return key


def compute_sum16(data: bytes | bytearray | memoryview) -> int:
    """Compute Milwaukee ONE-KEY 16-bit unsigned byte-sum checksum."""
    return sum(data) & 0xFFFF


def encode_command(cmd: int, seq: int, payload: bytes = b"") -> bytes:
    """Build a framed command for characteristic 80c7b47e (bounded to MTU=23 single PDU)."""
    if not (0 <= cmd <= 0xFF):
        raise ValueError(f"cmd out of u8 range: {cmd}")
    if not (0 <= seq <= 0x7F):
        raise ValueError(f"seq must be 0x00..0x7F, got 0x{seq:02X}")
    if len(payload) > MAX_SINGLE_PDU_PAYLOAD:
        raise ValueError(
            f"payload length {len(payload)} exceeds MTU=23 limit ({MAX_SINGLE_PDU_PAYLOAD} B)"
        )
    header_and_body = bytes([cmd, seq, len(payload)]) + payload
    return header_and_body + struct.pack(">H", compute_sum16(header_and_body))


def decode_reply(raw: bytes) -> OneKeyReply:
    """Validate and decode a reply frame from characteristic 80c7b47e."""
    if len(raw) < 2:
        raise OneKeyProtocolError("OneKey reply shorter than 2 bytes")
    rtype, seq = raw[0], raw[1]
    if rtype == RESP_ACK:
        return OneKeyReply(reply_type=RESP_ACK, seq=seq, payload=b"")
    if rtype not in (RESP_DATA, RESP_ERROR):
        raise OneKeyProtocolError(f"Unexpected OneKey reply header 0x{rtype:02X}")
    if len(raw) < 5:
        raise OneKeyProtocolError(f"Truncated 0x{rtype:02X} reply ({len(raw)} bytes)")
    plen = raw[2]
    expected_total = 3 + plen + 2
    if len(raw) < expected_total:
        raise OneKeyProtocolError(
            f"Incomplete 0x{rtype:02X} reply: need {expected_total} B, got {len(raw)} B"
        )
    frame = raw[:expected_total]
    expected_chk = compute_sum16(frame[:-2])
    actual_chk = struct.unpack_from(">H", frame, expected_total - 2)[0]
    if actual_chk != expected_chk:
        raise OneKeyProtocolError(
            f"Checksum mismatch on seq 0x{seq:02X}: expected 0x{expected_chk:04X}, got 0x{actual_chk:04X}"
        )
    body = frame[3 : 3 + plen]
    if rtype == RESP_ERROR:
        err_code = struct.unpack_from(">H", body, 0)[0] if len(body) >= 2 else None
        return OneKeyReply(reply_type=RESP_ERROR, seq=seq, payload=body, error_code=err_code)
    return OneKeyReply(reply_type=RESP_DATA, seq=seq, payload=body)


def build_play_tone_command(seq: int, tone: int = 1) -> bytes:
    """Build speaker buzzer ring command for Tone 1 (0x08), Tone 2 (0x01), or Tone 3 (0x02)."""
    if tone not in TONE_CODES:
        raise ValueError(f"Tone must be 1, 2, or 3; got {tone}")
    tone_byte = TONE_CODES[tone]
    return encode_command(CMD_PLAY_TONE, seq, bytes([0x03, 0x01, tone_byte, 0x01]))


def build_attr_read_command(seq: int, attr_id: int, expected_len: int = 0) -> bytes:
    """Build a 3-byte attribute read command (0x01)."""
    if not (0 <= attr_id <= 0xFFFF) or not (0 <= expected_len <= 0xFF):
        raise ValueError("Invalid attribute ID or expected_len")
    return encode_command(CMD_ATTR_RW, seq, struct.pack(">HB", attr_id, expected_len))


def build_session_auth_command(seq: int, owner_key8: bytes) -> bytes:
    """Build an 8-byte owner-key session open/close write to register 0x003B."""
    if len(owner_key8) != 8:
        raise ValueError(f"owner_key8 must be 8 bytes, got {len(owner_key8)}")
    return encode_command(CMD_ATTR_RW, seq, struct.pack(">H", REG_SESSION_TOKEN) + bytes(owner_key8))


def build_rtc_sync_command(seq: int, unix_epoch: int) -> bytes:
    """Build the 32-bit big-endian Unix timestamp read/write command for register 0x0037."""
    if unix_epoch < 0 or unix_epoch > 0xFFFFFFFF:
        raise ValueError(f"Unix epoch out of uint32 range: {unix_epoch}")
    return encode_command(CMD_ATTR_RW, seq, struct.pack(">HI", REG_RTC_UNIX_BE, unix_epoch))


def format_firmware_bytes(fw_bytes: bytes) -> str | None:
    """Format 4-byte binary firmware tuple (e.g. 02 02 02 00) or 8-char ASCII ('02020200') to '2.2.2.0'."""
    if len(fw_bytes) == 4:
        return ".".join(str(b) for b in fw_bytes)
    try:
        txt = fw_bytes.decode("ascii").strip("\x00").strip()
    except UnicodeDecodeError:
        return None
    if len(txt) == 8 and txt.isdigit():
        return ".".join(str(int(txt[i : i + 2])) for i in range(0, 8, 2))
    return txt or None


def parse_motion_summary_a056(payload: bytes) -> OneKeyMotionSummary | None:
    """Decode 12-byte register 0xA056 telemetry summary."""
    if len(payload) < 8:
        return None
    wake_count, cur_s, ref_s, interval_s, flags = struct.unpack_from(">HBBHH", payload, 0)
    return OneKeyMotionSummary(
        wake_count=wake_count,
        sensor_current=cur_s,
        sensor_reference=ref_s,
        bucket_interval_s=interval_s,
        mode_flags=flags,
    )


def decode_onekey_advertisement(
    manufacturer_data: dict[int, bytes],
    service_uuids: list[str] | set[str] | tuple[str, ...] = (),
) -> OneKeyAdvertisement | None:
    """Decode passive BLE advertisement from Milwaukee ONE-KEY tag (0x0165 / 0x6501 / 0xFDF5)."""
    uuids_low = {u.lower() for u in service_uuids}
    raw = manufacturer_data.get(MILWAUKEE_COMPANY_ID)
    if raw is None:
        raw = manufacturer_data.get(MILWAUKEE_COMPANY_ID_BE)

    if raw is not None:
        # 1. 5-byte factory-unpaired tag frame: 01 00 <tag_id_3B>
        if len(raw) == 5 and raw[:2] == TAG_PRODUCT_HEADER:
            return OneKeyAdvertisement(
                frame_type="unactivated",
                is_activated=False,
                tag_id_hex=raw[2:5].hex(),
            )

        # 2. 14-byte activated tag telemetry frame:
        #    01 00 <tag_id_3B> <sensor_1B> <flags_1B> <motion_bitmap_6B> <battery_1B>
        if len(raw) >= 14 and raw[:2] == TAG_PRODUCT_HEADER:
            tag_id_hex = raw[2:5].hex()
            sensor_b = raw[5]
            flags_b = raw[6]
            # Bytes 7..12 do not carry motion. On an activated tag they read
            # 80 00 00 00 00 00 while still, while shaken and after (measured
            # on every packet on channel 37, Thu 12/17/2026). Motion lives in
            # the tag's own counter, register 0xA056, behind the owner key.
            bat_raw = raw[13]
            bat_pct = int(bat_raw) if 0 <= bat_raw <= 100 else None
            return OneKeyAdvertisement(
                frame_type="telemetry",
                is_activated=True,
                tag_id_hex=tag_id_hex,
                sensor_byte=sensor_b,
                status_flags=flags_b,
                battery_pct=bat_pct,
            )

        # 3. 23-byte interleaved rolling proximity beacon under Milwaukee CID 0x0165:
        #    02 15 <rolling_uuid_16B> <major_2B> <minor_2B> <tx_power_i8>
        if len(raw) == 23 and raw[:2] == PROXIMITY_FRAME_HEADER:
            tx_1m = struct.unpack("b", raw[22:23])[0]
            return OneKeyAdvertisement(
                frame_type="proximity",
                is_activated=True,
                calibrated_rssi_1m=tx_1m,
            )

    if UUID_SVC_ONEKEY_FDF5 in uuids_low or UUID_SVC_LEGACY_TAG in uuids_low:
        return OneKeyAdvertisement(frame_type="service_only")

    return None


COUNTER_WRAP_WINDOW: Final[int] = 256


def motion_counter_step(previous: int | None, current: int) -> tuple[str, int]:
    """Compare two reads of the 0xA056 motion counter.

    Returns (kind, moves):
      baseline: no earlier read, so nothing can be said about movement
      same:     no movement between the two reads
      up:       moved, `moves` counts since the earlier read
      wrap:     moved, the counter passed 65535 and started again at 0
      reset:    the counter went down (tag reset or battery change), new baseline
    """
    current &= 0xFFFF
    if previous is None:
        return "baseline", 0
    if current == previous:
        return "same", 0
    if current > previous:
        return "up", current - previous
    if previous >= COUNTER_MODULUS - COUNTER_WRAP_WINDOW and current < COUNTER_WRAP_WINDOW:
        return "wrap", current + COUNTER_MODULUS - previous
    return "reset", 0
