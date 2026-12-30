#!/usr/bin/env python3
"""Self-contained unattended BLE sweep of the EnergyRock BMS
(DP04S007L4S200ABUS). One run does everything: scan (with
advertisement data), connect, enumerate services/characteristics,
subscribe on the ff00 UART pair, send the read-only JBD requests from
the input file, listen after each, disconnect cleanly.

Requests input: a JSON file — a list of {"name": ..., "cmd": "03"}
(command byte, frame built automatically) or {"name": ..., "raw":
"DDA5..."} (full frame hex). Usage:
    python3 bms_sweep.py [requests.json] [capture.log]

Every line is appended to the capture file as it happens, so even a
crashed run leaves its capture behind. READ-ONLY: status requests
only, nothing that writes BMS settings. Needs Python 3, bleak, and a
Bluetooth adapter in range of the battery."""
import asyncio
import datetime
import json
import sys

from bleak import BleakClient, BleakScanner

TARGET_NAME = "DP04S007L4S200ABUS"
# Optional: pin your own battery's Bluetooth address here to skip the
# name match. Leave empty to find the pack by its advertised name.
TARGET_ADDR = ""
REQUESTS_PATH = sys.argv[1] if len(sys.argv) > 1 else "/tmp/bms_requests.json"
CAPTURE_PATH = sys.argv[2] if len(sys.argv) > 2 else \
    "bms-sweep.log"
LISTEN_SECONDS = 4.0

capture = open(CAPTURE_PATH, "a", buffering=1)
notifications = []


def log(msg):
    ts = datetime.datetime.now().isoformat(timespec="milliseconds")
    line = f"{ts} {msg}"
    capture.write(line + "\n")
    print(line, flush=True)


def build_frame(cmd_hex):
    cmd = int(cmd_hex, 16)
    checksum = (0x10000 - (cmd + 0x00)) & 0xFFFF
    return bytes([0xDD, 0xA5, cmd, 0x00,
                  (checksum >> 8) & 0xFF, checksum & 0xFF, 0x77])


def on_notify(_sender, data: bytearray):
    notifications.append(bytes(data))
    log(f"NOTIFY {len(data)} bytes: {bytes(data).hex(' ')}")


async def main():
    with open(REQUESTS_PATH) as f:
        requests_in = json.load(f)
    frames = []
    for item in requests_in:
        if "raw" in item:
            frames.append((item["name"], bytes.fromhex(item["raw"])))
        else:
            frames.append((item["name"], build_frame(item["cmd"])))
    log(f"SWEEP START requests={[n for n, _ in frames]}")

    log("SCAN begin (10s)")
    found = await BleakScanner.discover(timeout=10.0, return_adv=True)
    target = None
    for addr, (dev, adv) in found.items():
        if dev.name == TARGET_NAME or \
                (TARGET_ADDR and addr.upper() == TARGET_ADDR):
            target = dev
            mfr = {k: bytes(v).hex(" ")
                   for k, v in (adv.manufacturer_data or {}).items()}
            log(f"ADV name={dev.name} addr={addr} rssi={adv.rssi} "
                f"uuids={adv.service_uuids} mfr={mfr} "
                f"local_name={adv.local_name}")
    if target is None:
        log("SCAN target NOT found — sweep ends")
        return
    log("SCAN done, target found")

    async with BleakClient(target, timeout=30.0) as client:
        log(f"CONNECTED mtu={client.mtu_size}")
        notify_char = None
        write_char = None
        for service in client.services:
            log(f"SERVICE {service.uuid} ({service.description})")
            for ch in service.characteristics:
                log(f"  CHAR {ch.uuid} handle={ch.handle} "
                    f"props={','.join(ch.properties)}")
                if service.uuid.lower().startswith("0000ff00"):
                    if "notify" in ch.properties or \
                            "indicate" in ch.properties:
                        notify_char = ch
                    if "write" in ch.properties or \
                            "write-without-response" in ch.properties:
                        write_char = ch
        if notify_char is None or write_char is None:
            log(f"ABORT ff00 pair not found: notify={notify_char} "
                f"write={write_char}")
            return
        log(f"USING notify={notify_char.uuid} write={write_char.uuid}")
        await client.start_notify(notify_char, on_notify)
        log("NOTIFY SUBSCRIBED")
        await asyncio.sleep(2)
        for name, frame in frames:
            before = len(notifications)
            log(f"SEND {name}: {frame.hex(' ')}")
            try:
                await client.write_gatt_char(write_char, frame,
                                             response=False)
            except Exception as e:  # noqa: BLE001
                log(f"WRITE ERROR ({name}): {e}")
            await asyncio.sleep(LISTEN_SECONDS)
            got = notifications[before:]
            log(f"RESULT {name}: {len(got)} notification(s), "
                f"{sum(len(g) for g in got)} bytes total")
        await client.stop_notify(notify_char)
        log(f"SWEEP END total_notifications={len(notifications)}")


asyncio.run(main())
