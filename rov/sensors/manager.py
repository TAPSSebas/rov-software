"""Sensor manager: collects, validates and publishes all sensor readings.

* polls every provider (non-blocking) at ``sensors.poll_hz``
* validates each sample: finite number, inside the channel's [min, max]
* marks readings STALE when older than the channel's ``stale_s``
* marks channels nobody has ever reported as UNAVAILABLE
* derives depth (from pressure) and battery SoC (from voltage)
* publishes everything to the state store under ``"sensors"``

Consumers (stabilization, web) must use :meth:`Reading.usable` - only OK
readings may drive control.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Dict, List, Optional

from rov.config import SensorConfig
from rov.core.service import Service
from rov.core.state import StateStore
from rov.sensors.base import Reading, Sample, SensorProvider, Status
from rov.sensors.derived import depth_from_pressure, soc_from_voltage

DERIVED = {"depth": "m", "battery_soc": "%"}


class SensorManager(Service):
    name = "sensors"

    def __init__(
        self,
        cfg: SensorConfig,
        providers: List[SensorProvider],
        store: StateStore,
        battery_chemistry: Optional[str] = None,
        battery_cells: Optional[int] = None,
    ) -> None:
        super().__init__(cfg.poll_hz)
        self.cfg = cfg
        self.providers = providers
        self.store = store
        self.battery_chemistry = battery_chemistry
        self.battery_cells = battery_cells
        self.surface_pressure = cfg.depth.surface_pressure
        self._lock = threading.Lock()
        self._readings: Dict[str, Reading] = {
            name: Reading(name, ch.unit, None, Status.UNAVAILABLE, None, None, False)
            for name, ch in cfg.channels.items()
        }
        for name, unit in DERIVED.items():
            self._readings[name] = Reading(name, unit, None, Status.UNAVAILABLE, None, None, False)
        self.rejected = 0

    # -- public API -----------------------------------------------------
    def reading(self, channel: str) -> Optional[Reading]:
        with self._lock:
            r = self._readings.get(channel)
            return None if r is None else Reading(**r.__dict__)

    def readings(self) -> Dict[str, Reading]:
        with self._lock:
            return {k: Reading(**v.__dict__) for k, v in self._readings.items()}

    def calibrate_surface(self) -> float:
        """Use the current pressure as the zero-depth reference."""
        r = self.reading("pressure")
        if r is None or not r.usable:
            raise RuntimeError("pressure reading not usable - cannot calibrate")
        self.surface_pressure = float(r.value)
        self.log.info("surface pressure calibrated to %.0f Pa", self.surface_pressure)
        return self.surface_pressure

    # -- lifecycle ------------------------------------------------------
    def on_start(self) -> None:
        for p in self.providers:
            try:
                p.start()
            except Exception:  # noqa: BLE001 - one bad provider must not stop the rest
                self.log.exception("provider %s failed to start", p.name)

    def on_stop(self) -> None:
        for p in self.providers:
            try:
                p.stop()
            except Exception:  # noqa: BLE001
                self.log.exception("provider %s failed to stop", p.name)

    # -- cycle ----------------------------------------------------------
    def step(self, dt: float) -> None:
        for p in self.providers:
            try:
                samples = list(p.poll())
            except Exception as exc:  # noqa: BLE001
                self.log.warning("provider %s poll error: %s", p.name, exc)
                continue
            for s in samples:
                self.ingest(s, p)
        self.update_status(time.time())
        self._publish()

    def ingest(self, s: Sample, provider: SensorProvider) -> None:
        ch = self.cfg.channels.get(s.channel)
        if ch is None:
            self.rejected += 1  # unknown channel: ignore, never guess
            return
        error = None
        if not isinstance(s.value, (int, float)) or isinstance(s.value, bool) or not math.isfinite(s.value):
            error = f"not a finite number: {s.value!r}"
        elif not (ch.min <= s.value <= ch.max):
            error = f"out of range [{ch.min}, {ch.max}]: {s.value}"
        with self._lock:
            if error:
                self.rejected += 1
                self._readings[s.channel] = Reading(
                    s.channel, ch.unit, None, Status.INVALID, s.timestamp, provider.name,
                    provider.simulated, error,
                )
            else:
                self._readings[s.channel] = Reading(
                    s.channel, ch.unit, float(s.value), Status.OK, s.timestamp, provider.name,
                    provider.simulated,
                )

    def update_status(self, now: float) -> None:
        with self._lock:
            for name, r in self._readings.items():
                ch = self.cfg.channels.get(name)
                if ch and r.status == Status.OK and r.timestamp is not None and now - r.timestamp > ch.stale_s:
                    r.status = Status.STALE
                    r.error = f"no data for {now - r.timestamp:.1f} s"
            self._derive()

    def _derive(self) -> None:
        p = self._readings["pressure"]
        if p.usable:
            d = depth_from_pressure(p.value, self.surface_pressure, self.cfg.depth.water_density)
            self._readings["depth"] = Reading("depth", "m", d, Status.OK, p.timestamp, p.source, p.simulated)
        else:
            self._readings["depth"] = Reading(
                "depth", "m", None, p.status, p.timestamp, p.source, p.simulated,
                "pressure " + p.status,
            )

        v = self._readings["battery_voltage"]
        if not (self.battery_chemistry and self.battery_cells):
            self._readings["battery_soc"] = Reading(
                "battery_soc", "%", None, Status.UNAVAILABLE, None, None, False,
                "battery chemistry/cells not configured",
            )
        elif v.usable:
            soc = soc_from_voltage(v.value, self.battery_cells, self.battery_chemistry)
            self._readings["battery_soc"] = Reading(
                "battery_soc", "%", soc, Status.OK if soc is not None else Status.INVALID,
                v.timestamp, v.source, v.simulated,
            )
        else:
            self._readings["battery_soc"] = Reading(
                "battery_soc", "%", None, v.status, v.timestamp, v.source, v.simulated,
                "voltage " + v.status,
            )

    def _publish(self) -> None:
        readings = self.readings()
        self.store.publish(
            "sensors",
            {
                "readings": {k: r.to_dict() for k, r in readings.items()},
                "providers": [p.status() for p in self.providers],
                "surface_pressure": self.surface_pressure,
                "water_density": self.cfg.depth.water_density,
                "rejected": self.rejected,
            },
        )
