"""Stabilization: depth hold and heading hold (framework).

The stabilizer runs in its own thread, reads *validated* sensor readings and
the pilot's stick input, and computes axis corrections:

    depth hold   -> heave correction   (vertical thruster)
    heading hold -> yaw correction     (differential left/right)

Pitch and roll are NOT controllable with the current three-thruster layout
(see docs/CONTROL_AUTHORITY.md); they are only displayed.

SAFETY
------
* Corrections are only *offered* through :meth:`corrections` when
  ``apply_allowed`` is true, which requires simulation mode. The motor
  controller additionally ignores corrections for any physical output.
* A hold axis disengages automatically (failsafe) if its sensor reading is
  not OK (stale, invalid, unavailable). It never "holds" on bad data.
* PIDs are reset while motors are not ACTIVE, so no integral builds up while
  disarmed or during link loss.
* Pilot override: stick input on an axis above ``pilot_override_threshold``
  suspends that hold; the setpoint is captured again on release.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Dict, Optional, Tuple

from rov.config import StabilizationConfig
from rov.core.service import Service
from rov.core.state import StateStore
from rov.sensors.manager import SensorManager
from rov.stabilization.filters import EmaFilter
from rov.stabilization.pid import PID


class _Hold:
    def __init__(self, axis: str, channel: str, pid: PID, flt: EmaFilter, sign: float) -> None:
        self.axis = axis          # motion axis the correction goes to
        self.channel = channel    # sensor channel it holds
        self.pid = pid
        self.filter = flt
        self.sign = sign          # maps PID output to axis direction
        self.engaged = False
        self.overridden = False
        self.setpoint: Optional[float] = None
        self.measurement: Optional[float] = None
        self.output = 0.0
        self.message: Optional[str] = None

    def disengage(self, message: Optional[str] = None) -> None:
        self.engaged = False
        self.overridden = False
        self.output = 0.0
        self.pid.reset()
        self.filter.reset()
        self.message = message

    def to_dict(self) -> dict:
        r = lambda v: None if v is None else round(v, 3)  # noqa: E731
        return {
            "engaged": self.engaged, "overridden": self.overridden, "channel": self.channel,
            "setpoint": r(self.setpoint), "measurement": r(self.measurement), "output": r(self.output),
            "p": r(self.pid.p_term), "i": r(self.pid.i_term), "d": r(self.pid.d_term),
            "message": self.message,
        }


class Stabilizer(Service):
    name = "stabilization"

    def __init__(
        self,
        cfg: StabilizationConfig,
        sensors: SensorManager,
        pilot_axes: Callable[[], Dict[str, float]],
        motors_active: Callable[[], bool],
        store: StateStore,
        apply_allowed: bool,
    ) -> None:
        super().__init__(cfg.loop_hz)
        self.cfg = cfg
        self.sensors = sensors
        self.pilot_axes = pilot_axes
        self.motors_active = motors_active
        self.store = store
        self.apply_allowed = apply_allowed
        self._lock = threading.Lock()
        a = cfg.input_filter_alpha
        # depth: error = setpoint - depth > 0 means "go deeper" = negative heave (heave + is up)
        self.holds: Dict[str, _Hold] = {
            "depth": _Hold("heave", "depth", PID(cfg.depth_hold), EmaFilter(a), sign=-1.0),
            # heading: error > 0 means "turn clockwise/right" = positive yaw
            "heading": _Hold("yaw", "heading", PID(cfg.heading_hold, wrap=360.0), EmaFilter(a, wrap=360.0), sign=1.0),
        }
        self._corrections: Tuple[Dict[str, float], float] = ({"surge": 0.0, "yaw": 0.0, "heave": 0.0}, 0.0)

    # -- commands -------------------------------------------------------
    def engage(self, hold: str, setpoint: Optional[float] = None) -> None:
        h = self.holds[hold]
        r = self.sensors.reading(h.channel)
        if r is None or not r.usable:
            raise RuntimeError(f"cannot engage {hold} hold: {h.channel} reading is {r.status if r else 'missing'}")
        with self._lock:
            h.pid.reset()
            h.filter.reset()
            h.setpoint = float(r.value) if setpoint is None else float(setpoint)
            h.engaged = True
            h.overridden = False
            h.message = None
        self.log.info("%s hold engaged at %.2f", hold, h.setpoint)

    def disengage(self, hold: str, message: Optional[str] = None) -> None:
        with self._lock:
            self.holds[hold].disengage(message)

    def set_setpoint(self, hold: str, value: float) -> None:
        with self._lock:
            self.holds[hold].setpoint = float(value)

    def corrections(self) -> Optional[Tuple[Dict[str, float], float]]:
        """Corrections for the motor controller, or None if not allowed."""
        if not self.apply_allowed:
            return None
        with self._lock:
            return dict(self._corrections[0]), self._corrections[1]

    # -- cycle ----------------------------------------------------------
    def step(self, dt: float) -> None:
        pilot = self.pilot_axes()
        active = self.motors_active()
        out = {"surge": 0.0, "yaw": 0.0, "heave": 0.0}
        with self._lock:
            for name, h in self.holds.items():
                if not h.engaged:
                    h.output = 0.0
                    continue
                r = self.sensors.reading(h.channel)
                if r is None or not r.usable:
                    status = r.status if r else "missing"
                    h.disengage(f"auto-disengaged: {h.channel} {status}")
                    self.log.warning("%s hold disengaged: %s %s", name, h.channel, status)
                    continue
                h.measurement = h.filter.update(float(r.value))
                if not active:
                    h.pid.reset()
                    h.output = 0.0
                    continue
                if abs(pilot.get(h.axis, 0.0)) > self.cfg.pilot_override_threshold:
                    # pilot is flying this axis: follow, don't fight
                    h.overridden = True
                    h.setpoint = h.measurement
                    h.pid.reset()
                    h.output = 0.0
                    continue
                if h.overridden:
                    h.overridden = False
                    h.setpoint = h.measurement
                h.output = h.sign * h.pid.update(h.setpoint, h.measurement, dt)
                out[h.axis] += h.output
            self._corrections = (out, time.monotonic())
        self._publish(out)

    def _publish(self, out: Dict[str, float]) -> None:
        with self._lock:
            holds = {k: h.to_dict() for k, h in self.holds.items()}
        self.store.publish(
            "stabilization",
            {
                "apply_allowed": self.apply_allowed,
                "holds": holds,
                "corrections": {k: round(v, 3) for k, v in out.items()},
            },
        )
