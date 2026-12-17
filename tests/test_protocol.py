"""Unit tests for Milwaukee ONE-KEY BLE wire protocol, models, and manifest parity."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
COMP_DIR = ROOT / "custom_components" / "milwaukee_onekey"
sys.path.insert(0, str(COMP_DIR))

from models import OneKeyTagState  # noqa: E402
from protocol import (  # noqa: E402
    CMD_PLAY_TONE,
    CMD_READ_FIRMWARE,
    CMD_READ_STATUS,
    MILWAUKEE_COMPANY_ID,
    MILWAUKEE_COMPANY_ID_BE,
    OneKeyProtocolError,
    REG_FIRMWARE_VER,
    RESP_ACK,
    RESP_DATA,
    RESP_ERROR,
    UUID_SVC_LEGACY_TAG,
    UUID_SVC_ONEKEY_FDF5,
    build_attr_read_command,
    build_play_tone_command,
    build_rtc_sync_command,
    build_session_auth_command,
    compute_sum16,
    decode_onekey_advertisement,
    decode_reply,
    encode_command,
    format_firmware_bytes,
    parse_motion_summary_a056,
    parse_owner_key_hex,
)

SYNTHETIC_OWNER_KEY_HEX = "0102030405060708"


def test_known_answer_wire_vectors_all_three_tones_and_registers() -> None:
    """Verify byte-for-byte framing & checksum parity using synthetic keys and timestamps."""
    assert build_play_tone_command(0x65, tone=1) == bytes.fromhex("7765040301080100ed")
    assert build_play_tone_command(0x69, tone=1) == bytes.fromhex("7769040301080100f1")
    assert build_play_tone_command(0x6D, tone=2) == bytes.fromhex("776d040301010100ee")
    assert build_play_tone_command(0x71, tone=3) == bytes.fromhex("7771040301020100f3")

    with pytest.raises(ValueError):
        build_play_tone_command(0x10, tone=4)

    assert build_attr_read_command(0x04, 0x0000, 0x02) == bytes.fromhex("010403000002000a")
    assert build_attr_read_command(0x14, REG_FIRMWARE_VER, 0x04) == bytes.fromhex("011403000d040029")

    key8 = parse_owner_key_hex(SYNTHETIC_OWNER_KEY_HEX)
    assert build_session_auth_command(0x09, key8) == bytes.fromhex("01090a003b01020304050607080073")
    with pytest.raises(ValueError):
        parse_owner_key_hex("010203")

    # Synthetic RTC epoch 0x6B000000
    assert build_rtc_sync_command(0x11, 0x6B000000) == bytes.fromhex("01110600376b00000000ba")
    assert encode_command(CMD_READ_STATUS, 0x0E) == bytes.fromhex("7e0e00008c")
    assert encode_command(CMD_READ_FIRMWARE, 0x1A) == bytes.fromhex("7f1a000099")


def test_reply_decoder_ack_data_error_and_checksum_guards() -> None:
    ack = decode_reply(bytes.fromhex("8065"))
    assert ack.reply_type == RESP_ACK and ack.seq == 0x65 and ack.payload == b""

    fw_rep = decode_reply(bytes.fromhex("81140402020200009f"))
    assert fw_rep.reply_type == RESP_DATA and fw_rep.seq == 0x14
    assert fw_rep.payload == bytes.fromhex("02020200")
    assert format_firmware_bytes(fw_rep.payload) == "2.2.2.0"
    assert format_firmware_bytes(b"02020200") == "2.2.2.0"

    busy_err = decode_reply(bytes.fromhex("831602100600b1"))
    assert busy_err.reply_type == RESP_ERROR
    assert busy_err.seq == 0x16
    assert busy_err.error_code == 0x1006

    # Tampered checksum, truncated frame, or unknown header must all raise OneKeyProtocolError
    with pytest.raises(OneKeyProtocolError, match="Checksum mismatch"):
        decode_reply(bytes.fromhex("81140402020200009e"))
    with pytest.raises(OneKeyProtocolError):
        decode_reply(b"\x81")
    with pytest.raises(OneKeyProtocolError):
        decode_reply(b"\x99\x01\x00\x00\x9a")

    with pytest.raises(ValueError):
        encode_command(CMD_PLAY_TONE, 0x80, b"\x00")
    with pytest.raises(ValueError, match="MTU=23"):
        encode_command(0x01, 0x01, b"\x00" * 16)


def test_passive_advertisement_decoders_dual_endian_and_all_frame_types() -> None:
    unact = decode_onekey_advertisement({MILWAUKEE_COMPANY_ID: bytes.fromhex("0100aabbcc")})
    assert unact is not None
    assert unact.frame_type == "unactivated"
    assert unact.is_activated is False
    assert unact.tag_id_hex == "aabbcc"

    idle = decode_onekey_advertisement(
        {MILWAUKEE_COMPANY_ID_BE: bytes.fromhex("0100aabbcc7600ffffffffffffff")},
        [UUID_SVC_ONEKEY_FDF5],
    )
    assert idle is not None
    assert idle.frame_type == "telemetry"
    assert idle.is_activated is True
    assert idle.tag_id_hex == "aabbcc"
    assert idle.sensor_byte == 0x76
    assert idle.status_flags == 0x00
    assert idle.battery_pct is None

    active = decode_onekey_advertisement(
        {MILWAUKEE_COMPANY_ID: bytes.fromhex("0100aabbcc760080000000000064")}
    )
    assert active is not None
    assert active.frame_type == "telemetry"
    assert active.is_activated is True
    # Bytes 7..12 read 80 00 00 00 00 00 still or shaken: no motion field.
    assert not hasattr(active, "motion_active")
    assert active.battery_pct == 100

    prox_payload = bytes.fromhex("0215") + bytes(range(16)) + bytes.fromhex("00010001c8")
    prox = decode_onekey_advertisement({MILWAUKEE_COMPANY_ID: prox_payload})
    assert prox is not None
    assert prox.frame_type == "proximity"
    assert prox.is_activated is True
    assert prox.calibrated_rssi_1m == -56

    svc_only = decode_onekey_advertisement({}, [UUID_SVC_LEGACY_TAG])
    assert svc_only is not None and svc_only.frame_type == "service_only"
    assert decode_onekey_advertisement({0x004C: b"\x02\x15" + b"\x00" * 21}, []) is None


def test_motion_summary_a056_and_state_store_roundtrip() -> None:
    raw_a056 = bytes.fromhex("001476760708000200000000")
    ms = parse_motion_summary_a056(raw_a056)
    assert ms is not None
    assert ms.wake_count == 20
    assert ms.sensor_current == 0x76
    assert ms.bucket_interval_s == 1800
    assert ms.mode_flags == 2

    now = dt.datetime(2026, 12, 14, 17, 0, tzinfo=dt.timezone.utc)
    st = OneKeyTagState(
        address="60:F0:AA:00:00:01",
        name="Milwaukee ONE-KEY Tag",
        tag_id_hex="aabbcc",
        is_activated=True,
        battery_pct=100,
        sensor_byte=0x76,
        motion_count=20,
        calibrated_rssi_1m=-56,
        fw_version="2.2.2.0",
        last_seen=now,
        last_motion=now,
    )
    saved = st.to_store()
    restored = OneKeyTagState(address="60:F0:AA:00:00:01", name="Milwaukee ONE-KEY Tag")
    restored.restore_from_store(saved)
    assert restored.battery_pct == 100
    assert restored.motion_count == 20
    assert restored.fw_version == "2.2.2.0"
    assert restored.last_seen == now
    assert restored.last_motion == now


def test_manifest_key_order_and_translations_parity() -> None:
    manifest = json.loads((COMP_DIR / "manifest.json").read_text(encoding="utf-8"))
    keys = list(manifest.keys())
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:])

    strings_raw = (COMP_DIR / "strings.json").read_text(encoding="utf-8")
    en_raw = (COMP_DIR / "translations" / "en.json").read_text(encoding="utf-8")
    assert strings_raw == en_raw
    parsed_strings = json.loads(strings_raw)
    assert set(parsed_strings["entity"].keys()) == {"binary_sensor", "button", "sensor"}

    big = bytes([0xFF] * 300)
    assert compute_sum16(big) == (255 * 300) & 0xFFFF
    hdr = bytes([0x01, 0x05, 4]) + b"\xff\xff\xff\xff"
    assert struct.unpack(">H", encode_command(0x01, 0x05, b"\xff\xff\xff\xff")[-2:])[0] == compute_sum16(hdr)
