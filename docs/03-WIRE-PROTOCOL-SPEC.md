# 03: Milwaukee ONE-KEY Bluetooth Tracking Tag (`48-21-2301`) — Wire Protocol Specification

Independent protocol documentation derived from live RF/BLE observation of user-owned retail hardware (`Model 48-21-2301`, `FCC ID: P36-48212301`, firmware `02.02.02.00`). All device-specific identifiers below use synthetic examples (`AA BB CC`, `60:F0:AA:00:00:01`).

---

## 1. Silicon & Radio Architecture

| Subsystem | Observed Hardware / Value |
|---|---|
| **BLE SoC (`0x2A24`)** | STMicroelectronics `BlueNRG-LP` (Cortex-M0+, Bluetooth LE 5.2) |
| **Firmware (`0x2A26` / `0x7F`)** | `'02020200'` (`2.2.2.0`) |
| **Internal Codename (`reg 0x0023`)** | `'NextGen Tracker'` |
| **NFC Front-End** | `ISO 15693-3` (NFC-V vicinity tag, `13.56 MHz`). The Bluetooth side advertises every `3.0 s` still or moving (section 2.4); the effect of an NFC field on it was not measured |
| **IEEE BLE OUI** | `60:F0:AA` (`connectable = True`, default ATT `MTU = 23`) |
| **Beacon Duty Cycle** | Status advert every `3.0 s` at all times, still or moving, plus a short burst of the rolling frame about once a minute (measured Thu 12/17/2026, see section 2.4; this replaces an earlier `~60–90 s at rest` claim, which was wrong). `~12 s` automatic GATT idle-disconnect watchdog |

---

## 2. Passive BLE Advertisements

The tag advertises Bluetooth SIG Member Service UUID `0000fdf5-0000-1000-8000-00805f9b34fb` (`0xFDF5`) and manufacturer-specific data under **Bluetooth SIG Company ID `0x0165` (`357` decimal — Milwaukee Electric Tool Corporation)**.

### 2.1 Factory-Unactivated Frame (5 Bytes under `0x0165`)

```text
Offset:  00 01 | 02 03 04
Bytes:   01 00 | AA BB CC
         ^^^^^   ^^^^^^^^
         ProdID  3-byte hardware Tag ID (matches register 0x0004)
```

### 2.2 Activated Status Frame (14 Bytes under `0x0165`)

Once activated, the `01 00` manufacturer payload expands from 5 bytes to 14 bytes:

```text
Offset:              00 01 | 02 03 04 | 05 | 06 | 07 08 09 10 11 12 | 13
Older capture:       01 00 | AA BB CC | 76 | 00 | FF FF FF FF FF FF | FF
12/17/2026, always:  01 00 | AA BB CC | 73 | 00 | 80 00 00 00 00 00 | 64
```

Correction, Thu 12/17/2026: bytes `7..12` do **not** carry motion. On an activated tag they read `80 00 00 00 00 00`, and byte 6 reads `00`, while the tag lies still, during a 30 s shake and after it (section 2.4). Earlier versions of this document, and 0.1.0 of the integration, read `80 ..` as "moving"; that was wrong. Motion is in register `0xA056` (section 6).

```text
```

| Byte Offset | Size | Field | Meaning |
|---|---|---|---|
| `0..1` | 2 B | `product_header` | `0x01 0x00` (`48-21-2301` Bluetooth Tracking Tag) |
| `2..4` | 3 B | `tag_id` | Static 24-bit tag identifier (also stored in `reg 0x0004[2:5]`) |
| `5` | 1 B | `sensor_byte` | Live mirror of internal 1-byte sensor register `0xA048` (observed `0x76 = 118` at room temperature) |
| `6` | 1 B | `status_flags` | `0x00` in nearly every frame. Seen as `0x40` twice, at 13:04:36 and 13:05:02 on 12/17/2026; meaning unknown |
| `7..12` | 6 B | `unknown` | `80 00 00 00 00 00` on an activated tag whether still or shaken. Not motion. Meaning unknown (`FF ..` seen in older captures) |
| `13` | 1 B | `battery_pct` | `0x00..0x64` (`0..100%`) coin-cell battery percentage (`0x64 = 100%` on a fresh cell, still or moving on 12/17/2026). `0xFF` seen only in older captures, read as unknown |

