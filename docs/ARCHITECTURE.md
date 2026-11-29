# Technical architecture

## 1. Goals that drive the design

1. **Safety first.** Motors must stop on any loss of control, and nothing outside the
   motor controller can set thruster values.
2. **Independence.** Camera, sensors, web and stabilization can fail without
   affecting motor control. Motor control never depends on a browser.
3. **Expandability.** New sensors, ESC backends, UDP formats and control modes
   are *added* (new class plus a config entry). The existing structure stays as it is.
4. **Testability.** Every module runs on a Windows PC in simulation mode, and
   the logic is plain Python that unit tests can drive with a fake clock.

## 2. Process and thread model

One Python process (`python -m rov`) with one thread per module:

| Thread | Rate | Owner | Purpose |
|---|---|---|---|
| `motors` | 50 Hz | `rov/motors/controller.py` | Safety state machine, mixing, slew, writes outputs |
| `udp` | event | `rov/comms/udp_receiver.py` | Receives + validates pilot packets |
| `sensors` | 20 Hz | `rov/sensors/manager.py` | Polls providers, validates, derives depth/SoC |
| `serial-*` | event | `rov/sensors/serial_provider.py` | One per Arduino/ESP32 link |
| `stabilization` | 20 Hz | `rov/stabilization/stabilizer.py` | Depth/heading PID (simulation only) |
| `sim_vehicle` | 100 Hz | `rov/simulation/vehicle.py` | Physics model (simulation only) |
| `camera` | camera fps | `rov/camera/source.py` | Capture + JPEG encode |
| main (asyncio) | — | `rov/web/server.py` | FastAPI/uvicorn: pages, REST, WebSocket, MJPEG |

**Why threads in one process, not separate processes?** It is simpler to deploy
and debug, and a Pi 4 has enough headroom for it. The modules only talk through
small interfaces (below), so if isolation is ever needed (for example the motor
controller as its own systemd service), that module can be moved out without
rewriting the others. The control loop runs in its own thread, so a busy or
blocked asyncio web loop cannot delay it. OpenCV and socket I/O release the GIL.

## 3. Module map

```
rov/
├── __main__.py          entry point, CLI flags
├── app.py               composition root: builds + wires all modules, start/stop order
├── config.py            YAML loading, deep merge, pydantic validation
├── logging_setup.py
├── core/
│   ├── state.py         StateStore: thread-safe latest-value telemetry store
│   ├── service.py       Service base class: own thread, fixed-rate loop, error isolation
│   └── history.py       ring buffer for dashboard graphs
├── comms/
│   ├── protocol.py      pluggable UDP packet decoders (json_v0 = provisional)
│   └── udp_receiver.py  socket thread, validation, source filter, stats
├── motors/
│   ├── input_mapping.py decoded fields -> surge/yaw/heave (deadzone, expo, invert)
│   ├── mixer.py         axes -> thrusters (gains, normalisation, limits, invert)
│   ├── outputs.py       MotorOutput interface; SimulatedMotorOutput only
│   └── controller.py    safety state machine + slew + arming + e-stop
├── sensors/
│   ├── base.py          Sample / Reading / Status / SensorProvider interface
│   ├── manager.py       validation, staleness, derived values, publishing
│   ├── derived.py       depth from pressure, SoC from voltage
│   └── serial_provider.py  generic USB/UART transport + parser registry
├── stabilization/
│   ├── pid.py           PID with anti-windup, derivative filter, angle wrap
│   ├── filters.py       EMA (angle-aware)
│   └── stabilizer.py    depth/heading hold, failsafe, pilot override
├── camera/source.py     OpenCvCamera (UVC), SimulatedCamera (test pattern)
├── simulation/vehicle.py  SimVehicle physics + SimulatedSensorProvider
└── web/
    ├── server.py        FastAPI app (pages, REST, WS, MJPEG)
    ├── warnings.py      operator warnings derived from state
    └── static/          index.html (HUD), sensors.html, css/, js/
```

## 4. Communication between modules

