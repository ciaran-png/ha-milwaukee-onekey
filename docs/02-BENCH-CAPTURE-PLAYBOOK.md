# 02: Synchronized Bench Capture Playbook (BLE + Flipper NFC + iOS PacketLogger)

This playbook coordinates all four bench instruments so we never burn a one-time factory-unpaired state before recording it.

---

## Instrument Roles

1. **Host BLE Scanner (`tools/onekey_ble_probe.py`) + ESPHome BLE Proxy:**
   - Captures every passive advertisement (`a3e68a83-…`, `0xFDF5`, `0x0165`, `0x6501`) with millisecond timestamps and inter-packet `Δt` (macOS CoreBluetooth reports an anonymized UUID; an ESPHome proxy in Home Assistant reveals the IEEE OUI/MAC).
2. **Optional External Marker Log (`--marker-log` JSONL stream):**
   - Optional physical button/event marker injected into the capture JSONL stream so physical actions on the tag (unboxing, Flipper NFC wake, shake/motion test, speaker ring) carry an exact ground-truth timestamp.
3. **Flipper Zero (`13.56 MHz` NFC):**
   - Inspects the factory NFC front-end (`ISO 15693-3`) before pairing and tests whether a `13.56 MHz` RF carrier pulse wakes the BLE radio.
4. **iPhone over USB (`com.apple.bluetooth.BTPacketLogger` -> `.pklg` -> `tshark`) + WebDriverAgent:**
   - Captures raw HCI / L2CAP / ATT / GATT reads, writes, and notifications between the official **Milwaukee ONE-KEY™** iOS app and user-owned hardware.

---

## Pre-Arrival Phone Prep

1. Install **MILWAUKEE® ONE-KEY™** from the iOS App Store, sign in, grant Bluetooth permission, and wait on the **Inventory** home screen before scanning the tag.
2. Install Apple's official **Bluetooth Logging for iOS** profile so `com.apple.bluetooth.BTPacketLogger` streams HCI records over USB.
3. Verify USB `BTPacketLogger` connectivity with `python3 tools/onekey_ble_probe.py check-iphone`.

---

## Step-by-Step Capture Sequence

### Stage 0 — Untouched Out-of-Box Baseline
```bash
python3 tools/onekey_ble_probe.py scan --duration 60 --out .local-stage0-unboxed.jsonl
```
Set the unopened retail package on the bench for 60 seconds before touching NFC or scanning the QR code.

### Stage 1 — Flipper Zero `13.56 MHz` NFC Field-Wake & Protocol Scan
```bash
python3 tools/onekey_ble_probe.py flipper-nfc-auto --mode field-only --out .local-stage1-field.txt
python3 tools/onekey_ble_probe.py flipper-nfc-auto --mode full --out .local-stage1-nfc.txt
```

### Stage 2 — Unpaired Read-Only GATT Enumeration
```bash
python3 tools/onekey_ble_probe.py gatt --wait 60 --read-all --out .local-stage2-gatt-unpaired.json
```

### Stage 3 — Official App Activation + All 3 Speaker Ring Tones (`BTPacketLogger`)
```bash
python3 tools/onekey_ble_probe.py sniff-ios --duration 300 --pklg .local-stage3-ios.pklg --adv-out .local-stage3-advs.jsonl
```
Activate the tag and trigger Speaker Tones **1**, **2**, and **3**, then summarize the ATT trace (with identifier payloads redacted) via:
```bash
python3 tools/onekey_ble_probe.py parse-pklg .local-stage3-ios.pklg
```

### Stage 4 — Post-Activation Passive Beacon, Shake Test & Standalone Replay
- Compare motionless vs. shaken passive `0x0165` 14-byte telemetry frames (`01 00 <3B TagID> ...`).
- Close the mobile app completely and verify standalone zero-key speaker ring commands (`0x77`) and firmware/status queries (`0x7E`, `0x7F`) over `BleakClient` and ESPHome Bluetooth proxies.
