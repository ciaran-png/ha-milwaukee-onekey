"""State models and persistence helpers for Milwaukee ONE-KEY BLE."""
from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
from typing import Any


@dataclass
class OneKeyTagState:
    """In-memory and Store-persisted state for one Milwaukee ONE-KEY tracking tag."""

    address: str
    name: str
    tag_id_hex: str | None = None
    is_activated: bool | None = None
    # None after a start until the first advert, or until the away time has
    # passed. A tag that was already away when last saved starts as away.
    in_range: bool | None = None
    # None while the motion counter has not been read, or not for a long time.
    is_moving: bool | None = None
    rssi: int | None = None
    calibrated_rssi_1m: int | None = None
    nearest_scanner: str | None = None
    # Room (area) of the adapter or proxy that heard the tag last.
    room: str | None = None
    battery_pct: int | None = None
    sensor_byte: int | None = None
    status_flags: int | None = None
    # The tag's own motion counter (register 0xA056), as last read. None until
    # the first read with the owner key, which is a baseline.
    motion_count: int | None = None
    last_motion_check: dt.datetime | None = None
    fw_version: str | None = None
    last_seen: dt.datetime | None = None
    last_motion: dt.datetime | None = None

    def to_store(self) -> dict[str, Any]:
        """Serialize durable fields for Home Assistant Store persistence."""
        return {
            "address": self.address,
            "tag_id_hex": self.tag_id_hex,
            "is_activated": self.is_activated,
            "battery_pct": self.battery_pct,
            "sensor_byte": self.sensor_byte,
            "status_flags": self.status_flags,
            "motion_source": "counter",
            "motion_count": self.motion_count,
            "calibrated_rssi_1m": self.calibrated_rssi_1m,
            "fw_version": self.fw_version,
            "room": self.room,
            "in_range": self.in_range,
            "last_seen": self.last_seen.isoformat() if self.last_seen else None,
            "last_motion": self.last_motion.isoformat() if self.last_motion else None,
            "last_motion_check": (
                self.last_motion_check.isoformat() if self.last_motion_check else None
            ),
        }

    def restore_from_store(self, data: dict[str, Any] | None) -> None:
        """Hydrate durable telemetry fields from disk without connecting to the tag."""
        if not isinstance(data, dict):
            return
        self.tag_id_hex = data.get("tag_id_hex") or self.tag_id_hex
        if isinstance(data.get("is_activated"), bool):
            self.is_activated = data["is_activated"]
        bat = data.get("battery_pct")
        if isinstance(bat, int) and 0 <= bat <= 100:
            self.battery_pct = bat
        sb = data.get("sensor_byte")
        if isinstance(sb, int) and 0 <= sb <= 255:
            self.sensor_byte = sb
        sf = data.get("status_flags")
        if isinstance(sf, int) and 0 <= sf <= 255:
            self.status_flags = sf
        # 0.1.0 counted motion from adverts, which never carried it. Its count
        # and time are wrong, so only keep motion data read from the counter.
        from_counter = data.get("motion_source") == "counter"
        mc = data.get("motion_count")
        if from_counter and isinstance(mc, int) and 0 <= mc <= 0xFFFF:
            self.motion_count = mc
        c1m = data.get("calibrated_rssi_1m")
        if isinstance(c1m, int) and -127 <= c1m <= 20:
            self.calibrated_rssi_1m = c1m
        if isinstance(data.get("room"), str) and data["room"]:
            self.room = data["room"]
        # Already away when saved: still away until it is heard. If it was in
        # range then, leave it unknown, because nobody listened in between.
        if data.get("in_range") is False:
            self.in_range = False
        if isinstance(data.get("fw_version"), str) and data["fw_version"]:
            self.fw_version = data["fw_version"]
        fields = ("last_seen", "last_motion", "last_motion_check") if from_counter else ("last_seen",)
        for field_name in fields:
            raw_iso = data.get(field_name)
            if isinstance(raw_iso, str) and raw_iso:
                try:
                    parsed = dt.datetime.fromisoformat(raw_iso)
                    if parsed.tzinfo is not None:
                        setattr(self, field_name, parsed)
                except ValueError:
                    pass