```mermaid
flowchart LR
  subgraph Surface PC
    PS4[PS4 controller] --> PY[pygame script]
  end
  PY -- UDP json/legacy --> UDP

  subgraph Raspberry Pi - python -m rov
    UDP[UdpReceiver] -- latest packet + time --> MC[MotorController]
    MC -- normalised values --> OUT[MotorOutput<br/>simulated only]
    OUT -. last_written .-> SIM[SimVehicle]
    SIM --> SP[SimulatedSensorProvider]
    SER[SerialProvider<br/>Arduino / ESP32] --> SM[SensorManager]
    SP --> SM
    SM -- validated Readings --> ST[Stabilizer]
    MC -- pilot axes, ACTIVE? --> ST
    ST -- corrections + time --> MC
    CAM[Camera thread] -- latest JPEG --> WEB
    UDP & MC & SM & ST & CAM -- publish --> STORE[(StateStore)]
    STORE -- snapshot --> WEB[FastAPI]
    WEB -- estop / disarm / arm(sim) / hold --> MC
    WEB -- engage/disengage (sim) --> ST
  end

  WEB -- WebSocket 10 Hz JSON --> HUD[HUD page]
  WEB -- WebSocket --> DASH[Sensor page]
  WEB -- MJPEG HTTP --> HUD
```

### Interfaces in detail

| From → To | Mechanism | Content | Failure behaviour |
|---|---|---|---|
| Surface PC → `UdpReceiver` | UDP datagram, port `udp.port` | Decoded by `udp.protocol` into `{field: float/bool}` + optional `seq` | Bad / oversized / foreign / out-of-order packets dropped and counted |
| `UdpReceiver` → `MotorController` | `latest()` → `(packet, monotonic_time)` (pull, lock-protected) | Last valid packet | Controller checks age itself. Older than `timeout_s` means LINK_LOST |
| `MotorController` → `MotorOutput` | `write({thruster: -1..1})` every cycle | Final values | Backend must be idempotent. `stop()` = neutral |
| `MotorOutput` → `SimVehicle` | `last_written()` | What the "ESCs" got | Simulator refuses a physical output |
| Providers → `SensorManager` | `poll()` → `[Sample(channel, value, ts)]` (non-blocking) | Raw samples | Exceptions isolated per provider. Unknown channels ignored |
| `SensorManager` → `Stabilizer` | `reading(channel)` → `Reading` | value + status + timestamp + source + simulated | Only `status == ok` may be used (`Reading.usable`) |
| `MotorController` → `Stabilizer` | `pilot_axes()`, `state == ACTIVE` callable | Stick input for override detection | — |
| `Stabilizer` → `MotorController` | `corrections()` → `(axes, monotonic_time)` or `None` | Additive surge/yaw/heave correction | Ignored if older than 0.5 s, if `None`, or if the output is physical |
| Every module → `StateStore` | `publish(topic, dict)` | JSON-serialisable status | Readers get deep copies, so no shared mutation |
| `StateStore` → web | `snapshot()` | Everything | Web is read-only on telemetry |
| Web → `MotorController` | Method calls: `emergency_stop`, `release_estop`, `disarm`, `request_arm` | Commands only, **no thrust values** | `arm` refused when the output is physical |
| Web → browser | WebSocket `/ws`, JSON at `web.telemetry_hz` | Full snapshot + warnings | Browser auto-reconnects. E-stop falls back to REST |
| Browser → Web | WebSocket `{"id", "cmd", "args"}` or `POST /api/command/{cmd}` | Safety/mode commands | Unknown commands → error ack |
| Camera → Web | Condition variable, latest JPEG only | Frames | Slow clients skip frames and never block capture |

### WebSocket telemetry message (abridged)

