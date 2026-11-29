import time

import pytest

from rov.config import PidConfig
from rov.core.state import StateStore
from rov.sensors.base import Sample
from rov.sensors.manager import SensorManager
from rov.stabilization.filters import EmaFilter
from rov.stabilization.pid import PID, wrap_error
from rov.stabilization.stabilizer import Stabilizer
from tests.test_sensors import ListProvider


def test_wrap_error():
    assert wrap_error(350 - 10, 360) == pytest.approx(-20)
    assert wrap_error(10 - 350, 360) == pytest.approx(20)
    assert wrap_error(5.0, None) == 5.0


def test_pid_proportional_and_limits():
    pid = PID(PidConfig(kp=1.0, output_limit=0.5))
    assert pid.update(1.0, 0.8, 0.1) == pytest.approx(0.2)
    assert pid.update(10.0, 0.0, 0.1) == pytest.approx(0.5)


def test_pid_anti_windup():
    cfg = PidConfig(kp=1.0, ki=1.0, output_limit=0.5, integral_limit=0.4)
    pid = PID(cfg)
    for _ in range(1000):
        pid.update(100.0, 0.0, 0.1)  # hopelessly saturated
    # integrator must not have wound up while saturated
    assert abs(pid.integral) <= cfg.integral_limit
    assert pid.integral == pytest.approx(0.0)


def test_pid_integral_removes_steady_error():
    # plant: x' = u - 0.2 (constant disturbance, like buoyancy)
    pid = PID(PidConfig(kp=1.0, ki=0.8, output_limit=1.0, integral_limit=1.0))
    x, dt = 0.0, 0.05
    for _ in range(2000):
        u = pid.update(1.0, x, dt)
        x += (u - 0.2) * dt
    assert x == pytest.approx(1.0, abs=0.01)


def test_pid_derivative_on_measurement_no_kick():
    pid = PID(PidConfig(kp=0.0, kd=1.0, output_limit=1.0))
    pid.update(0.0, 0.0, 0.1)
    assert pid.update(5.0, 0.0, 0.1) == pytest.approx(0.0)  # setpoint jump, no kick


def test_ema_wraps_heading():
    f = EmaFilter(0.5, wrap=360)
    f.update(350)
    assert f.update(10) == pytest.approx(0.0, abs=1e-9) or f.value == pytest.approx(360.0)


# ---------------------------------------------------------------- stabilizer
@pytest.fixture
def stab(cfg):
    p = ListProvider()
    sensors = SensorManager(cfg.sensors, [p], StateStore(), None, None)
    pilot = {"surge": 0.0, "yaw": 0.0, "heave": 0.0}
    active = {"v": True}
    s = Stabilizer(cfg.stabilization, sensors, lambda: dict(pilot), lambda: active["v"], StateStore(), True)
    return s, sensors, p, pilot, active


def feed(sensors, p, **values):
    now = time.time()
    for k, v in values.items():
        p.queue.append(Sample(k, v, now))
    sensors.step(0.05)


def pressure_for(cfg, depth):
    return cfg.sensors.depth.surface_pressure + 997.0 * 9.80665 * depth


def test_cannot_engage_without_valid_sensor(stab):
    s, *_ = stab
    with pytest.raises(RuntimeError):
        s.engage("depth")


def test_depth_hold_pushes_down_when_too_shallow(stab, cfg):
    s, sensors, p, *_ = stab
    feed(sensors, p, pressure=pressure_for(cfg, 2.0))
    s.engage("depth", setpoint=3.0)
    feed(sensors, p, pressure=pressure_for(cfg, 2.0))
    s.step(0.05)
    corr, _ = s.corrections()
    assert corr["heave"] < 0  # heave + is up, so negative = go deeper


def test_heading_hold_turns_short_way(stab):
    s, sensors, p, *_ = stab
    feed(sensors, p, heading=350.0)
    s.engage("heading", setpoint=10.0)
    feed(sensors, p, heading=350.0)
    s.step(0.05)
    assert s.corrections()[0]["yaw"] > 0  # turn right through north


def test_hold_disengages_on_invalid_sensor(stab, cfg):
    s, sensors, p, *_ = stab
    feed(sensors, p, pressure=pressure_for(cfg, 2.0))
    s.engage("depth")
    feed(sensors, p, pressure=-5.0)  # invalid
    s.step(0.05)
    assert not s.holds["depth"].engaged
    assert "auto-disengaged" in s.holds["depth"].message
    assert s.corrections()[0]["heave"] == 0.0


def test_pilot_override_suspends_hold(stab, cfg):
    s, sensors, p, pilot, _ = stab
    feed(sensors, p, pressure=pressure_for(cfg, 2.0))
    s.engage("depth", setpoint=5.0)
    pilot["heave"] = 0.8
    feed(sensors, p, pressure=pressure_for(cfg, 2.0))
    s.step(0.05)
    h = s.holds["depth"]
    assert h.overridden and s.corrections()[0]["heave"] == 0.0
    pilot["heave"] = 0.0
    feed(sensors, p, pressure=pressure_for(cfg, 1.5))
    s.step(0.05)
    assert not h.overridden and h.setpoint == pytest.approx(h.measurement)


def test_no_output_when_motors_inactive(stab, cfg):
    s, sensors, p, _, active = stab
    active["v"] = False
    feed(sensors, p, pressure=pressure_for(cfg, 2.0))
    s.engage("depth", setpoint=5.0)
    for _ in range(20):
        feed(sensors, p, pressure=pressure_for(cfg, 2.0))
        s.step(0.05)
    assert s.corrections()[0]["heave"] == 0.0
    assert s.holds["depth"].pid.integral == 0.0


def test_corrections_none_when_not_allowed(cfg):
    sensors = SensorManager(cfg.sensors, [], StateStore(), None, None)
    s = Stabilizer(cfg.stabilization, sensors, dict, lambda: True, StateStore(), apply_allowed=False)
    s.step(0.05)
    assert s.corrections() is None
