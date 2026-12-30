# EnergyRock 314Ah BMS over Bluetooth

**What is actually inside the EnergyRock 12V 314Ah battery, how to talk to it,
and working tools to do it.**

By Ryan Mitchell. MIT license. Built from live captures against a real pack
in December 2026.

## The short version

The EnergyRock 314Ah (metal case) contains a **JBD BMS** that speaks the
standard JBD UART protocol over Bluetooth LE. It advertises as:

```
DP04S007L4S200ABUS
```

on the vendor service `0000ff00` — `ff01` notify, `ff02` write. Send it the
classic JBD status requests and it answers in ~25 ms with pack voltage,
current, state of charge, per-cell voltages, temperature, protection state,
and more.

Nobody had published this. The two existing Home Assistant integrations for
this battery family do not work on this pack, for different reasons:

- **ha-ecoworthy-battery** targets a different BMS: packs that advertise as
  `ECO-WORTHY 0B_xxxx` / `02_xxxx` and speak a custom protocol on service
  `fff0` (frames `0xA1`/`0xA2`). This pack is not that BMS.
- **BMS_BLE-HA** (the generic Bluetooth BMS integration) creates all ten
  entities for this pack, but every read times out and the entities stay
  unavailable — idle, under load, repeatedly. A direct scripted probe to the
  same pack answers instantly, so the failure is in the integration's
  connection handling, not the battery and not the protocol. One observed
  contributor: this BMS allows **one BLE connection at a time**, and a
  retrying client tears the connection state down for everyone (we captured
  exactly that collision).

If you own this battery and your integrations show nothing, the battery is
fine. It was never asked the right way.

## Identify your pack

A Bluetooth scan should show a device named `DP04S007L4S200ABUS` advertising
these services:

- `00001800` Generic Access
- `00001801` Generic Attribute
- `0000180a` Device Information
- `0000ff00` — the JBD UART pair: `ff01` (read + notify, handle 16),
  `ff02` (write-without-response, handle 20)
- `00010203-0405-0607-0809-0a0b0c0d1912` (unknown vendor service, unused here)

## Protocol

Frames follow the standard JBD layout:

```
Request:  DD A5 <cmd> 00 <checksum> 77
Response: DD <cmd> <status> <len> <payload...> <checksum> 77
```

Checksum is the two's complement of the sum of the command/length and
payload bytes. Responses can arrive split across several notifications
(MTU 23 on our adapter) — reassemble before parsing.

Read-only requests used here:

| Cmd    | Meaning       |
| ------ | ------------- |
| `0x03` | Basic info    |
| `0x04` | Cell voltages |
| `0x05` | Device name   |

A read of the settings block (`0x11`) is being decoded and will be added
when it is verified. **This project is read-only by design.** Nothing here
writes BMS settings, and that is deliberate: the protection thresholds are
the pack's safety envelope.

### Basic info (`0x03`) — fields in order

Verified against a calibrated shunt and the pack's own cell frame:

| Field             | Units / notes                                  |
| ----------------- | ---------------------------------------------- |
| Total voltage     | 10 mV units                                    |
| Current           | signed, 10 mA units; positive = charging       |
| Residual capacity | 10 mAh units                                   |
| Nominal capacity  | 10 mAh units                                   |
| Cycle count       |                                                |
| Production date   | JBD packed format                              |
| Balance flags     | 2 × 2 bytes (cells 1–16, 17–32)                |
| Protection flags  | 2 bytes; 0 = no protection active              |
| Cell count        | 4 on this pack                                 |
| NTC count         | 1 on this pack                                 |
| NTC temperatures  | 2 bytes each, 0.1 K units, offset −273.1 °C    |

This firmware carries a few bytes between the protection flags and the
cell count that are not fully mapped yet (`66 64 03` in the sample), and
the frame tail repeats the two capacity values. The complete frame is in
[`examples/sample-sweep.log`](examples/sample-sweep.log) — mapping help is
welcome.

### Cell voltages (`0x04`)

One big-endian millivolt value per cell, in cell order.

### Worked example (from the sample capture)

```
Pack voltage     14.25 V
Current          +1.44 A (a trickle charge was flowing)
Residual         314.00 Ah of 314.00 Ah nominal — 100%
Cycles           0
Protection       none active
Cells            3565 / 3562 / 3565 / 3567 mV  (5 mV spread)
Temperature      9.1 °C (single sensor, in the battery box)
```

## The probe tool

[`tools/bms_sweep.py`](tools/bms_sweep.py) is the exact tool that produced
the captures: scan, connect, enumerate, subscribe on `ff00`, send the
requests from a JSON list, log everything with timestamps. New requests are
a JSON edit and a re-run.

```
pip install bleak
python3 tools/bms_sweep.py tools/bms_requests.json my-capture.log
```

Needs Python 3 and a Bluetooth adapter in range of the battery.
**Close the vendor phone app and disable any other BMS integration first** —
the pack accepts one connection at a time, and sharing it corrupts reads
for both clients.

## Roadmap

- [x] Protocol identification and read-only probe
- [ ] Settings block (`0x11`) decode — in progress
- [ ] Always-on reader: polls the pack and publishes to Home Assistant
      over MQTT (in development)
- [ ] Native Home Assistant integration, installable via HACS

## Reports welcome

Tested on one pack (the 314Ah above) as shipped in December 2026. If you
have this battery — or a sibling capacity with the same BMS — a sweep
capture in an issue helps confirm how far this generalizes. Please scrub
your battery's Bluetooth address from captures before posting, the way
`examples/sample-sweep.log` does.

## License

MIT — see [LICENSE](LICENSE).