```json
{
  "type": "telemetry", "server_time": 1795972399.1,
  "system":  {"simulation": true, "motor_backend": "simulated", "motor_physical": false, ...},
  "motors":  {"state": "ACTIVE", "armed": true, "estop": false, "link_ok": true,
              "pilot": {...}, "corrections": {...}, "target": {...}, "output": {"left": 0.12, ...},
              "events": [{"t": ..., "text": "armed by controller"}]},
  "sensors": {"readings": {"depth": {"value": 2.01, "unit": "m", "status": "ok",
              "timestamp": ..., "age_s": 0.04, "source": "simulator", "simulated": true, "error": null}, ...},
              "providers": [...], "surface_pressure": 101325.0},
  "stabilization": {"apply_allowed": true, "holds": {"depth": {...}, "heading": {...}}},
  "udp":     {"packet_rate_hz": 30, "last_packet_age_s": 0.01, "packets_bad": 0, ...},
  "camera":  {"connected": true, "simulated": true, "fps": 15, "recording": false, ...},
  "warnings": [{"level": "critical", "code": "link_lost", "text": "CONTROLLER LINK LOST - failsafe active"}]
}
```

## 5. Safety design

### Motor state machine (priority order)

```
            emergency_stop() from anywhere
   ┌──────────────────────────────────────────────┐
   ▼                                              │
 ESTOP ──release_estop()──► DISARMED ──arm (link OK + neutral sticks)──► ACTIVE
 (outputs 0 at once,         (outputs 0)                                   │  ▲
  latched)                        ▲                                        │  │ packet within timeout
                                  └──────────── disarm() ──────────────────┤  │
                                                                     no packet for timeout_s
                                                                           ▼  │
                                                                       LINK_LOST
                                                                (failsafe target, slewed)
```

| Requirement | Where it is enforced |
|---|---|
| UDP loss → safe state | `MotorController.step`: link age > `motors.timeout_s` → `LINK_LOST` → `failsafe.mode` target |
| E-stop overrides everything | `emergency_stop()` writes zeros **immediately** (not next cycle), latches, disarms. Re-checked after every cycle's computation |
| Safe start-up | Outputs initialised to neutral; state starts `DISARMED`; arming needs link + neutral sticks |
| Safe shutdown | `Rov.stop()` stops the motor controller **last**; `on_stop()` writes neutral |
| No accidental physical motors | `create_output()` only knows `simulated`; any other name refuses to start |
| Invalid sensor data never used for control | `Reading.usable` (status `ok` only); stabilizer auto-disengages a hold on non-OK data |
| Automatic control never on real motors (this phase) | Three gates: `apply_allowed` needs simulation mode; `corrections()` returns `None` otherwise; controller ignores corrections for physical outputs |
| Camera failure does not affect motors | Camera has its own thread and no reference to motor code |
| Web disconnect does not affect motors | Web only reads the store and can only send safety commands. Motors don't know the web exists |
| One module crashing | `Service._run` catches and logs exceptions per cycle; providers isolated per poll |

## 6. Configuration

* `config/default.yaml`: committed, safe defaults (simulation on, limits at 80 %).
* `config/local.yaml`: git-ignored, per machine (Pi or PC). Deep-merged on top.
* `--config FILE` or `ROV_CONFIG`: extra overlay (for example a pool-test profile).
* Validation by pydantic with `extra="forbid"`: a typo in a key stops start-up with
  a clear error, so a setting is never silently ignored.

## 7. Extension points

| To add | Do this |
|---|---|
| Real ESC output | New `MotorOutput` subclass in `motors/outputs.py`, register in `create_output()`. Must set `is_physical = True` and implement the ESC arming/neutral sequence |
| The existing controller's UDP format | New `@register("name")` decoder in `comms/protocol.py`, set `udp.protocol`, map field names in `input.axes` |
| Arduino/ESP32 sensor board | Write a parser (`@register_parser`) for its line format, add a `sensors.providers` entry |
| I2C sensor directly on the Pi | New `SensorProvider` subclass + a provider `type` in `app._build_providers` |
| New channel (e.g. `humidity`) | Add it to `sensors.channels` with unit/range/stale time; the dashboard picks it up via `/api/config` (card list currently fixed in `sensors.js`) |
| Recording | Extend `CameraSource` with a writer; the status fields `recording` / `recording_supported` already exist |
