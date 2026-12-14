#!/usr/bin/env python3
"""BLE + iOS PacketLogger + Flipper NFC Bench Probe for Milwaukee ONE-KEY Tracking Tags (48-21-2301).

Matches all verified Milwaukee ONE-KEY BLE signatures:
  - 16-bit SIG Member UUID   : 0000fdf5-0000-1000-8000-00805f9b34fb (0xFDF5)
  - 128-bit Tag Service UUID : a3e68a83-4c4d-4778-bd0a-829fb434a7a1
  - SIG Company ID (LE wire) : 0x0165 (357)
  - SIG Company ID (BE wire) : 0x6501 (25857)

Subcommands:
  python3 tools/onekey_ble_probe.py scan [--duration 180] [--marker-log PATH] [--out .local-scan.jsonl]
  python3 tools/onekey_ble_probe.py gatt [--wait 90] [--address ADDR] [--out .local-gatt.json]
  python3 tools/onekey_ble_probe.py check-iphone
  python3 tools/onekey_ble_probe.py sniff-ios [--duration 300] [--marker-log PATH] [--pklg .local-ios.pklg]
  python3 tools/onekey_ble_probe.py parse-pklg .local-ios.pklg
  python3 tools/onekey_ble_probe.py inspect-nfc .local-tag.nfc
  python3 tools/onekey_ble_probe.py pull-flipper-nfc [--name newest]
  python3 tools/onekey_ble_probe.py flipper-nfc-auto [--mode full|field-only] [--out .local-flipper-nfc.txt]
  python3 tools/onekey_ble_probe.py hackrf-ble-check
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import glob
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any

ONEKEY_TAG_SERVICE_UUID = "a3e68a83-4c4d-4778-bd0a-829fb434a7a1"
ONEKEY_MEMBER_SERVICE_UUID = "0000fdf5-0000-1000-8000-00805f9b34fb"
MILWAUKEE_CID_LE = 0x0165
MILWAUKEE_CID_BE = 0x6501
APPLE_CID = 0x004C
KNOWN_IBEACON_HEX = "f34ebac47cd74027878e55f4e71d0309"

SAFE_READ_UUID_PREFIXES = (
    "00002a00-",
    "00002a19-",
    "00002a24-",
    "00002a26-",
    "00002a27-",
    "00002a28-",
    "00002a29-",
)


def _ts() -> str:
    return dt.datetime.now().strftime("%H:%M:%S.%f")[:-3]


def _iso_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def _python_with_module(env_var: str, module_name: str) -> str:
    override = os.environ.get(env_var)
    if override and os.path.exists(override):
        return override
    for candidate in ("python3", "python3.11", "python3.12", "python3.13"):
        exe = shutil.which(candidate)
        if exe:
            chk = subprocess.run(
                [exe, "-c", f"import {module_name}"],
                capture_output=True,
                check=False,
            )
            if chk.returncode == 0:
                return exe
    return "python3"


def is_milwaukee_adv(
    service_uuids: list[str], mfg_data: dict[int, bytes], include_all: bool = False
) -> tuple[bool, str]:
    uuids_low = [u.lower() for u in service_uuids]
    if ONEKEY_TAG_SERVICE_UUID in uuids_low:
        return True, "uuid:a3e68a83"
    if ONEKEY_MEMBER_SERVICE_UUID in uuids_low:
        return True, "uuid:0xfdf5"
    if MILWAUKEE_CID_LE in mfg_data:
        return True, "cid:0x0165(LE)"
    if MILWAUKEE_CID_BE in mfg_data:
        return True, "cid:0x6501(BE)"
    apple_raw = mfg_data.get(APPLE_CID, b"")
    if len(apple_raw) >= 23 and apple_raw[:2] == b"\x02\x15":
        if apple_raw[2:18].hex().lower() == KNOWN_IBEACON_HEX or apple_raw[22] == 0x88:
            return True, "ibeacon:onekey"
    if include_all:
        return True, "all"
    return False, ""


async def tail_external_markers(
    marker_log: Path | None,
    stop_ev: asyncio.Event,
    sink: list[dict[str, Any]],
    fp: Any,
) -> None:
    """Tail an optional JSONL hardware event log and inject synchronized markers."""
    if marker_log is None or not marker_log.exists():
        return
    pos = marker_log.stat().st_size
    print(f"[{_ts()}] Armed external marker tail on {marker_log.name}", flush=True)
    while not stop_ev.is_set():
        await asyncio.sleep(0.25)
        try:
            cur_size = marker_log.stat().st_size
            if cur_size < pos:
                pos = 0
            if cur_size > pos:
                with marker_log.open("r", encoding="utf-8", errors="replace") as fh:
                    fh.seek(pos)
                    chunk = fh.read()
                    pos = fh.tell()
                for line in chunk.splitlines():
                    if "event" in line:
                        m = re.search(r"(\{.*\})", line)
                        payload = json.loads(m.group(1)) if m else {"raw": line}
                        rec = {
                            "ts": _ts(),
                            "utc": _iso_utc(),
                            "epoch": round(time.time(), 3),
                            "event": "external_marker",
                            "marker_event": payload.get("event_type") or payload.get("event"),
                        }
                        sink.append(rec)
                        print(f"\n>>> [{rec['ts']}] [MARKER] {rec['marker_event']} <<<\n", flush=True)
                        if fp is not None:
                            fp.write(json.dumps(rec) + "\n")
                            fp.flush()
        except Exception:
            pass


async def cmd_scan(
    duration: int, marker_log: Path | None, out_file: Path | None, include_all: bool
) -> None:
    from bleak import BleakScanner

    records: list[dict[str, Any]] = []
    last_seen_epoch: dict[str, float] = {}
    known_onekey_addrs: set[str] = set()
    fp = out_file.open("a", encoding="utf-8") if out_file else None
    stop_ev = asyncio.Event()

    def cb(dev: Any, adv: Any) -> None:
        matched, reason = is_milwaukee_adv(adv.service_uuids, adv.manufacturer_data, include_all)
        if not matched and dev.address in known_onekey_addrs:
            matched, reason = True, "known_addr_followup"
        if not matched:
            return
        if reason != "all":
            known_onekey_addrs.add(dev.address)

        now = time.time()
        dt_prev = round(now - last_seen_epoch[dev.address], 3) if dev.address in last_seen_epoch else None
        last_seen_epoch[dev.address] = now

        mfg = {f"0x{k:04X}": v.hex() for k, v in adv.manufacturer_data.items()}
        svc_data = {k: v.hex() for k, v in adv.service_data.items()}

        rec = {
            "ts": _ts(),
            "utc": _iso_utc(),
            "epoch": round(now, 3),
            "dt_s": dt_prev,
            "event": "ble_adv",
            "match": reason,
            "address": "<REDACTED-LOCAL>",
            "rssi": adv.rssi,
            "tx_power": getattr(adv, "tx_power", None),
            "name": adv.local_name or dev.name or "",
            "uuids": sorted(adv.service_uuids),
            "mfg": mfg,
            "svc_data": svc_data,
        }
        records.append(rec)
        dt_str = f"dt={dt_prev:6.2f}s" if dt_prev is not None else "dt= FIRST "
        # Redact tag ID bytes when printing to console
        mfg_preview = {k: (v[:4] + "<REDACTED>" if len(v) > 4 else v) for k, v in mfg.items()}
        print(
            f"[{rec['ts']}] {dt_str} [{reason:15s}] RSSI={adv.rssi:4d} name={rec['name']!r} mfg={mfg_preview}",
            flush=True,
        )
        if fp is not None:
            fp.write(json.dumps(rec) + "\n")
            fp.flush()

    print(
        f"[{_ts()}] Scanning for Milwaukee ONE-KEY BLE ({duration}s): "
        "UUIDs=[a3e68a83-..., 0xFDF5], CompanyIDs=[0x0165, 0x6501]...",
        flush=True,
    )
    marker_task = asyncio.create_task(tail_external_markers(marker_log, stop_ev, records, fp))
    try:
        async with BleakScanner(detection_callback=cb):
            await asyncio.sleep(duration)
    finally:
        stop_ev.set()
        await marker_task
        if fp is not None:
            fp.close()
    print(f"[{_ts()}] Scan complete: {len(records)} events recorded.", flush=True)


async def cmd_gatt(
    wait_sec: int, address: str | None, out_file: Path | None, read_all: bool
) -> None:
    from bleak import BleakClient, BleakScanner

    target: Any = address
    if not target:
        found: asyncio.Future[Any] = asyncio.get_running_loop().create_future()

        def cb(dev: Any, adv: Any) -> None:
            ok, reason = is_milwaukee_adv(adv.service_uuids, adv.manufacturer_data, False)
            if ok and not found.done():
                print(f"[{_ts()}] Matched ONE-KEY target ({reason}) RSSI={adv.rssi}", flush=True)
                found.set_result(dev)

        print(f"[{_ts()}] Waiting up to {wait_sec}s for ONE-KEY advertisement...", flush=True)
        async with BleakScanner(detection_callback=cb):
            target = await asyncio.wait_for(found, timeout=wait_sec)

    t0 = time.time()
    report: dict[str, Any] = {"utc": _iso_utc(), "services": []}
    async with BleakClient(target, timeout=20.0) as client:
        report["connect_ms"] = round((time.time() - t0) * 1000, 1)
        report["mtu"] = client.mtu_size
        print(f"[{_ts()}] CONNECTED in {report['connect_ms']}ms | MTU={client.mtu_size}", flush=True)

        for svc in client.services:
            s_obj: dict[str, Any] = {
                "uuid": svc.uuid,
                "handle": f"0x{svc.handle:04x}",
                "description": svc.description,
                "characteristics": [],
            }
            print(f"\n[SERVICE] {svc.uuid} (0x{svc.handle:04x}) — {svc.description}")
            for ch in svc.characteristics:
                props = list(ch.properties)
                c_obj: dict[str, Any] = {
                    "uuid": ch.uuid,
                    "handle": f"0x{ch.handle:04x}",
                    "properties": props,
                    "description": ch.description,
                    "descriptors": [{"uuid": d.uuid, "handle": f"0x{d.handle:04x}"} for d in ch.descriptors],
                }
                should_read = "read" in props and (
                    read_all or ch.uuid.lower().startswith(SAFE_READ_UUID_PREFIXES)
                )
                val_note = ""
                if should_read:
                    try:
                        raw = bytes(await client.read_gatt_char(ch))
                        c_obj["read_len"] = len(raw)
                        c_obj["read_hex"] = raw.hex()
                        val_note = f" -> len={len(raw)}"
                    except Exception as err:
                        c_obj["read_error"] = repr(err)
                        val_note = f" -> read_err={err!r}"
                print(f"  [CHAR] {ch.uuid} (0x{ch.handle:04x}) props={props}{val_note}")
                s_obj["characteristics"].append(c_obj)
            report["services"].append(s_obj)

    if out_file is not None:
        out_file.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"\n[{_ts()}] Saved GATT report -> {out_file} (keep .local-* out of git!)", flush=True)


def cmd_check_iphone() -> None:
    """Verify iPhone usbmux + Apple Bluetooth PacketLogger service availability."""
    exe = _python_with_module("IOS_PYTHON", "pymobiledevice3")
    code = (
        "from pymobiledevice3.lockdown import create_using_usbmux\n"
        "ld = create_using_usbmux()\n"
        "print('iPhone connected via USB: iOS', ld.product_version)\n"
        "s = ld.start_lockdown_service('com.apple.bluetooth.BTPacketLogger')\n"
        "print('BTPacketLogger service: READY')\n"
        "s.close()\n"
    )
    subprocess.run([exe, "-c", code], check=True)


async def cmd_sniff_ios(
    duration: int, marker_log: Path | None, pklg_out: Path, adv_out: Path
) -> None:
    """Run iPhone USB BTPacketLogger (.pklg) concurrently with host passive BLE."""
    exe = _python_with_module("IOS_PYTHON", "pymobiledevice3")
    helper = (
        "import struct, sys, time\n"
        "from pymobiledevice3.lockdown import create_using_usbmux\n"
        "out, dur = sys.argv[1], float(sys.argv[2])\n"
        "deadline = time.time() + dur\n"
        "with open(out, 'wb') as fh:\n"
        "  while time.time() < deadline:\n"
        "    svc = None\n"
        "    try:\n"
        "      ld = create_using_usbmux()\n"
        "      svc = ld.start_lockdown_service('com.apple.bluetooth.BTPacketLogger')\n"
        "      sock = getattr(svc, 'service', svc).socket\n"
        "      sock.settimeout(1.0)\n"
        "      buf = bytearray()\n"
        "      while time.time() < deadline:\n"
        "        try:\n"
        "          c = sock.recv(65536)\n"
        "          if not c: break\n"
        "          buf.extend(c)\n"
        "          while len(buf) >= 2:\n"
        "            n = struct.unpack_from('<H', buf, 0)[0]\n"
        "            if n == 0 or len(buf) < 2 + n: break\n"
        "            fh.write(buf[2:2+n]); del buf[:2+n]\n"
        "          fh.flush()\n"
        "        except TimeoutError: pass\n"
        "    except Exception: time.sleep(1.0)\n"
        "    finally:\n"
        "      if svc: svc.close()\n"
    )
    proc = subprocess.Popen([exe, "-c", helper, str(pklg_out), str(duration)])
    print(f"[{_ts()}] Started iPhone USB BTPacketLogger -> {pklg_out} (PID {proc.pid})", flush=True)
    try:
        await cmd_scan(duration, marker_log, adv_out, include_all=False)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
    size = pklg_out.stat().st_size if pklg_out.exists() else 0
    print(f"[{_ts()}] Saved iPhone HCI/ATT capture ({size} B) -> {pklg_out}")


def cmd_parse_pklg(pklg_path: Path) -> None:
    """Summarize ATT/GATT transactions in a PacketLogger (.pklg) file with sensitive payloads redacted."""
    tshark = shutil.which("tshark") or "tshark"
    res = subprocess.run(
        [
            tshark, "-r", str(pklg_path), "-Y", "btatt",
            "-T", "fields", "-e", "frame.number", "-e", "frame.time_relative",
            "-e", "btatt.opcode", "-e", "btatt.handle", "-e", "btatt.uuid128", "-e", "btatt.value",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    lines = [x for x in res.stdout.splitlines() if x.strip()]
    print(f"Total btatt frames in {pklg_path.name}: {len(lines)}")
    for ln in lines[:200]:
        parts = (ln.split("\t") + [""] * 6)[:6]
        fnum, trel, op, hdl, u128, val = parts
        raw_hex = val.replace(":", "")
        # Redact payload tails >= 6 bytes (which may carry 6B MACs or 8B owner tokens)
        if len(raw_hex) >= 12:
            shown = f"{raw_hex[:6]}<REDACTED-{len(raw_hex)//2 - 3}B>"
        else:
            shown = raw_hex
        print(f"  #{fnum:6s} t={trel:9s} op={op:4s} hdl={hdl:6s} uuid={u128:36s} val={shown}")


def cmd_inspect_nfc(nfc_path: Path) -> None:
    """Parse a Flipper Zero .nfc dump and redact UID/serial tokens."""
    txt = nfc_path.read_text(encoding="utf-8", errors="replace")
    meta: dict[str, str] = {}
    pages: list[bytes] = []
    for line in txt.splitlines():
        if ":" in line and not line.startswith("#"):
            k, v = line.split(":", 1)
            k, v = k.strip(), v.strip()
            if k.startswith("Page ") or k.startswith("Block "):
                hex_bytes = bytes(int(tok, 16) for tok in v.split() if re.fullmatch(r"[0-9A-Fa-f]{2}", tok))
                pages.append(hex_bytes)
            elif k == "UID":
                toks = v.split()
                meta["UID"] = f"<REDACTED-{len(toks)}B-UID>"
            else:
                meta[k] = v

    print(f"=== Flipper NFC Summary ({nfc_path.name}) ===")
    for k in ("Filetype", "Version", "Device type", "UID", "ATQA", "SAK", "Data format version"):
        if k in meta:
            print(f"  {k:22s}: {meta[k]}")
    if pages:
        blob = b"".join(pages)
        print(f"  Total pages/blocks    : {len(pages)} ({len(blob)} bytes)")


def cmd_pull_flipper_nfc(target_name: str | None, save_to: Path) -> None:
    """Pull a .nfc dump from Flipper Zero over USB serial CLI and inspect it."""
    py_ser = _python_with_module("SERIAL_PYTHON", "serial")
    ports = sorted(glob.glob("/dev/cu.usbmodemflip_*") + glob.glob("/dev/ttyACM*"))
    if not ports:
        raise RuntimeError("No Flipper Zero USB serial port found.")
    helper = (
        "import re, serial, sys, time\n"
        "port, want, out_p = sys.argv[1], sys.argv[2], sys.argv[3]\n"
        "s = serial.Serial(port, 230400, timeout=1.5)\n"
        "s.reset_input_buffer()\n"
        "s.write(b'\\r\\nstorage list /ext/nfc\\r\\n')\n"
        "time.sleep(0.6)\n"
        "listing = s.read(16384).decode('utf-8', 'replace')\n"
        "files = re.findall(r'\\[F\\]\\s+([^\\s]+\\.nfc)', listing)\n"
        "if not files:\n"
        "    s.close(); raise SystemExit('No .nfc files found in /ext/nfc on Flipper')\n"
        "pick = files[-1] if want == 'newest' else (want if want.endswith('.nfc') else want + '.nfc')\n"
        "s.reset_input_buffer()\n"
        "s.write(f'storage read /ext/nfc/{pick}\\r\\n'.encode())\n"
        "time.sleep(0.7)\n"
        "raw = s.read(65536).decode('utf-8', 'replace')\n"
        "s.close()\n"
        "idx = raw.find('Filetype: Flipper NFC')\n"
        "if idx < 0: raise SystemExit('Failed reading NFC file from Flipper')\n"
        "body = raw[idx:].split('>:', 1)[0].strip() + '\\n'\n"
        "open(out_p, 'w', encoding='utf-8').write(body)\n"
        "print(f'Pulled /ext/nfc/{pick} ({len(body)} B) -> {out_p}')\n"
    )
    subprocess.run([py_ser, "-c", helper, ports[0], target_name or "newest", str(save_to)], check=True)
    cmd_inspect_nfc(save_to)


def cmd_flipper_nfc_auto(mode: str, save_to: Path) -> None:
    """Drive Flipper Zero's `[nfc]>:` CLI subshell over USB serial."""
    py_ser = _python_with_module("SERIAL_PYTHON", "serial")
    ports = sorted(glob.glob("/dev/cu.usbmodemflip_*") + glob.glob("/dev/ttyACM*"))
    if not ports:
        raise RuntimeError("No Flipper Zero USB serial port found.")
    helper = (
        "import re, serial, sys, time\n"
        "port, mode, out_p = sys.argv[1], sys.argv[2], sys.argv[3]\n"
        "s = serial.Serial(port, 230400, timeout=1.5)\n"
        "time.sleep(0.2); s.read(8192)\n"
        "s.write(b'nfc\\r\\n'); time.sleep(0.4); s.read(8192)\n"
        "log = []\n"
        "def run_step(label, cmd_bytes, hold_s, ctrl_c=True):\n"
        "    s.reset_input_buffer()\n"
        "    s.write(cmd_bytes)\n"
        "    time.sleep(hold_s)\n"
        "    if ctrl_c:\n"
        "        s.write(b'\\x03')\n"
        "        time.sleep(0.3)\n"
        "    txt = s.read(65536).decode('utf-8', 'replace')\n"
        "    log.append(f'=== {label} ===\\n{txt.strip()}\\n')\n"
        "    return txt\n"
        "if mode == 'field-only':\n"
        "    run_step('13.56 MHz Pure RF Field Wake (1.5s)', b'field\\r\\n', 1.5, True)\n"
        "else:\n"
        "    run_step('NFC Protocol Scanner', b'scanner\\r\\n', 2.0, True)\n"
        "    run_step('NFC Raw Dump', b'dump\\r\\n', 2.5, True)\n"
        "s.write(b'exit\\r\\n'); time.sleep(0.2); s.close()\n"
        "full = '\\n'.join(log)\n"
        "open(out_p, 'w', encoding='utf-8').write(full)\n"
        "clean = re.sub(r'(?:[0-9A-Fa-f]{2}\\s+){4,}[0-9A-Fa-f]{2}', '<HEX-REDACTED>', full)\n"
        "print(clean)\n"
    )
    subprocess.run([py_ser, "-c", helper, ports[0], mode, str(save_to)], check=True)


