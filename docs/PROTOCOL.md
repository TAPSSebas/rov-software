# Protocols

## 1. Surface → ROV: UDP pilot commands

### Status: PROVISIONAL

The existing surface controller script has not been inspected yet. The real
format will be added as its own decoder **without changing the surface
script**. Until then the Pi accepts `json_v0`, used by `tools/udp_test_sender.py`.

### `json_v0`

* One UTF-8 JSON object per datagram, max `udp.max_packet_bytes` (2048).
* Numbers are axis values in −1.05 … 1.05 (clamped to ±1). Booleans are buttons.
* Optional `seq` (non-negative int, increasing). Older packets are dropped; a big
  jump backwards (>1000) is treated as a sender restart.
* Field names are free. `config/default.yaml → input.axes` maps them to motion
  axes. The default uses pygame indices:

```json
{"seq": 812, "axis_0": 0.00, "axis_1": -0.50, "axis_3": 0.20, "button_0": false}
```

| Default mapping | Field | Invert | Meaning |
|---|---|---|---|
| surge | `axis_1` | yes | left stick Y: up = forward |
| yaw | `axis_0` | no | left stick X: right = turn right |
| heave | `axis_3` | yes | right stick Y: up = ascend |

**Sign convention used everywhere on the Pi:** surge + = forward, yaw + = turn
right (heading increases), heave + = up (depth decreases).

### Timing
The sender should transmit at a steady 20–50 Hz **even when sticks don't move**.
The Pi treats silence longer than `motors.timeout_s` (0.5 s) as link loss.

### Adding the real format
1. Copy the existing script to `surface/legacy/`.
2. Add `@register("legacy_v1")` in `rov/comms/protocol.py` that parses its bytes
   into named fields. Reject anything malformed with `DecodeError`.
3. Add unit tests with real captured packets.
4. Set `udp.protocol: legacy_v1` and the field names in `input.axes`.

## 2. Sensor boards → Pi: serial lines (PROPOSAL, not implemented)

No parser exists yet. If you are free to write the Arduino/ESP32 firmware, this
format is recommended because it is human-readable, self-describing and easy to validate:

```
$<board>,<seq>,<key>=<value>,<key>=<value>*<checksum>\n
$ARD1,1532,pressure=104510.2,water_temp=13.94*5A
```

* `$` start marker, `*XX` = XOR of all bytes between `$` and `*` in hex (NMEA style)
* keys are the channel names from `sensors.channels`
* a value of `nan` means "sensor present but read failed" (shown as INVALID)
* boards send at a fixed rate (e.g. 10–20 Hz) and a heartbeat even with no data
* 115200 baud, ASCII only

This is only a proposal. The parser is written once the format is agreed.
