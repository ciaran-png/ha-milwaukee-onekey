"""Constants for the Milwaukee ONE-KEY BLE integration."""
from __future__ import annotations

DOMAIN = "milwaukee_onekey"
MANUFACTURER = "Milwaukee Tool"
DEFAULT_MODEL = "ONE-KEY Bluetooth Tracking Tag (48-21-2301)"

CONF_OWNER_KEY = "owner_key"
CONF_PRESENCE_TIMEOUT = "presence_timeout"
DEFAULT_PRESENCE_TIMEOUT = 600  # seconds; the tag beacons every 3 s, but most packets are missed
MIN_PRESENCE_TIMEOUT = 180
MAX_PRESENCE_TIMEOUT = 3600

CONF_MOTION_CHECK_MINUTES = "motion_check_minutes"
DEFAULT_MOTION_CHECK_MINUTES = 30  # used only when an owner key is set; 0 turns checks off
MAX_MOTION_CHECK_MINUTES = 1440
# Wait before the first check after start or an options change. Only a read with
# no stored count (new setup, update from 0.1.0) is a baseline, not a movement.
FIRST_MOTION_CHECK_DELAY_SECONDS = 120.0
# After a failed check wait interval x 2, x 4 ... up to this many times the interval.
MOTION_CHECK_MAX_BACKOFF = 8

# Motion is unknown again when the counter was not read for this many intervals.
MOTION_UNKNOWN_AFTER_INTERVALS = 6

MOTION_HOLD_SECONDS = 120.0
CACHE_REFRESH_INTERVAL_SECONDS = 15
STORAGE_VERSION = 1
# Store marker: motion fields came from the tag's counter. Data without it was
# derived from adverts in 0.1.0 and is wrong, so it is dropped on load.
MOTION_SOURCE_COUNTER = "counter"

# GATT connection safety caps to protect the non-replaceable coin cell
CONNECT_MAX_ATTEMPTS = 4
CHECK_CONNECT_MAX_ATTEMPTS = 2
# One try can take 20 s and fail even on a receiver that hears the tag well.
# Leave room for a third try, which may go through another receiver.
CONNECT_TIMEOUT_SECONDS = 60.0
GATT_SESSION_TIMEOUT_SECONDS = 25.0  # keyed reads with retries, then status and firmware
GATT_COOLDOWN_SECONDS = 15.0
# The tag beacons every 3 s. Connect at once when a scanner that can connect
# heard it within this window; otherwise wait up to WAKE_WAIT for one to.
CONNECTABLE_RECENT_SECONDS = 120.0
WAKE_WAIT_TIMEOUT_SECONDS = 60.0
# Reply wait per pipe command, and tries for the keyed reads. On 12/17/2026
# every second read sent about a second apart got no reply.
REPLY_TIMEOUT_SECONDS = 2.5
KEYED_READ_ATTEMPTS = 3
KEYED_READ_PAUSE_SECONDS = 0.6

UUID_CHAR_FIRMWARE_REV = "00002a26-0000-1000-8000-00805f9b34fb"
