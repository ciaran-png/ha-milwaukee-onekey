<h1 align="center">Milwaukee ONE-KEY — Local BLE for Home Assistant</h1>

<p align="center">
  <b>100% local Bluetooth Low Energy integration for the Milwaukee ONE-KEY™ Bluetooth® Tracking Tag (<code>48-21-2301</code> / <code>48-21-2302</code>)</b><br>
  <sub>No cloud · No location services needed · No password required · Works directly over Home Assistant Bluetooth & ESPHome BLE Proxies</sub>
</p>

<p align="center">
  <img alt="Home Assistant" src="https://img.shields.io/badge/Home%20Assistant-local__push-41BDF5">
  <img alt="BLE" src="https://img.shields.io/badge/BLE-0x0165%20%2B%200xFDF5-D61C24">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-2ea44f">
</p>

<p align="center">
  <img alt="The ONE-KEY tag card: Drill case, Garage, heard just now, battery 87 percent, Find it" src="docs/images/card.png" width="520"><br>
  <sub>From a private test Home Assistant with a pretend tag. Every name is a placeholder.</sub>
</p>

## Highlights

- **Local Home Assistant integration & wire-protocol spec for Milwaukee ONE-KEY (`48-21-2301`):** Decodes Milwaukee's `0x0165` (`357`) and byte-swapped `0x6501` (`25857`) passive BLE advertisements and `0xFDF5` / `80c7b47e-0d04-44d9-9fa7-245e83c4fc66` GATT command pipe directly on your LAN.
- **Zero password, zero cloud account, and zero GPS required:**
  - Battery and status are read over local Bluetooth. Nothing here depends on a phone, an account or Location Services.
  - **`milwaukee_onekey`** decodes **Coin-Cell Battery %**, **Nearest BLE Scanner / Room Proxy** and **BLE RSSI**, and triggers **all 3 built-in Speaker Ring Tones (`Tone 1`, `Tone 2`, `Tone 3`)** completely locally with **no owner key or cloud token required**.
  - With the optional owner key it also reads the tag's own **motion counter** (register `0xA056`) on a timer you choose, for **Motion**, **Last Motion** and **Motion Events**. See [Motion and the owner key](#motion-and-the-owner-key).
- **Engineered for the sealed 3-year coin cell (`CR3032`):**
  - **No background connections without the owner key:** battery, range and room come passively from advertisements and persist across Home Assistant restarts via `Store`. With the key, one short connection per movement check (default every 30 minutes, 0 turns it off).
  - **Find it connects at once:** the tag sends a status advert about every `3.0 s`, still or moving (measured on one activated tag, Thu 12/17/2026). Pressing **`Ring Tag (Tone 1 / 2 / 3)`** connects as soon as an adapter or proxy that can connect has heard the tag in the last 2 minutes, sends the 9-byte `0x77` ring frame, and disconnects.

---

## Set up

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ciaran-png&repository=ha-milwaukee-onekey&category=integration)

1. Install with HACS: open **HACS**, search for **Milwaukee ONE-KEY** (or click the button above), download it, then restart Home Assistant. Once the integration is in the HACS default list, the search finds it. Until then, add `https://github.com/ciaran-png/ha-milwaukee-onekey` under **HACS → ⋮ → Custom repositories** as an **Integration** first. On Home Assistant 2026.11 and newer the built-in Marketplace takes the place of HACS: the button opens this repository there too, or go to **Settings > Marketplace**, choose **Add from link** and paste that address. Adding a repository this way needs the Marketplace to be connected to GitHub. (Or copy `custom_components/milwaukee_onekey` into `/config/custom_components/` and restart.)
2. Bring the tag near a Bluetooth adapter or proxy. Home Assistant shows it under **Settings > Devices and services > Discovered**.
3. Choose **Add**, then **Submit**.
4. Home Assistant offers to put the tag's card on a dashboard. Pick one, or **Not now**. Only dashboards you have edited yourself are offered, so a dashboard Home Assistant builds for you is never changed. The card is added at the end of that dashboard's first view that can hold cards, and nothing else on the dashboard is changed. If the dashboard already has this tag's card, nothing is added. The done screen says which dashboard. Rename the tag or pick an area on the last screen if you like.

