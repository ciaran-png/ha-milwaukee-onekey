<h1 align="center">Milwaukee ONE-KEY — Local BLE for Home Assistant</h1>

<p align="center">
  <b>100% local Bluetooth Low Energy integration for the Milwaukee ONE-KEY™ Bluetooth® Tracking Tag (<code>48-21-2301</code> / <code>48-21-2302</code>)</b><br>
  <sub>Zero cloud · Zero GPS location surveillance · Zero password required · Works directly over Home Assistant Bluetooth & ESPHome BLE Proxies</sub>
</p>

<p align="center">
  <img alt="Home Assistant" src="https://img.shields.io/badge/Home%20Assistant-local__push-41BDF5">
  <img alt="BLE" src="https://img.shields.io/badge/BLE-0x0165%20%2B%200xFDF5-D61C24">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-2ea44f">
</p>

<p align="center">
  <img alt="Milwaukee ONE-KEY Tag live in Home Assistant" src="docs/images/home-assistant-live.png" width="860">
</p>

## Highlights

- **First local Home Assistant integration & wire-protocol spec for Milwaukee ONE-KEY (`48-21-2301`):** Decodes Milwaukee's `0x0165` (`357`) and byte-swapped `0x6501` (`25857`) passive BLE advertisements and `0xFDF5` / `80c7b47e-0d04-44d9-9fa7-245e83c4fc66` GATT command pipe directly on your LAN.
- **Zero password, zero cloud account, and zero GPS required:**
  - The official mobile app withholds coin-cell battery and status updates unless cloud Location Services are enabled.
  - **`milwaukee_onekey`** decodes **Coin-Cell Battery %**, **3-Axis Accelerometer Motion (`moving`)**, **Last Motion Timestamp**, **Motion Event Counter**, **Nearest BLE Scanner / Room Proxy**, **BLE RSSI**, and triggers **all 3 built-in Speaker Ring Tones (`Tone 1`, `Tone 2`, `Tone 3`)** completely locally with **zero owner password or cloud token required**.
- **Engineered for the sealed 3-year coin cell (`CR3032`):**
  - **Zero background GATT polling:** Steady-state tracking and telemetry run **100% passively** from advertisements and persist across Home Assistant restarts via `Store`.
  - **Sub-second wake-aware speaker ring:** At rest, the `48-21-2301` beacons every `~60–90 s` (and switches to fast `3.0 s` bursts on accelerometer motion or a `13.56 MHz` NFC field pulse). Pressing **`Ring Tag (Tone 1 / 2 / 3)`** connects immediately if awake — or waits passively for the next chirp, sends the 9-byte `0x77` ring frame, and disconnects in `< 0.5 s`.

---

## Installation

### Option 1: HACS (Recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ciaran-png&repository=ha-milwaukee-onekey&category=integration)

1. Open **HACS → Integrations → ⋮ (top right) → Custom repositories**.
2. Add `https://github.com/ciaran-png/ha-milwaukee-onekey` with category **Integration**, then click **Download**.
3. Restart Home Assistant. Shake your tag (or tap an NFC reader to its face) to wake it into fast `3.0 s` advertising — it will appear automatically under **Settings → Devices & services → Discovered**.

### Option 2: Manual Copy

Copy `custom_components/milwaukee_onekey` into your Home Assistant `/config/custom_components/` directory and restart Home Assistant.

> **Note on Factory Activation:** Brand-new tags ship broadcasting a 5-byte unactivated frame (`01 00 <3B TagID>`). Activate the tag once in the Milwaukee ONE-KEY app so it switches to its 14-byte telemetry frame (`01 00 <3B TagID> <telemetry>`), then close or delete the app — no account or key is needed afterwards.

---

## Entities (14 Total)