### 2.3 Interleaved Rolling Proximity Frame (23 Bytes under `0x0165`)

Between 14-byte telemetry beacons, the tag interleaves a 23-byte iBeacon-shaped proximity frame under **Milwaukee's own Company ID `0x0165`** (not Apple `0x004C`) using a rotating 128-bit privacy UUID:

```text
Offset:  00 01 | 02 .. 17 (16 B)                  | 18 19 | 20 21 | 22
Bytes:   02 15 | <rotating 128-bit proximity UUID> | 00 01 | 00 01 | C8
```

- `byte[22] = 0xC8` (signed int8 `-56 dBm` calibrated 1-meter reference RSSI used for proximity range bars).

---

### 2.4 Measurement, Thu 12/17/2026: advert rate and motion

One activated tag, firmware `2.2.2.0`, over a few minutes. A software radio recorded every packet on advertising channel 37; four Home Assistant receivers logged what they passed on.

- **Still for 4 minutes:** a status frame every `3.00 s` (gaps of 2.4 to 3.0 s), all identical, bytes `5..13` = `73 00 80 00 00 00 00 00 64`. A rolling proximity frame came in short bursts about once a minute.
- **Held, and shaken for 30 s:** the same `3.0 s` period and the same bytes `6..12`. Nothing in the status frame changed with motion.
- **What Home Assistant saw:** most packets never reached it. Each receiver passed on a status frame every 10 to 60 s, and Home Assistant does not call back again for an identical payload, so a fresh-looking time can still be a minute old. This is where the earlier `60–90 s at rest, 3 s on motion` claim came from.
- **Register `0xA056` after the `0x003B` session opened:** first two bytes `99` before the shake, `105` during it and `106` after it was put down. While one connection stayed open the number did not change, and every second read sent about a second after the first got no reply. Connecting took `19.5 s` once and `7.7 s` once; three other attempts while the tag lay still did not find it.

What this does not show: the counter's exact unit (it rose by 6 in 20 s of shaking), whether a still tag is always connectable, and the meaning of byte 6 (`0x40` twice) and bytes `7..12`.


## 3. GATT Table (`MTU = 23`)

| Service UUID | Characteristic UUID | Props | Notes |
|---|---|---|---|
| `0x180A` (Device Info) | `0x2A29` | `read` | `'Milwaukee Tool\x00'` |
| `0x180A` (Device Info) | `0x2A24` | `read` | `'BlueNRG-LP\x00'` |
| `0x180A` (Device Info) | `0x2A25` | `read` | `'0100FFFFFFMKE\x00\x00'` |
| `0xFDF5` (Milwaukee) | `80c7b47e-0d04-44d9-9fa7-245e83c4fc66` | `write-without-response, notify` | **Primary Command & Reply Pipe** |
| `0xFDF5` (Milwaukee) | `0x2A26` | `read` | `'02020200'` (`2.2.2.0`) |
| `0xFDF5` (Milwaukee) | `0020fd5f-0000-1000-8000-00805f9b0165` | `write` | Auxiliary write port |
| `0xFDF5` (Milwaukee) | `0021fd5f-0000-1000-8000-00805f9b0165` | `read` | 4-byte status word (`00000000`) |
| `1d14d6ee-fd63-4fa1-bfa4-8f47b42119f0` | `f7bf3564-fb6d-4e53-88a4-5e37e0326063` | `write` | Bootloader / OTA DFU service |

---

## 4. Command Framing & Checksum (`80c7b47e-0d04-44d9-9fa7-245e83c4fc66`)

All commands are unencrypted GATT `Write Without Response` (`0x52`) PDUs with a **big-endian 16-bit unsigned byte-sum checksum**:

```text
Request:      [cmd: u8] [seq: u8 (0x01..0x7F)] [len: u8] [payload: len B] [sum16_be: u16]
Simple ACK:   [0x80] [seq: u8]
Data Reply:   [0x81] [seq: u8] [len: u8] [payload: len B] [sum16_be: u16]
Error Reply:  [0x83] [seq: u8] [0x02]    [err_code: u16_be] [sum16_be: u16]
```

Where:
$$\text{sum16\_be} = \left(\sum_{i=0}^{N-1} \text{byte}[i]\right) \bmod 65536$$

### Error Codes (`0x83`)

