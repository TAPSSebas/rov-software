# Missing hardware specifications

Nothing below has been assumed in code. Each item blocks a specific roadmap step.
Fill in the answers (edit this file) and the matching code can be written.

## A. Surface controller (blocks: real UDP compatibility, phase 2)

The existing controller script was **not found** in the project folder or under
Documents/Desktop/Downloads on this PC. Until it is available, the Pi uses the
provisional `json_v0` format (docs/PROTOCOL.md).

- [ ] **The existing surface controller script itself** (copy it into `surface/legacy/`)
- [ ] UDP port and destination IP it sends to
- [ ] Packet encoding (JSON? CSV text? `struct.pack` binary? field order?)
- [ ] Send rate (Hz)
- [ ] Which PS4 axes/buttons it sends, and their pygame indices on your PC
      (indices differ between Windows/Linux/Bluetooth/USB)
- [ ] Does it send a sequence number or timestamp?
- [ ] Does it already do deadzone/scaling on the PC side?
- [ ] Which buttons should be ARM / DISARM / E-STOP (and later: lights, record, hold modes)?

## B. Thrusters and ESCs (blocks: physical motor output, phase 4)

- [ ] Thruster make/model (and motor KV, propeller type)
- [ ] ESC make/model and firmware (BLHeli_S, BLHeli_32, AM32, SimonK, car ESC, …)
- [ ] **Bidirectional (3D mode)?** Neutral pulse width? (often 1500 µs; range 1100–1900 µs)
- [ ] ESC protocol: standard PWM 50 Hz / Oneshot / DShot?
- [ ] ESC arming sequence (how long neutral before it accepts commands)
- [ ] How the Pi drives the signals: Pi GPIO directly (`pigpio`), a PCA9685 I2C
      PWM board, or via the Arduino/ESP32?
- [ ] GPIO pin / PCA9685 channel per thruster
- [ ] Which direction is "forward" for each thruster (prop handedness, wiring)
- [ ] Are L/R propellers counter-rotating?
- [ ] Measured or datasheet thrust forward vs reverse
- [ ] Current per thruster at full throttle (to set limits within battery/fuse capacity)
- [ ] Is there a hardware kill switch / relay on ESC power?

## C. Power (blocks: battery SoC, current monitoring)

- [ ] Battery chemistry (Li-ion / LiPo / LiFePO4 / lead) and series cell count
- [ ] Capacity (Ah)
- [ ] Is the battery on the ROV or on the surface (tether power)?
- [ ] Voltage sensing: divider into Arduino ADC? INA219/INA226? Divider ratio?
- [ ] Current sensing: shunt / hall sensor / INA2xx? Range?
- [ ] Fuse rating; minimum safe pack voltage

## D. Sensors (blocks: real sensor providers, phase 3)

- [ ] **Depth/pressure sensor** model (e.g. MS5837-30BA/02BA, analog transducer) and
      which board reads it
- [ ] **IMU** model (e.g. BNO055, BNO085, ICM-20948, MPU-6050) and whether it gives
      fused heading/pitch/roll or raw data
- [ ] Magnetometer calibration plan (motors/battery distort heading!)
- [ ] Water temperature sensor (DS18B20? part of pressure sensor?)
- [ ] Internal temperature/humidity sensor
- [ ] Leak sensors: how many, where, digital or analog?
- [ ] Any other sensors planned (sonar, lights, gripper feedback)?

## E. Arduino / ESP32 boards (blocks: serial parsers)

- [ ] What each board does (which sensors on which board)
- [ ] Connection to the Pi: USB (`/dev/ttyACM*`, `/dev/ttyUSB*`), UART pins, I2C, Wi-Fi?
      (Wi-Fi does not work underwater, so ESP32s inside the hull need a wire)
- [ ] Baud rate
- [ ] Message format, or permission to define it (proposal in docs/PROTOCOL.md)
- [ ] Can the firmware be changed, or is it fixed?
- [ ] Should they also receive commands (lights, servos)?

## F. Camera

- [ ] Camera model, supported resolutions/framerates (`v4l2-ctl --list-formats-ext`)
- [ ] Does it output MJPEG natively? (important for CPU load on the Pi)
- [ ] Desired resolution/latency trade-off
- [ ] Recording wanted on the Pi (SD card) or on the surface PC?

## G. Vehicle and network

- [ ] Mass, net buoyancy (positive? how much?), CG vs CB location
- [ ] Position of the vertical thruster relative to the CG
- [ ] Fresh or salt water (sets water density for depth)
- [ ] Maximum design depth (sets pressure sensor range and depth limits)
- [ ] Tether type and length; network: fixed IPs for the Pi and surface PC? Router IP range?
- [ ] Should the Pi software start automatically at boot (systemd)?
