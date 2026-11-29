# Development, testing and deployment

## 1. Windows development PC

Requirements: Python 3.11+ (3.11 matches the Pi), Git, VS Code.

```powershell
cd C:\Users\thoma\Documents\ROV\Code
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
```

Run in simulation mode (the default):

```powershell
python -m rov --simulate
```

Open <http://localhost:8000> (HUD) and <http://localhost:8000/sensors>.

Give the simulated ROV pilot input from a second terminal:

```powershell
python tools/udp_test_sender.py              # scripted demo (neutral for the first 6 s)
python tools/udp_test_sender.py --pattern neutral
python tools/udp_test_sender.py --pygame     # real PS4 pad (pip install pygame)
```

Click **ARM** on the HUD during the neutral phase (simulated motors only). Stop
the sender with Ctrl+C to watch the link-loss failsafe.

Run the tests:

```powershell
python -m pytest
```

If PowerShell blocks `Activate.ps1`, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or call
`.\.venv\Scripts\python.exe` directly.

## 2. Raspberry Pi 4 (Raspberry Pi OS Bookworm, 64-bit recommended)

```bash
sudo apt update
sudo apt install -y git python3-venv python3-opencv v4l-utils
sudo usermod -aG dialout,video $USER      # serial ports + camera; log out/in after

git clone <your-repo-url> ~/rov
cd ~/rov
# --system-site-packages lets the venv use apt's OpenCV (no long pip build)
python3 -m venv --system-site-packages .venv
.venv/bin/pip install fastapi "uvicorn[standard]" pydantic pyyaml pyserial pytest httpx
.venv/bin/python -m pytest
```

Create `config/local.yaml` (see `config/local.yaml.example`), then:

```bash
.venv/bin/python -m rov              # uses config (simulation: true by default)
.venv/bin/python -m rov --hardware   # real UDP/camera/serial; motor output STILL simulated
```

Open `http://<pi-ip>:8000` from the surface PC.

Useful checks:

```bash
v4l2-ctl --list-devices                 # which /dev/videoN is the camera
v4l2-ctl -d /dev/video0 --list-formats-ext
ls /dev/ttyACM* /dev/ttyUSB*            # Arduino / ESP32 ports
```

Autostart (only once you want it): see `deploy/rov.service`.

## 3. Recommended development and testing approach

1. **Simulation first, always.** Every feature must work against the
   simulator on the PC before it touches the Pi. Simulation is the default in
   config, so forgetting a flag can never start hardware.
2. **Unit tests for logic, fake clock for timing.** The motor state machine, mixer,
   PID and sensor validation are pure logic and are tested with a fake clock
   (`tests/conftest.py`), so timeout tests take milliseconds and give the same
   result every run.
3. **End-to-end tests via the real API.** `tests/test_system.py` starts the full
   system, sends real UDP packets and checks arming, link loss and E-STOP.
4. **Hardware in small steps:**
   1. Pi + network + real UDP from the PC, motors simulated (`--hardware`)
   2. Pi + camera
   3. Pi + sensor boards on the desk (compare against known values)
   4. 🔒 ESC backend on the bench, **propellers off**, low limits
   5. 🔒 Wet test, tethered, low `global_limit`, someone on the E-STOP
5. **Record, then replay.** Before tuning PIDs on hardware, log real sensor
   data and feed it to the simulator (roadmap item).
6. **Change control.** Anything that can move a propeller (an ESC backend, the
   automatic-control gate, failsafe modes) goes in its own small commit with
   tests and a written bench-test result.

## 4. Project conventions

* Python 3.11 compatible (no 3.12+ syntax). `from __future__ import annotations`.
* Config in `config/*.yaml`, never constants buried in code.
* Every module publishes its status to the `StateStore`. Web code only reads it.
* Normalised motor values −1..1. Sign conventions are listed in docs/PROTOCOL.md.
* Units in names or docstrings (`timeout_s`, `pressure` in Pa).
