# 01: Pre-Arrival Hardware, BLE & NFC Recon (Milwaukee ONE-KEY™)

Compiled Saturday, 2026-12-12 ahead of hardware testing. Every claim below separates **confirmed public record** (FCC exhibits, Bluetooth SIG tables, raw BlueZ captures, and public issue trackers) from **open bench questions**.

---

## 1. Landscape Verdict: What Exists Publicly Today (`0 -> 1` Gap)

A sweep across GitHub repositories and code search, Home Assistant Core (`generated/bluetooth.py`), the HACS default registry (`6,298` entries), `theengs/decoder`, `custom-components/ble_monitor`, `esphome/esphome`, `OpenMQTTGateway`, PyPI, and the Home Assistant Community forum (`t/233681`, open feature request since Oct 2020 with zero implementation) found:

- **Zero Home Assistant integrations** (Core, HACS, or custom repos) for Milwaukee ONE-KEY tags or tools.
- **Zero payload decoders** for Milwaukee's manufacturer-specific advertisement bytes.
- **Zero public GATT documentation** (services, characteristics, activation handshake, or how the built-in speaker is rung).
- **Zero public NFC dumps** of the `13.56 MHz` tag inside the current-generation `48-21-2301` Tracking Tag.

### Complete Public Prior Art

| Source | Date | What It Actually Contains | What It Leaves Undecoded |
|---|---|---|---|
| `IanMercer/pi-sniffer` (`16fcf347`, `3fed95f8`) | Oct 2020 | Fingerprints service UUID prefix `0xa3e68a83`, big-endian mfg ID `0x6501`, and Bluegiga OUI `88:6B:0F` as `"Milwaukee"` / `"Milwaukee Tick"`; notes slow `65–99 s` idle interval | No payload decoding, no GATT, no NFC |
| `carlguo2/CS598CG` (`test_data/output.txt:2877`) | Apr 2022 | Single raw BlueZ scan snapshot of a second tag (`58:8E:81:...`, Silicon Labs OUI) advertising `a3e68a83-4c4d-4778-bd0a-829fb434a7a1` and `ManufacturerData[357]` (`0x0165`) = `00 67 01 34 42 d6` | Raw data line only |
| `OffGridPete/Fieldwatch` (PR `#77`, closed) | 2025–2026 | Catalog stub listing SIG Company ID `0x0165` and SIG 16-bit member UUID `0xFDF5` | Classification table only |
| `ESPresense/ESPresense` (Issue `#2610`, PR `#2643`, commit `1106c1f`) | Nov 2026 | Keys devices advertising `a3e68a83-4c4d-4778-bd0a-829fb434a7a1` as `onekey:{mac}` and discards the companion iBeacon's bogus `-120 dBm` (`0x88`) tx-power byte; includes scan-filter notes posted in the public issue | Explicitly marks the 6-byte payload, `0xFDF5` 20+ byte frames, GATT, and state bits out of scope / unknown |
| `agittins/bermuda`, `ble_monitor`, `systemd/hwdb` | Various | Bluetooth SIG name lookup tables (`0x0165` = *Milwaukee Tool*, `0xFDF5` = *Milwaukee Electric Tools*) | Name tables only |

---

## 2. Target Hardware Matrix (Current Tag vs. Legacy TICK vs. Smart Tools)

Retailers carry the current-generation **ONE-KEY™ Bluetooth® Tracking Tag** (`48-21-2301` 1-pack; `48-21-2302` 2-pack; `48-21-2310` 10-pack), which replaced the older CR2032 **TICK™** (`48-21-2000`).