| Code | Meaning |
|---|---|
| `0x1001` | Invalid request/payload length |
| `0x1002` | Unknown attribute / register ID |
| `0x1004` | Write-only or access denied |
| `0x1005` | Unsupported top-level command opcode |
| `0x1006` | Busy / invalid state (e.g. speaker already playing a tone) |

---

## 5. Speaker Buzzer Ring Commands (Zero Password / Zero Auth Required)

The built-in piezo speaker accepts direct local ring commands **without** requiring any cloud token, account login, or prior `0x003B` write:

| Action | Opcode | Payload (`4 B`) | Full Wire Example (`seq = 0x65`) | Reply |
|---|---|---|---|---|
| **Play Tone 1** | `0x77` | `03 01 08 01` | `77 65 04 03 01 08 01 00 ED` | `80 65` |
| **Play Tone 2** | `0x77` | `03 01 01 01` | `77 6D 04 03 01 01 01 00 EE` | `80 6D` |
| **Play Tone 3** | `0x77` | `03 01 02 01` | `77 71 04 03 01 02 01 00 F3` | `80 71` |

---

## 6. Top-Level Commands & Internal Register Map (`cmd = 0x01`)

- **Read Register:** `cmd = 0x01`, payload = `[reg_hi, reg_lo, expected_len]` (`3 B`). Passing `expected_len = 0` succeeds on variable/self-sized registers (`0x0000`, `0x0004`, `0x0063`, `0x007C`, `0xA050`, `0xA056`); fixed-size registers require their exact byte length.
- **Write Register:** `cmd = 0x01`, payload = `[reg_hi, reg_lo, data...]` (`2 + N` bytes) -> replies `80 <seq>`.

| Command / Register | Size | Direction | Observed Value / Meaning |
|---|---|---|---|
| `cmd 0x7E` | 1 B | Read | Status bitmask (`0x20`) |
| `cmd 0x7F` | 4 B | Read | Firmware tuple (`02 02 02 00` = `2.2.2.0`) |
| `reg 0x0000` | 2 B | Read | Device state (`00 01`) |
| `reg 0x0004` | 5 B | Read | Product header + 3-byte Tag ID (`01 00 AA BB CC`) |
| `reg 0x0009` | 4 B | Read | Hardware / board config word (`35 87 00 C1`) |
| `reg 0x000D` | 4 B | Read | Firmware version tuple (`02 02 02 00`) |
| `reg 0x0011` | 4 B | Read | Factory provisioning Unix epoch (`uint32_be`) |
| `reg 0x0015` | 4 B | Read | Expiry / secondary epoch (`FF FF FF FF` unset) |
| `reg 0x0023` | 15 B | Read | ASCII product codename (`'NextGen Tracker'`) |
| `reg 0x0037` | 4 B | R/W | **RTC Wall-Clock Epoch** (`uint32_be` Unix UTC seconds; readable without session auth, writable after `0x003B` owner-key unlock) |
| `reg 0x003B` | 8 B | Write | Per-tag 8-byte owner session key unlock/close (`01 <seq> 0A 00 3B <8B_owner_key> <sum16_be>`). Not required for passive telemetry, speaker ring (`0x77`), status (`0x7E`), or firmware (`0x7F`) |
| `reg 0x0063` | 6 B | Read | IEEE 48-bit BLE MAC address (`60:F0:AA:XX:XX:XX`) |
| `reg 0x0069` | 2 B | Read | Protocol / hardware revision (`02 00`) |
| `reg 0x007C` | 2 B | Read | Capability flags (`00 07`) |
| `reg 0xA040` | 8 B | R/W | Rolling proximity beacon challenge/response |
| `reg 0xA048` | 1 B | Read | Live 1-byte sensor register mirrored in passive advert byte 5 (`0x76`) |
| `reg 0xA050` | 10 B | Read | Auxiliary log buffer (`00..00`) |
| `reg 0xA056` | 12 B | Read (`0x003B` auth) | **Motion & Telemetry Summary:** `[wake_count: u16_be] [sensor_cur: u8] [sensor_ref: u8] [bucket_interval_s: u16_be = 1800] [flags: u16_be] [reserved: 4B]` (a motion counter: `99 -> 105` during a shake and `106` after it on 12/17/2026; earlier `11 -> 20` on a shake). Read it after the session opens and retry a read that gets no reply; it stays the same for the length of one connection |