Good to know:
- You need a Bluetooth adapter or an ESPHome Bluetooth proxy. If there is none, setup says so and links to the Bluetooth setup.
- No tag on the Discovered list? Use **Add integration**, pick **Milwaukee ONE-KEY**. Home Assistant listens for up to 90 seconds. The tag sends a signal about every 3 seconds, but adapters and proxies miss many of them, so it can take a minute to be heard. Tags you already added are not listed.
- A brand-new tag must be activated once in the Milwaukee ONE-KEY app. After that the app and account are not needed.
- **Find it** rings the tag. It connects at once when an adapter or proxy that can connect heard the tag in the last 2 minutes; otherwise it waits up to a minute for one to, then keeps trying to connect for up to another minute before it gives up. The card shows when it is waiting, connecting or ringing, and says why when it fails. "The tag accepted the ring" means the tag answered the command; Home Assistant cannot hear whether it made a sound. What limits it: a proxy that can only listen cannot ring the tag, and a weak link to a far proxy can take several tries (one connection took 7.7 s and another 19.5 s on 12/17/2026).
- Settings (open the tag's entry under **Settings > Devices and services > Milwaukee ONE-KEY** and choose **Configure**): how long before the tag counts as away (default 600 seconds), an optional owner key, and how often to check for movement when the key is set.

### Motion and the owner key

Without the owner key there is no motion data, and the Motion, Last Motion and Motion Events entities are not created. 0.1.0 showed them for everyone, read from advert bytes that turned out not to carry motion; see [CHANGELOG.md](CHANGELOG.md).

Where the key comes from: the repo documents it only as the tag's own 8-byte key, typed as 16 characters from 0 to 9 and a to f, that is written to register `0x003B` to unlock the tag and cannot be read back ([wire protocol spec](docs/03-WIRE-PROTOCOL-SPEC.md)); the docs give no steps for getting it, and Home Assistant cannot read it from the tag.

The owner key is set in the tag's settings. Once saved, it is never shown again, not even as dots: the field always starts empty. Leave it empty to keep the saved key, or type a new key to replace it. To remove it, turn on **Forget the saved owner key** (shown only while a key is saved) and save.

With the owner key, Home Assistant reads the tag's own motion counter:
- **Check for movement every** (default 30 minutes, 0 turns it off). Each check is one short connection, which uses a little of the sealed coin cell, so do not set it very low. **Sync Tag Status** also checks.
- **Sync Tag Status** with the owner key also sets the tag's clock (register `0x0037`) to Home Assistant's current time, after it has read the counter. The timed checks do not set the clock, and Sync without the owner key only reads.
- **Motion Events** is the tag's own number. **Last Motion** is the time of the check that noticed the number went up, not the moment the tag moved, which can be up to one interval earlier. **Motion** turns on for 2 minutes after such a check.
- **Motion** is unknown until the counter has been read, and again when it was not read for 6 intervals (3 hours by default), for example because the tag was away, no adapter or proxy could connect, or the key was not accepted. If the next read finds movement, Motion first goes to `off` and then to `on`, so an automation that waits for `off` to `on` still fires. The last read from before a restart counts. With the timed checks turned off, the last read stands.
- The first check after setup, or after updating from 0.1.0, only records the number. After a restart the last number is kept, so movement while Home Assistant was off is noticed at the next check. A lower number than last time means the tag was reset and starts a new count; 65535 rolls over to 0.
- Checks are skipped when the tag is out of range or no adapter or proxy that can connect heard it lately, while Find it or Sync runs, and for longer after a failed check. A skip only shows in the debug log.
- If the tag does not accept the owner key during a check, a message appears under **Settings > System > Repairs**. It goes away when the key changes, the counter is read or the timed checks are turned off.

### Dashboard card

The integration ships its own card, so there is nothing else to install. When you add your first tag, it adds the card to **Settings > Dashboards > Resources** by itself (one entry, updated on each version, removed when you remove the last tag you added). A tag that is only discovered, ignored or not added changes nothing there, and neither does closing the setup dialog. If your resources are set in YAML, it loads the card another way instead.

If you chose a dashboard during setup, the card is already on it. To add it yourself, open a dashboard and choose **Edit**, then **Add card**. It opens on **By entity**: pick any of the tag's sensors, then scroll the cards on the right past **Suggestions** to **ONE-KEY tag** under **Community**, and choose it. Or choose **By card** and search for **ONE-KEY**. Pick your tag; you can also choose the Find it sound (Tone 1, 2 or 3), a name, and a compact layout. In YAML:

```yaml
type: custom:milwaukee-tag-card
device: <your tag's device id>
find_tone: "1"      # 1, 2 or 3
layout: full        # or compact
```

**When to refresh.** A browser tab reads the card list once, the first time it shows a dashboard. If the tab showed a dashboard (or was opened at the main address, which starts on one) before the tag was set up, refresh it once. A tab that stayed in Settings until setup finished needs no refresh. With resources set in YAML, a tab opened before the tag was set up needs one refresh. "Configuration error" where the card should be means that tab needs the refresh; in the phone app, close the app fully and open it again.

Give each Bluetooth proxy and adapter a room under Settings, Devices and services, so the card can say which room the tag is in.

The card works on every dashboard, including YAML dashboards. Google Cast displays load dashboard resources, so the card should show there in the default setup; this has not been tried. With resources set in YAML, Cast does not get the card. Card suggestions when you pick one of the tag's entities need Home Assistant 2026.6 or newer.

---

## Entities (15 with the owner key, 12 without)

| Entity | Type | Unit / Class | Default | Description |
|---|---|---|---|---|
| `Battery` | `sensor` | `%` (`battery`) | Enabled | Coin-cell battery level decoded passively from active `0x0165` telemetry frames and persisted in `Store` |
| `Motion` | `binary_sensor` | `moving` | Owner key only | `on` for 2 minutes after a check notices the tag's motion counter went up; unknown until the counter has been read, or when it was not read for 6 intervals |
| `Last Motion` | `sensor` | `timestamp` | Owner key only | Time of the check that noticed movement (the move itself was earlier) |
| `Motion Events` | `sensor` | count | Owner key only | The tag's own motion counter, register `0xA056`, as of the last check |
| `Nearest Scanner` | `sensor` | text | Enabled | Friendly name of the Home Assistant adapter or ESPHome BLE proxy hearing the tag |
| `Ring Tag (Tone 1)` | `button` | `identify` | Enabled | Rings the built-in piezo speaker with Milwaukee Tone 1 (`0x77` / `0x08`) |
| `Ring Tag (Tone 2)` | `button` | action | Enabled | Rings the built-in piezo speaker with Milwaukee Tone 2 (`0x77` / `0x01`) |
| `Ring Tag (Tone 3)` | `button` | action | Enabled | Rings the built-in piezo speaker with Milwaukee Tone 3 (`0x77` / `0x02`) |
| `Sync Tag Status` | `button` | diagnostic | Enabled | Reads status (`0x7E`) and firmware (`0x7F`). With the owner key it also reads the motion counter and then sets the tag's clock (register `0x0037`) to the current time; fails rather than reporting success when the counter was not read (15 s cooldown; do not automate on a fast timer) |
| `In Bluetooth Range` | `binary_sensor` | `connectivity` | Enabled | `on` when heard within the configurable presence window (default `600 s`); after a start, unknown until the tag is heard or that time has passed, unless the tag was already away before |
| `Activated` | `binary_sensor` | diagnostic | Enabled | `on` when broadcasting the 14-byte activated frame (vs. 5-byte factory frame) |
| `Last Seen` | `sensor` | `timestamp` | Disabled | Timestamp of the most recent passive BLE packet (disabled by default to spare recorder writes) |
| `Signal Strength` | `sensor` | `dBm` | Disabled | Passive BLE RSSI (exposes `calibrated_rssi_1m_dbm = -56` attribute from interleaved proximity frames) |
| `Find it status` | `sensor` | enum, diagnostic | Enabled | What Find it is doing: Ready, Waiting to hear the tag, Connecting, Ringing (command sent), Ring accepted, Could not ring. Used by the card |
| `Telemetry Status Code` | `sensor` | raw byte | Disabled | Raw byte 5 / internal register `0xA048` (`0x76` nominal) |

---

## Example Automations

### Alert if a tagged tool bag or case moved overnight (owner key needed)

Motion comes from a check every so often (30 minutes by default), so this tells you the case moved since the last check, not the moment it moved. Set **Check for movement every** lower for a faster alert, at some cost to the coin cell.

A tag added as **ONE-KEY tag BBCC** gets entity ids such as `binary_sensor.one_key_tag_bbcc_motion`. Replace `bbcc` below with your tag's, or pick the entities in the automation editor. Replace `notify.mobile_app_your_phone` with your phone's notify action.

```yaml
automation:
  - alias: "Shop security: alert when the tagged tool case moved overnight"
    triggers:
      - trigger: state
        entity_id: binary_sensor.one_key_tag_bbcc_motion
        from: "off"
        to: "on"
    conditions:
      - condition: time
        after: "22:00:00"
        before: "06:00:00"
    actions:
      - action: notify.mobile_app_your_phone
        data:
          title: "Tool case moved"
          message: >-
            The tool case moved since the last check. Last heard near
            {{ states('sensor.one_key_tag_bbcc_nearest_scanner') }}
            (battery {{ states('sensor.one_key_tag_bbcc_battery') }}%).
```

---

## What is verified

All checks were made on one tag: model `48-21-2301`, firmware `2.2.2.0`. The measurements and their dates are in the [wire protocol spec](docs/03-WIRE-PROTOCOL-SPEC.md) and [CHANGELOG.md](CHANGELOG.md).

Verified on that tag:

- The status advert under company ID `0x0165`, about every 3 seconds whether the tag is still or moving, with the battery byte.
- Find it with all three ring tones, with no owner key.
- Sync Tag Status: the status and firmware reads.
- With the owner key, the motion counter: it read 99 before a shake, 105 during it and 106 after.
- The room of the adapter or proxy that heard the tag.

Not verified, and known limits:

- Any other tag and any other firmware. `48-21-2302` is the two-pack of the same tag.
- The older TICK tracker (`48-21-2000`) and ONE-KEY tools are not supported. Setup looks for this tag's frames only.
- Battery below 100%. In the recorded measurements the battery byte read `0x64` (100%) on a fresh cell, so how the number falls as the cell drains has not been seen.
- What the motion counter counts. It rose by 6 in about 20 seconds of shaking. Motion also needs the owner key, and the docs give no steps for getting it (see [Motion and the owner key](#motion-and-the-owner-key)).
- How a real tag answers a wrong owner key. The Repairs message was tested with a pretend tag that answers with an error, either to the key itself or to the counter read after it. A real tag may answer with an error for another reason. Only busy (`0x1006`) in answer to the key is not taken as a wrong key.
- Whether the tag always makes a sound when it accepts a ring.
- Whether a still tag always accepts a connection. Two connections took 7.7 s and 19.5 s, and three other attempts did not find the tag.
- Whether the tag keeps the time that Sync sends with the owner key. The reply to the clock write is not checked.
- Whether this tag ever advertises under the byte-swapped company ID `0x6501`. The spec records `0x0165`; `0x6501` is matched because public captures of other Milwaukee tags show it.
- The setup screens were tested with a pretend tag in a private Home Assistant.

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

The audit also runs inside `pytest`. To check for your own addresses, serial numbers and network names as well, keep them in a file outside the repository, one per line, and add `--private-values <that file>`.

### Debug log

Turn on **Enable debug logging** on the Milwaukee ONE-KEY page under **Settings > Devices and services**. For Find it, Sync Tag Status and the movement checks the log then says which adapter or proxy last heard the tag before connecting, how long the connection took, which commands were sent, how the tag answered, and the outcome. This integration's own log lines never contain the owner key.

---

## License & Legal Notice

Released under the [MIT License](LICENSE).

- **Interoperability Notice (17 U.S.C. § 1201(f)):** Independent implementation created solely to enable local interoperability between user-owned hardware and Home Assistant. Contains no vendor source code, SDK code, firmware binaries, or cryptographic keys.
- **Trademarks:** *Milwaukee®*, *ONE-KEY™*, and *TICK™* are trademarks of Milwaukee Electric Tool Corporation. This project is an independent community integration and is not affiliated with, endorsed by, or sponsored by Milwaukee Electric Tool Corporation.