def cmd_hackrf_ble_check(sweeps: int) -> None:
    """Run an RX-only 2400-2485 MHz HackRF sweep (amp=0, antenna power -p 0 strictly off)."""
    exe = shutil.which("hackrf_sweep") or "hackrf_sweep"
    res = subprocess.run(
        [exe, "-a", "0", "-p", "0", "-l", "24", "-g", "24", "-f", "2400:2485", "-N", str(sweeps)],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        print("hackrf_sweep error:", res.stderr.strip())
        raise SystemExit(res.returncode)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("20")]
    print(f"HackRF One 2.4 GHz RX sweep OK: {len(lines)} sub-band FFT rows captured (amp=0, ant_pwr=0).")


def main() -> None:
    ap = argparse.ArgumentParser(description="Milwaukee ONE-KEY BLE + NFC + iOS PacketLogger bench probe")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan")
    p_scan.add_argument("--duration", type=int, default=180)
    p_scan.add_argument("--marker-log", dest="marker_log", type=Path, default=None)
    p_scan.add_argument("--out", type=Path, default=Path(".local-onekey-scan.jsonl"))
    p_scan.add_argument("--all", action="store_true")

    p_gatt = sub.add_parser("gatt")
    p_gatt.add_argument("--wait", type=int, default=90)
    p_gatt.add_argument("--address", type=str, default=None)
    p_gatt.add_argument("--out", type=Path, default=Path(".local-onekey-gatt.json"))
    p_gatt.add_argument("--read-all", action="store_true")

    sub.add_parser("check-iphone")

    p_ios = sub.add_parser("sniff-ios")
    p_ios.add_argument("--duration", type=int, default=300)
    p_ios.add_argument("--marker-log", dest="marker_log", type=Path, default=None)
    p_ios.add_argument("--pklg", type=Path, default=Path(".local-onekey-ios.pklg"))
    p_ios.add_argument("--adv-out", type=Path, default=Path(".local-onekey-ios-advs.jsonl"))

    p_parse = sub.add_parser("parse-pklg")
    p_parse.add_argument("pklg", type=Path)

    p_nfc = sub.add_parser("inspect-nfc")
    p_nfc.add_argument("nfc_file", type=Path)

    p_pull = sub.add_parser("pull-flipper-nfc")
    p_pull.add_argument("--name", type=str, default="newest")
    p_pull.add_argument("--out", type=Path, default=Path(".local-flipper-pulled.nfc"))

    p_fauto = sub.add_parser("flipper-nfc-auto")
    p_fauto.add_argument("--mode", choices=["full", "field-only"], default="full")
    p_fauto.add_argument("--out", type=Path, default=Path(".local-flipper-cli-nfc.txt"))

    p_hrf = sub.add_parser("hackrf-ble-check")
    p_hrf.add_argument("--sweeps", type=int, default=4)

    args = ap.parse_args()
    if args.cmd == "scan":
        asyncio.run(cmd_scan(args.duration, args.marker_log, args.out, args.all))
    elif args.cmd == "gatt":
        asyncio.run(cmd_gatt(args.wait, args.address, args.out, args.read_all))
    elif args.cmd == "check-iphone":
        cmd_check_iphone()
    elif args.cmd == "sniff-ios":
        asyncio.run(cmd_sniff_ios(args.duration, args.marker_log, args.pklg, args.adv_out))
    elif args.cmd == "parse-pklg":
        cmd_parse_pklg(args.pklg)
    elif args.cmd == "inspect-nfc":
        cmd_inspect_nfc(args.nfc_file)
    elif args.cmd == "pull-flipper-nfc":
        cmd_pull_flipper_nfc(args.name, args.out)
    elif args.cmd == "flipper-nfc-auto":
        cmd_flipper_nfc_auto(args.mode, args.out)
    elif args.cmd == "hackrf-ble-check":
        cmd_hackrf_ble_check(args.sweeps)


if __name__ == "__main__":
    main()
