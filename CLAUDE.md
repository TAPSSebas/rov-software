# CLAUDE.md: permanent project instructions

Software for a custom underwater ROV: Raspberry Pi 4 (Raspberry Pi OS Bookworm,
Python 3.11) with a USB UVC camera, three brushless thrusters (left, right,
vertical) on ESCs, Arduino Uno + ESP32 sensor boards, controlled from a surface
PC (PS4 controller → pygame → UDP). Developed on Windows with VS Code.

Read `docs/ARCHITECTURE.md` before changing structure.

## Safety rules (never break these)

1. **Never activate physical motors automatically.** `motors/outputs.py:create_output`
   only knows `simulated`. Adding a physical backend is a separate, explicit,
   user-approved task (roadmap phase 4) with a bench test **without propellers**.
2. **Never assume hardware details**: GPIO pins, ESC protocol, PWM ranges, sensor
   models, serial formats, UDP packet format. If they are missing, ask the user and
   add the question to `docs/HARDWARE_QUESTIONS.md`.
3. **Automatic control (stabilization) is simulation-only** until the user
   approves phase 5. Keep all three gates: `apply_allowed`, `corrections() -> None`,
   and the controller ignoring corrections for physical outputs.
4. **The website must never set thruster values.** Web → motors is limited to
   `estop`, `estop_release`, `disarm`, and `arm` (simulated output only).
5. E-STOP overrides everything, is immediate (not next cycle) and latched.
   Releasing it leaves the vehicle DISARMED.
6. Loss of UDP for `motors.timeout_s` → `LINK_LOST` → configured failsafe.
7. Only sensor readings with `status == "ok"` (`Reading.usable`) may feed control.
8. Unavailable sensors are shown as unavailable. **Never fake real-looking data**;
   simulated data is always flagged `simulated: true` and labelled SIM in the UI.
9. Safe defaults: `system.simulation: true` in `config/default.yaml`.

## Working rules

* Inspect existing code before changing it; never overwrite working code
  without understanding it.
* Explain and ask for approval before **major architectural changes**.
* Work in small steps; each step ends with passing tests (`python -m pytest`).
* Keep modules independent: they communicate only via the interfaces listed in
  `docs/ARCHITECTURE.md` §4 and the `StateStore`.
* All tunables go in `config/default.yaml` + the pydantic model in `rov/config.py`
  (unknown keys are rejected, so update both).
* Python 3.11 compatible. Frontend is plain HTML/CSS/JS with **no CDN or external
  assets** (the ROV network may be offline).
* Update `docs/` (architecture, roadmap, hardware questions) when you change behaviour.
* The existing surface controller script has **not** been found yet. When it
  appears, preserve its protocol: write a decoder for it, don't change it.

## Commands

```powershell
.\.venv\Scripts\python.exe -m rov --simulate        # run (http://localhost:8000)
.\.venv\Scripts\python.exe tools/udp_test_sender.py # fake pilot input
.\.venv\Scripts\python.exe -m pytest                # tests
```

## Conventions

* Motor values normalised −1..1. surge + forward, yaw + turn right, heave + up.
* Units in names: `timeout_s`, `stale_s`; SI units (Pa, m, V, A, °C, °).
* Each module = one class with its own thread (`core/service.py`), publishing a
  JSON-serialisable dict to the `StateStore` under its topic name.
