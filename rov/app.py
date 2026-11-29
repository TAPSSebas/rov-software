"""Composition root: builds every module, wires them together, owns lifecycle.

This is the ONLY place that knows about all modules. Modules themselves only
know the small interfaces they depend on (see docs/ARCHITECTURE.md).

Start order:  motor outputs (neutral) -> motor controller -> UDP -> sensors
              -> simulator -> stabilization -> camera
Stop order:   reverse, and the motor controller always finishes in neutral.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from rov.camera.source import CameraSource, create_camera
from rov.comms.udp_receiver import UdpReceiver
from rov.config import RovConfig
from rov.core.state import StateStore
from rov.motors.controller import MotorController, MotorState
from rov.motors.outputs import create_output
from rov.sensors.base import SensorProvider
from rov.sensors.manager import SensorManager
from rov.sensors.serial_provider import SerialProvider, get_parser
from rov.simulation.vehicle import SimulatedSensorProvider, SimVehicle
from rov.stabilization.stabilizer import Stabilizer

log = logging.getLogger("rov.app")


class _NoPilot:
    """Pilot source used when UDP is disabled: never any input -> link lost."""

    def latest(self):
        return None


class Rov:
    def __init__(self, cfg: RovConfig) -> None:
        self.cfg = cfg
        self.store = StateStore()
        sim = cfg.system.simulation

        # --- motors -----------------------------------------------------
        self.motor_output = create_output(cfg.motors.output_backend, cfg.motors.thrusters.keys())
        self.udp: Optional[UdpReceiver] = UdpReceiver(cfg.udp, self.store) if cfg.udp.enabled else None
        self.motors = MotorController(
            cfg.motors, cfg.input, self.motor_output, self.udp or _NoPilot(), self.store
        )

        # --- simulation ---------------------------------------------------
        self.vehicle: Optional[SimVehicle] = None
        providers: List[SensorProvider] = []
        if sim:
            self.vehicle = SimVehicle(
                cfg.simulation, self.motor_output,
                cfg.sensors.depth.water_density, cfg.sensors.depth.surface_pressure,
            )
            providers.append(SimulatedSensorProvider(self.vehicle, cfg.sensors, cfg.simulation.sensor_noise))
        providers.extend(self._build_providers())

        # --- sensors ------------------------------------------------------
        chem = cfg.simulation.battery_chemistry if sim else cfg.sensors.battery.chemistry
        cells = cfg.simulation.battery_cells if sim else cfg.sensors.battery.cells
        self.sensors = SensorManager(cfg.sensors, providers, self.store, chem, cells)

        # --- stabilization (never applied to physical motors) -------------
        apply_allowed = sim and cfg.stabilization.apply_in_simulation and not self.motor_output.is_physical
        self.stabilizer = Stabilizer(
            cfg.stabilization, self.sensors, self.motors.pilot_axes,
            lambda: self.motors.state == MotorState.ACTIVE, self.store, apply_allowed,
        )
        self.motors.correction_source = self.stabilizer

        # --- camera -------------------------------------------------------
        self.camera: Optional[CameraSource] = (
            create_camera(cfg.camera, self.store, sim) if cfg.camera.enabled else None
        )

        self.store.publish("system", {
            "simulation": sim,
            "motor_backend": self.motor_output.name,
            "motor_physical": self.motor_output.is_physical,
            "udp_protocol": cfg.udp.protocol if cfg.udp.enabled else None,
            "stabilization_apply_allowed": apply_allowed,
        })

    def _build_providers(self) -> List[SensorProvider]:
        out: List[SensorProvider] = []
        for p in self.cfg.sensors.providers:
            extra = p.model_extra or {}
            if p.type == "serial":
                out.append(SerialProvider(
                    p.name, extra["port"], int(extra.get("baud", 115200)), get_parser(extra["parser"]),
                ))
            else:
                raise ValueError(f"unknown sensor provider type '{p.type}' for '{p.name}'")
        return out

    # -- lifecycle -------------------------------------------------------
    def start(self) -> None:
        mode = "SIMULATION" if self.cfg.system.simulation else "HARDWARE"
        log.info("starting ROV software in %s mode (motor output: %s)", mode, self.motor_output.name)
        self.motors.start()
        if self.udp:
            try:
                self.udp.start()
            except OSError as exc:
                log.error("UDP receiver failed to start: %s (motors stay in failsafe)", exc)
        self.sensors.start()
        if self.vehicle:
            self.vehicle.start()
        self.stabilizer.start()
        if self.camera:
            self.camera.start()

    def stop(self) -> None:
        log.info("shutting down")
        for part in (self.camera, self.stabilizer, self.vehicle, self.sensors, self.udp):
            if part is None:
                continue
            try:
                part.stop()
            except Exception:  # noqa: BLE001
                log.exception("error stopping %s", getattr(part, "name", part))
        self.motors.stop()  # last: ends in neutral
