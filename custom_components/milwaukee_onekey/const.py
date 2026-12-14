"""Constants for the Milwaukee ONE-KEY BLE integration."""
from __future__ import annotations

DOMAIN = "milwaukee_onekey"
MANUFACTURER = "Milwaukee Tool"
DEFAULT_MODEL = "ONE-KEY Bluetooth Tracking Tag (48-21-2301)"

CONF_OWNER_KEY = "owner_key"
CONF_PRESENCE_TIMEOUT = "presence_timeout"
DEFAULT_PRESENCE_TIMEOUT = 600  # seconds (~7-10 stationary beacon intervals)
MIN_PRESENCE_TIMEOUT = 180
MAX_PRESENCE_TIMEOUT = 3600

MOTION_HOLD_SECONDS = 120.0
CACHE_REFRESH_INTERVAL_SECONDS = 15
STORAGE_VERSION = 1

# GATT connection safety caps to protect the non-replaceable coin cell
CONNECT_MAX_ATTEMPTS = 4
GATT_SESSION_TIMEOUT_SECONDS = 8.0
GATT_COOLDOWN_SECONDS = 15.0
WAKE_WAIT_TIMEOUT_SECONDS = 95.0

UUID_CHAR_FIRMWARE_REV = "00002a26-0000-1000-8000-00805f9b34fb"
