"""Very simple ROV physics model for simulation mode.

Not a hydrodynamic model - just enough behaviour (inertia, drag, buoyancy,
battery sag) to exercise the HUD, the sensor pipeline and the PID loops.
All coefficients are placeholders in config ``simulation``.

It reads what the motor controller last wrote to the *simulated* motor
output, so the full chain  UDP -> mapping -> mixer -> slew -> output -> physics
-> sensors -> stabilization  is exercised exactly as on the real vehicle.
"""

from __future__ import annotations

import math
import random
import threading
import time
from typing import Dict, Iterable, List

from rov.config import SensorConfig, SimulationConfig
from rov.core.service import Service
from rov.motors.outputs import MotorOutput
from rov.sensors.base import Sample, SensorProvider
from rov.sensors.derived import G


class SimVehicle(Service):
    name = "sim_vehicle"

    def __init__(self, cfg: SimulationConfig, output: MotorOutput, water_density: float, surface_pa: float) -> None:
        super().__init__(100.0)
        if output.is_physical:
            raise RuntimeError("simulator must never be attached to a physical motor output")
        self.cfg = cfg
        self.output = output
        self.rho = water_density
        self.surface_pa = surface_pa
        self._lock = threading.Lock()
        self.depth = cfg.start_depth
        self.vz = 0.0          # m/s, positive = descending
        self.heading = 90.0    # deg
        self.yaw_rate = 0.0    # deg/s
        self.surge = 0.0       # m/s
        self.pitch = 0.0
        self.roll = 0.0
        self.soc = 0.92        # 0..1
        self.current = 0.0
        self.internal_temp = 24.0
        self.t = 0.0

    def step(self, dt: float) -> None:
        dt = min(dt, 0.05)
        out: Dict[str, float] = self.output.last_written()
        left, right, vert = out.get("left", 0.0), out.get("right", 0.0), out.get("vertical", 0.0)
        c = self.cfg
        with self._lock:
            self.t += dt
            # Convention: positive heave / vertical output = UP (depth decreases).
            # vz and acc are positive DOWNWARD (depth increasing).
            acc = -vert * c.vertical_thrust_accel - c.net_buoyancy_accel - c.vertical_drag * self.vz * abs(self.vz) * 4
            self.vz += acc * dt
            self.depth += self.vz * dt
            if self.depth < 0.0:
                self.depth, self.vz = 0.0, max(self.vz, 0.0)
            if self.depth > c.max_depth:
                self.depth, self.vz = c.max_depth, min(self.vz, 0.0)

            # yaw from differential thrust (first-order response)
            target_rate = (left - right) / 2.0 * c.yaw_rate_max
            self.yaw_rate += (target_rate - self.yaw_rate) * min(1.0, c.yaw_response * dt)
            self.heading = (self.heading + self.yaw_rate * dt) % 360.0

            target_surge = (left + right) / 2.0 * c.surge_speed_max
            prev = self.surge
            self.surge += (target_surge - self.surge) * min(1.0, 1.5 * dt)
            surge_acc = (self.surge - prev) / dt if dt > 0 else 0.0

            # passive attitude: small pitch from surge acceleration and vertical
            # thrust, roll from yaw rate. NOT controllable with 3 thrusters.
            self.pitch += ((-surge_acc * 8.0 + vert * 3.0) - self.pitch) * min(1.0, 2.0 * dt)
            self.roll += ((self.yaw_rate * 0.05) - self.roll) * min(1.0, 2.0 * dt)
            self.pitch += 0.4 * math.sin(self.t * 0.7) * dt
            self.roll += 0.3 * math.sin(self.t * 0.9 + 1.0) * dt

            # battery
            load = sum(abs(v) ** 1.5 for v in (left, right, vert))
            self.current = 0.9 + 12.0 * load
            self.soc = max(0.0, self.soc - self.current * dt / 3600.0 / c.battery_capacity_ah)
            self.internal_temp += ((24.0 + self.current * 0.6) - self.internal_temp) * 0.002 * dt * 10

    def state(self) -> Dict[str, float]:
        with self._lock:
            return {
                "depth": self.depth, "vz": self.vz, "heading": self.heading, "yaw_rate": self.yaw_rate,
                "surge": self.surge, "pitch": self.pitch, "roll": self.roll, "soc": self.soc,
                "current": self.current, "internal_temp": self.internal_temp,
            }

    def pack_voltage(self, soc: float, current: float) -> float:
        cells = self.cfg.battery_cells
        per_cell = 3.3 + 0.9 * soc  # crude linear OCV for li-ion
        return per_cell * cells - current * 0.015  # internal resistance sag


class SimulatedSensorProvider(SensorProvider):
    """Produces sensor samples from the SimVehicle. Always flagged simulated."""

    name = "simulator"
    simulated = True

    def __init__(self, vehicle: SimVehicle, sensor_cfg: SensorConfig, noise: bool = True) -> None:
        self.vehicle = vehicle
        self.noise = noise
        self.channels = set(sensor_cfg.channels)
        self._running = False

    def start(self) -> None:
        self._running = True

    def stop(self) -> None:
        self._running = False

    @property
    def connected(self) -> bool:
        return self._running

    def _n(self, sigma: float) -> float:
        return random.gauss(0.0, sigma) if self.noise else 0.0

    def poll(self) -> Iterable[Sample]:
        if not self._running:
            return []
        s = self.vehicle.state()
        now = time.time()
        pressure = self.vehicle.surface_pa + self.vehicle.rho * G * s["depth"]
        values = {
            "pressure": pressure + self._n(15.0),
            "heading": (s["heading"] + self._n(0.3)) % 360.0,
            "pitch": s["pitch"] + self._n(0.2),
            "roll": s["roll"] + self._n(0.2),
            "gyro_z": s["yaw_rate"] + self._n(0.5),
            "accel_x": self._n(0.05),
            "accel_y": self._n(0.05),
            "accel_z": G + self._n(0.05),
            "battery_voltage": self.vehicle.pack_voltage(s["soc"], s["current"]) + self._n(0.02),
            "battery_current": s["current"] + self._n(0.05),
            "internal_temp": s["internal_temp"] + self._n(0.05),
            "water_temp": 14.0 - 0.15 * s["depth"] + self._n(0.03),
            "leak": 0.0,
        }
        samples: List[Sample] = []
        for ch, v in values.items():
            if ch in self.channels:
                samples.append(Sample(ch, v, now))
        return samples