| Specification | Current Gen: ONE-KEY™ Bluetooth Tracking Tag (`48-21-2301` / `2302` / `2310`) | Legacy Gen: TICK™ Tracker (`48-21-2000`) | ONE-KEY™ Enabled Cordless Tools (`M18 FUEL w/ ONE-KEY`, `MX FUEL`) |
|---|---|---|---|
| **FCC ID** | **`P36-48212301`** (granted 2021-07-16, composite DTS + Part 15C; factory: Computime Ltd., lab: SGS Guangzhou `GZCR210602038703`) | `Contains FCC ID: QOQBT113` (Silicon Labs / Bluegiga `BLE113` modular grant) | Tool-specific `P36-...` grants |
| **IC ID** | `25187-48212301` | `Contains IC: 5123A-BGTBLE113` | Tool-specific |
| **BLE Radio** | `2402–2480 MHz`, **BLE 1M & BLE 2M PHY**, `430 µW` (`-3.7 dBm` conducted), rated `300–400 ft` | BLE 4.0 (`BLE113`, 1M PHY only), rated `100 ft` | BLE + internal backup coin cell (tracks even with M18 pack removed) |
| **NFC Radio (`13.56 MHz`)** | **Yes — FCC Part 15C (`13.56 MHz`) + top QR code** | No | Selected models carry NFC tap window |
| **Built-in Speaker / Buzzer** | **Yes — audible activation chirp + 3 selectable ring sounds** (`50–100 ft` findability) | No | No dedicated find-me speaker (LED / motor lockout) |
| **Accelerometer** | **Yes** — tracks motion and `"last time equipment was used"` | No | Tool trigger / runtime telemetry |
| **Physical Button** | **None on exterior** (fully sealed `IP68` / `IK06–IK08` housing, `1.9" x 0.5" x 1.5"`, `1.5"` hole spacing) | None (woken by pulling/reinserting CR2032) | Mode selector button (`1-2-3-4`) on tool foot |
| **Battery** | Built-in sealed **`CR3032`** (`3.0 V` lithium coin cell, ~500 mAh, 3-year rated life) | User-replaceable `CR2032` (1-year life, twist door) | M18/MX pack + internal backup coin cell (`good / fair / poor / dead`) |

### Crucial Hardware Consequence: Sealed Battery + No Physical Button + `13.56 MHz` NFC

1. **Battery preservation rule (same discipline as `DCE041`):** Because the `48-21-2301` runs on a **non-replaceable sealed `CR3032`**, our Home Assistant integration must **never hold a persistent GATT connection open**. Steady-state tracking, battery, and motion telemetry must run passively from advertisements, opening short (~0.5–1.5 s) connect → ring → disconnect GATT sessions only when the user presses an **Identify / Ring** button in Home Assistant.
2. **How a buttonless sealed tag wakes from factory shelf-sleep:**
   - Notice the FCC filing certifies `P36-48212301` as a **Composite Device** transmitting at **both `2.4 GHz` and `13.56 MHz`**, and Milwaukee's documentation states that **NFC + QR provides 2-step activation and identifies an item even when the ONE-KEY app is closed**.
   - Modern BLE SoCs used with Silicon Labs / Nordic designs (e.g., `nRF52832`/`nRF52833` `NFCT` or `EFR32BG22` paired with a dual-interface NFC tag IC like `NT3H2111` / `ST25DV`) use **13.56 MHz RF field detection** to wake the MCU from sub-microamp warehouse shelf-sleep with zero physical button, while simultaneously serving an NDEF URI/record to the reader.
   - **Rule #1 on unboxing:** Do **not** tap the iPhone to the tag first. Scan BLE passively out of the box first, then read it with **Flipper Zero NFC** while the BLE scanner is running to observe both the raw NFC memory pages/NDEF payload and whether Flipper's `13.56 MHz` field alone wakes the BLE radio!

---

## 3. Known BLE Advertisement Signatures & Quirks

### A. Bluetooth SIG Identifiers
- **Company Identifier:** **`0x0165`** (`357` decimal) — *Milwaukee Tool (formerly Milwaukee Electric Tools)*.
  - **CRITICAL ENDIANNESS QUIRK:** At least one firmware generation writes `0x0165` **big-endian (`01 65`)** in the AD type `0xFF` header instead of Bluetooth-standard little-endian (`65 01`).
  - As a result, standard BLE stacks (`bleak`, BlueZ, CoreBluetooth, ESPHome, Home Assistant) parse big-endian tags under `manufacturer_id = 0x6501` (**`25857` decimal**) and little-endian tags under `manufacturer_id = 0x0165` (**`357` decimal**)!
  - Both byte orders exist in the wild (confirmed across two independent BlueZ captures and verified in `com.milwaukeetool.mymilwaukee`, which checks `0x6501` first and falls back to `0x0165`). **Every scanner and Home Assistant `manifest.json` matcher must match both `357` and `25857`!**
- **Primary 128-bit Service UUID (Tracking Tags):**
  **`a3e68a83-4c4d-4778-bd0a-829fb434a7a1`**
  *(On the wire in AD type `0x07`, little-endian: `a1 a7 34 b4 9f 82 0a bd 78 47 4d 4c 83 8a e6 a3`.)*
