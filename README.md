# ROV control software

On-board software for a custom underwater ROV built on a **Raspberry Pi 4**:
UDP pilot link, motor control with safety state machine, modular sensor system,
PID stabilization framework, USB camera streaming, and a tactical web interface
(pilot HUD + sensor dashboard). Everything runs in a **simulation mode** on a
normal PC, so you can develop and test without hardware.

### ▶ [Try the live demo in your browser](https://tapssebas.github.io/rov-software/)

The demo is the real web interface (pilot HUD + sensor dashboard) running on a
simulated ROV **entirely in your browser**: no installation, nothing is
connected. Try ARM, E-STOP (Space), depth/heading hold, fullscreen (F), and
the sensor page. There is no camera, so you get the ASCII aquarium: move the
mouse and click to feed the fish.

> **Status: phase 0 (foundation + simulation).** Physical motor output is
> deliberately **not implemented**. See [docs/ROADMAP.md](docs/ROADMAP.md).

## Quick start (Windows)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m rov --simulate
```

* Pilot HUD: <http://localhost:8000>
* Sensor dashboard: <http://localhost:8000/sensors>

Fake pilot input (second terminal):

```powershell
.\.venv\Scripts\python.exe tools/udp_test_sender.py
```

Press **ARM** on the HUD within the first 6 s (sticks neutral). **Space** = E-STOP.
Stop the sender to see the link-loss failsafe.

Tests: `.\.venv\Scripts\python.exe -m pytest`

Raspberry Pi installation: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## What's in it

| Module | Path | Status |
|---|---|---|
| Config (YAML + validation) | `config/`, `rov/config.py` | ✅ |
| UDP receiver, pluggable decoder | `rov/comms/` | ✅ provisional `json_v0` format |
| Motor control: mapping, deadzone, expo, mixer, limits, slew, arm, E-STOP, timeout | `rov/motors/` | ✅ simulated output only |
| Sensors: interface, validation, stale detection, depth, SoC, serial transport | `rov/sensors/` | ✅ no real sensor parsers yet |
| Stabilization: PID, anti-windup, filters, depth + heading hold | `rov/stabilization/` | ✅ simulation only |
| Camera: UVC via OpenCV, reconnect, MJPEG | `rov/camera/` | ✅ |
| Web backend: FastAPI, WebSocket, REST, MJPEG | `rov/web/server.py` | ✅ |
| Pilot HUD + sensor dashboard | `rov/web/static/` | ✅ |
| Vehicle simulator | `rov/simulation/` | ✅ |

## Documentation

* [CLAUDE.md](CLAUDE.md): permanent project rules (safety!)
* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): modules, threads, communication, safety design
* [docs/CONTROL_AUTHORITY.md](docs/CONTROL_AUTHORITY.md): what 3 thrusters can and cannot control
* [docs/PROTOCOL.md](docs/PROTOCOL.md): UDP and serial formats
* [docs/HARDWARE_QUESTIONS.md](docs/HARDWARE_QUESTIONS.md): open hardware questions
* [docs/ROADMAP.md](docs/ROADMAP.md): phases
* [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md): install, run, deploy, test strategy

## Safety summary

* Starts **disarmed**; arming needs a controller link and neutral sticks.
* No UDP packet for 0.5 s → `LINK_LOST` → thrusters ramp to neutral (configurable).
* E-STOP (HUD button, Space key, controller button) → outputs 0 immediately, latched.
* The website cannot set thrust. Camera, browser or sensor failures do not affect motor control.
* Invalid or stale sensor data is never used by stabilization.
