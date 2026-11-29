# Development roadmap

Each phase ends with passing tests and a working simulation. Phases marked 🔒
change physical behaviour and need explicit approval plus a bench test with
propellers removed.

## Phase 0: Foundation ✅ (this delivery)
- [x] Project structure, config system with validation, logging
- [x] Architecture, safety design, control-authority analysis, hardware question list
- [x] UDP receiver with pluggable decoder (provisional `json_v0`)
- [x] Motor controller: mapping, deadzone, expo, mixer, limits, slew, arming,
      e-stop, link timeout, failsafe, **simulated output only**
- [x] Sensor framework: provider interface, validation, staleness, derived depth/SoC,
      generic serial transport (no parser yet)
- [x] PID framework, depth hold + heading hold (simulation only)
- [x] Camera: OpenCV UVC source with reconnect + simulated test pattern, MJPEG stream
- [x] FastAPI backend, WebSocket telemetry, HUD page, sensor dashboard
- [x] Vehicle simulator, UDP test sender, 71 automated tests

## Phase 1: Real controller link
- [ ] Get the existing surface controller script → write its decoder (no changes to the script)
- [ ] Decide ARM / DISARM / E-STOP buttons
- [ ] Test PC → Pi over the real network, check timeout behaviour by unplugging the cable
- [ ] Systemd service on the Pi (auto start, restart on crash)

## Phase 2: Camera on the Pi
- [ ] Test the real UVC camera: formats, latency, CPU load at 720p/1080p
- [ ] Tune resolution/quality. Consider hardware H.264 + WebRTC later if MJPEG latency or bandwidth is too high
- [ ] Recording (on the Pi or the surface PC; decide where)

## Phase 3: Real sensors
- [ ] Select depth sensor + IMU, agree the serial message format
- [ ] Arduino/ESP32 firmware + Pi parser + parser unit tests with captured lines
- [ ] Pressure sensor calibration (surface zero), IMU/magnetometer calibration routine
- [ ] Battery voltage/current measurement, configure chemistry for SoC
- [ ] Leak detection → critical warning (later: automatic action, to be decided)

## Phase 4 🔒: Physical motor output
- [ ] Answer all ESC questions (HARDWARE_QUESTIONS.md §B)
- [ ] Implement the ESC backend (`is_physical = True`) with its arming/neutral sequence
- [ ] Hardware watchdog consideration (ESCs go neutral if the Pi stops sending)
- [ ] Bench test **without propellers**: direction, neutral, limits, e-stop, link loss
- [ ] Wet test in a bucket/pool with low `global_limit`

## Phase 5 🔒: Automatic control on hardware
- [ ] Measure buoyancy, thruster curves, V-thruster yaw torque
- [ ] Tune depth hold with real sensor noise (simulation first with recorded data)
- [ ] Heading hold after magnetometer calibration
- [ ] Separate explicit config flag + HUD confirmation to allow hardware auto modes

## Later ideas
- Data logging to file (CSV/Parquet) and replay in the simulator
- Lights / gripper control
- Surface-side HUD recording, mission log, screenshots
- Optional process split: motor controller as its own service