- **16-bit SIG Member Service UUID (Tools / Extended Payloads):**
  **`0xFDF5`** (`0000fdf5-0000-1000-8000-00805f9b34fb`).

### B. Wild Capture Comparison (Only Two Tags Ever Published)

| Field | Wild Tag A (`ESPresense #2610`, Nov 2026) | Wild Tag B (`CS598CG` BlueZ scan, Apr 2022) |
|---|---|---|
| Public BLE MAC OUI | `88:6B:0F:...` (*Bluegiga Technologies* — likely legacy `TICK`) | `58:8E:81:...` (*Silicon Laboratories* — matches `2021+` SiLabs era, possibly `48-21-2301`!) |
| Address Type | `public` (connectable `ADV_IND`, no `local_name`) | `public` (no `local_name`) |
| Advertised Service UUID | `a3e68a83-4c4d-4778-bd0a-829fb434a7a1` | `a3e68a83-4c4d-4778-bd0a-829fb434a7a1` |
| Company ID on Wire | `01 65` → parsed by BlueZ/HA as **`0x6501` (`25857`)** | `65 01` → parsed by BlueZ/HA as **`0x0165` (`357`)** |
| 6-Byte Mfg Payload | **`00 20 18 dd 60 60`** | **`00 67 01 34 42 d6`** |
| Bytes `0..1` (Product ID) | `00 20` | `00 67` |
| Bytes `2..5` (Undecoded) | `18 dd 60 60` (does *not* match MAC bytes) | `01 34 42 d6` (does *not* match MAC bytes) |
| Companion iBeacon Frame | Apple `0x004C` (`02 15`), UUID `f34ebac4-7cd7-4027-878e-55f4e71d0309`, `major=0`, `minor=0`, **`tx_power = 0x88` (`-120 dBm`, bogus!)** | Not present in single snapshot |

### C. Publicly Reported Scan Filter Branches (From `ESPresense #2610`)
Public notes in `ESPresense/ESPresense#2610` report scanning for service UUIDs `a3e68a83-4c4d-4778-bd0a-829fb434a7a1` and `0xFDF5`, reading manufacturer data under `0x6501` or `0x0165`, checking the 2-byte Product ID (`payload[0:2]`), and branching by `(service_uuid, len(payload))`:
1. **`a3e68a83-…` + `len >= 6` bytes:** Standard Tracking Tag / TICK frame (`00 20 ...`, `00 67 ...`).
2. **`0xFDF5` + `len >= 20` bytes:** Extended tool / smart-equipment telemetry frame.
3. **Additional parser branches:** `5-byte`, `14+ byte`, and `"OneKeyCard"` (`20+ byte`) frames.

---

## 4. High-Value Questions Our Bench Session Will Answer Today

1. **Out-of-Box Shelf State & NFC Wake (`Flipper Zero` + `Mac/ESPHome BLE`):**
   - Is a brand-new `48-21-2301` completely silent on BLE before activation, or slow-beaconing an "unactivated" flag?
   - What exact NFC tag type (`NTAG213/215`, `ST25DV`, `ISO14443-4` Type 4, or MCU `NFCT`) and NDEF records live at `13.56 MHz`? Does holding Flipper's NFC reader to the tag wake its BLE radio? Does the NFC memory change *after* activation in the ONE-KEY app (meaning dual-interface I2C/NFCT bridged directly to the MCU!)?
2. **Decoding Bytes `2..5` (or Extended Frames) of the `0x0165`/`0x6501` Advertisement:**
   - Are bytes `2..5` (`4` bytes = `32` bits) a static 32-bit Tag Serial/ID, a rolling counter, or packed status fields (battery status `good/fair/poor/dead`, activated bit, accelerometer motion flag / "last moved" age counter)?
   - Does shaking/moving the tag (timestamped via external hardware marker logs) immediately shorten the slow `30–99 s` beacon interval or mutate any advertisement byte?
3. **Full GATT Service & Characteristic Map + Speaker Ring Protocol (`iPhone USB BTPacketLogger`):**
   - What GATT services and characteristics does `48-21-2301` expose before and after activation?
   - How does the ONE-KEY app authenticate to the tag and trigger **each of the 3 built-in speaker buzzer sounds**?
   - Just like `ha-dewalt-toolconnect` (`DCE041`), can Home Assistant ring all 3 speaker sounds locally via an ESPHome Bluetooth proxy using an owner key captured during pairing — or even commission/ring completely offline with zero cloud?
