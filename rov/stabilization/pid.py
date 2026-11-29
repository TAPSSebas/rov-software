"""PID controller with output limits, anti-windup and filtered derivative.

Design choices (standard for vehicle control):

* Derivative on *measurement*, not on error, so a setpoint change does not
  cause a derivative "kick".
* First-order low-pass on the derivative (``derivative_filter``) because
  pressure/IMU derivatives are noisy.
* Anti-windup by two mechanisms:
    1. the integral term is clamped to ``±integral_limit``
    2. conditional integration: while the output is saturated, the integrator
       only accumulates if that *reduces* the saturation.
* Optional angle wrapping (``wrap=360``) for heading: error is taken the short
  way round (-180..+180).
"""

from __future__ import annotations

from typing import Optional

from rov.config import PidConfig


def wrap_error(error: float, wrap: Optional[float]) -> float:
    if not wrap:
        return error
    half = wrap / 2.0
    return (error + half) % wrap - half


class PID:
    def __init__(self, cfg: PidConfig, wrap: Optional[float] = None) -> None:
        self.cfg = cfg
        self.wrap = wrap
        self.reset()

    def reset(self) -> None:
        self.integral = 0.0
        self._d_filtered = 0.0
        self._last_meas: Optional[float] = None
        self.last_output = 0.0
        self.p_term = self.i_term = self.d_term = 0.0

    def update(self, setpoint: float, measurement: float, dt: float) -> float:
        c = self.cfg
        if dt <= 0.0:
            return self.last_output
        error = wrap_error(setpoint - measurement, self.wrap)

        # derivative on measurement (filtered)
        if self._last_meas is None:
            d_meas = 0.0
        else:
            d_meas = wrap_error(measurement - self._last_meas, self.wrap) / dt
        self._last_meas = measurement
        a = c.derivative_filter
        self._d_filtered = a * self._d_filtered + (1.0 - a) * d_meas

        self.p_term = c.kp * error
        self.d_term = -c.kd * self._d_filtered

        # tentative integration
        candidate = self.integral + c.ki * error * dt
        candidate = max(-c.integral_limit, min(c.integral_limit, candidate))
        unsat = self.p_term + candidate + self.d_term
        lim = c.output_limit
        saturated_high = unsat > lim and error > 0
        saturated_low = unsat < -lim and error < 0
        if not (saturated_high or saturated_low):
            self.integral = candidate
        self.i_term = self.integral

        out = self.p_term + self.i_term + self.d_term
        out = max(-lim, min(lim, out))
        self.last_output = out
        return out