| Entity | Type | Unit / Class | Default | Description |
|---|---|---|---|---|
| `Battery` | `sensor` | `%` (`battery`) | Enabled | Coin-cell battery level decoded passively from active `0x0165` telemetry frames and persisted in `Store` |
| `Motion` | `binary_sensor` | `moving` | Enabled | Turns `on` when the tag's 3-axis accelerometer broadcasts an active motion frame |
| `Last Motion` | `sensor` | `timestamp` | Enabled | UTC timestamp of the most recent accelerometer motion event |
| `Motion Events` | `sensor` | count | Enabled | Cumulative motion episodes observed (or hardware `0xA056` wake counter if optional `owner_key` is set) |
| `Nearest Scanner` | `sensor` | text | Enabled | Friendly name of the Home Assistant adapter or ESPHome BLE proxy hearing the tag |
| `Ring Tag (Tone 1)` | `button` | `identify` | Enabled | Rings the built-in piezo speaker with Milwaukee Tone 1 (`0x77` / `0x08`) |
| `Ring Tag (Tone 2)` | `button` | action | Enabled | Rings the built-in piezo speaker with Milwaukee Tone 2 (`0x77` / `0x01`) |
| `Ring Tag (Tone 3)` | `button` | action | Enabled | Rings the built-in piezo speaker with Milwaukee Tone 3 (`0x77` / `0x02`) |
| `Sync Tag Status` | `button` | config | Enabled | Queries firmware (`0x7F`) & status (`0x7E`) on next wake (15 s cooldown; do not automate on a fast timer) |
| `In Bluetooth Range` | `binary_sensor` | `connectivity` | Enabled | `on` when heard within the configurable presence window (default `600 s`) |
| `Activated` | `binary_sensor` | diagnostic | Enabled | `on` when broadcasting the 14-byte activated frame (vs. 5-byte factory frame) |
| `Last Seen` | `sensor` | `timestamp` | Disabled | Timestamp of the most recent passive BLE packet (disabled by default to spare recorder writes) |
| `Signal Strength` | `sensor` | `dBm` | Disabled | Passive BLE RSSI (exposes `calibrated_rssi_1m_dbm = -56` attribute from interleaved proximity frames) |
| `Telemetry Status Code` | `sensor` | raw byte | Disabled | Raw byte 5 / internal register `0xA048` (`0x76` nominal) |

---

## Example Automations

### Alert if a tagged tool bag or Pelican case moves after hours

```yaml
automation:
  - alias: "Shop Security — Alert when Milwaukee tagged tool case moves overnight"
    triggers:
      - trigger: state
        entity_id: binary_sensor.milwaukee_one_key_tag_motion
        from: "off"
        to: "on"
    conditions:
      - condition: time
        after: "22:00:00"
        before: "06:00:00"
    actions:
      - action: notify.mobile_app
        data:
          title: "Tool Case Moving"
          message: >-
            Motion detected near {{ states('sensor.milwaukee_one_key_tag_nearest_scanner') }}
            (Battery {{ states('sensor.milwaukee_one_key_tag_battery') }}%).
```

---

## Wire Protocol Documentation & Bench Tooling

- [`docs/03-WIRE-PROTOCOL-SPEC.md`](docs/03-WIRE-PROTOCOL-SPEC.md) — Complete specification of the STMicroelectronics `BlueNRG-LP` (`FW 2.2.2.0`, `'NextGen Tracker'`) + `ISO 15693-3` NFC architecture, 5B / 14B / 23B `0x0165` passive frames, `0xFDF5` / `80c7b47e` `uint16_be` byte-sum framing, zero-auth speaker ring opcodes, and internal register table.
- [`docs/02-BENCH-CAPTURE-PLAYBOOK.md`](docs/02-BENCH-CAPTURE-PLAYBOOK.md) — Reproducible passive BLE, `13.56 MHz` NFC wake, and USB `BTPacketLogger` capture methodology.
- [`tools/onekey_ble_probe.py`](tools/onekey_ble_probe.py) — Standalone CLI probe for passive BLE scanning, GATT inspection, `BTPacketLogger` capture, and Flipper Zero NFC wake testing.

---

## Development & Verification

```bash
pytest -v
python3 scripts/audit_no_secrets.py
```

---

## License & Legal Notice

Released under the [MIT License](LICENSE).

- **Interoperability Notice (17 U.S.C. § 1201(f)):** Independent clean-room implementation created solely to enable local interoperability between user-owned hardware and Home Assistant. Contains zero proprietary vendor SDK code, firmware binaries, or cryptographic keys.
- **Trademarks:** *Milwaukee®*, *ONE-KEY™*, and *TICK™* are trademarks of Milwaukee Electric Tool Corporation. This project is an independent community integration and is not affiliated with, endorsed by, or sponsored by Milwaukee Electric Tool Corporation.
