import pytest

from rov.core.state import StateStore
from rov.motors.controller import MotorController, MotorState
from rov.motors.input_mapping import InputMapper, apply_deadzone, apply_expo
from rov.motors.mixer import mix
from rov.motors.outputs import SimulatedMotorOutput, create_output

NEUTRAL = {"axis_0": 0.0, "axis_1": 0.0, "axis_3": 0.0}


# ---------------------------------------------------------------- mapping
def test_deadzone_zero_inside_and_full_scale_at_end():
    assert apply_deadzone(0.05, 0.08) == 0.0
    assert apply_deadzone(-0.08, 0.08) == 0.0
    assert apply_deadzone(1.0, 0.08) == pytest.approx(1.0)
    assert apply_deadzone(-1.0, 0.08) == pytest.approx(-1.0)
    assert 0 < apply_deadzone(0.2, 0.08) < 0.2


def test_expo_keeps_endpoints_and_sign():
    assert apply_expo(1.0, 0.5) == pytest.approx(1.0)
    assert apply_expo(-1.0, 0.5) == pytest.approx(-1.0)
    assert apply_expo(0.5, 0.5) < 0.5


def test_mapper_missing_field_is_zero(cfg):
    cmd = InputMapper(cfg.input).map({})
    assert cmd.axes() == {"surge": 0.0, "yaw": 0.0, "heave": 0.0}


def test_mapper_invert_and_clamp(cfg):
    cmd = InputMapper(cfg.input).map({"axis_1": -1.04, "axis_0": 0.0, "axis_3": 0.0})
    assert cmd.surge == pytest.approx(1.0)  # stick forward (negative) -> surge forward


# ---------------------------------------------------------------- mixer
def test_mixer_forward_and_turn(cfg):
    t = cfg.motors.thrusters
    out = mix({"surge": 1.0, "yaw": 0.0, "heave": 0.0}, t, 1.0)
    assert out["left"] == pytest.approx(out["right"]) and out["vertical"] == 0
    out = mix({"surge": 0.0, "yaw": 1.0, "heave": 0.0}, t, 1.0)
    assert out["left"] > 0 > out["right"]


def test_mixer_preserves_ratio_when_saturated(cfg):
    t = cfg.motors.thrusters
    out = mix({"surge": 1.0, "yaw": 0.5, "heave": 0.0}, t, 1.0)
    # raw would be 1.5 / 0.5 -> normalised to 1.0 / 0.333 then * limit
    assert out["left"] / out["right"] == pytest.approx(3.0)
    assert max(abs(v) for v in out.values()) <= 1.0


def test_mixer_limits(cfg):
    out = mix({"surge": 1.0, "yaw": 0.0, "heave": 1.0}, cfg.motors.thrusters, 0.5)
    lim = cfg.motors.thrusters["left"].limit
    assert out["left"] == pytest.approx(lim * 0.5)


# ---------------------------------------------------------------- outputs
def test_only_simulated_backend_exists():
    assert not create_output("simulated", ["a"]).is_physical
    with pytest.raises(ValueError):
        create_output("pwm", ["a"])


# ---------------------------------------------------------------- controller
@pytest.fixture
def ctl(cfg, pilot, clock):
    out = SimulatedMotorOutput(cfg.motors.thrusters.keys())
    c = MotorController(cfg.motors, cfg.input, out, pilot, StateStore(), clock=clock)
    c.on_start()
    return c


def run(ctl, clock, pilot, seconds, dt=0.02, **fields):
    for _ in range(int(seconds / dt)):
        if fields is not None:
            pilot.send(**fields)
        clock.advance(dt)
        ctl.step(dt)


def test_starts_disarmed_and_ignores_input(ctl, clock, pilot):
    run(ctl, clock, pilot, 1.0, axis_1=-1.0, axis_0=0.0, axis_3=0.0)
    assert ctl.state == MotorState.DISARMED
    assert all(v == 0 for v in ctl.output.last_written().values())


def test_arm_requires_neutral(ctl, clock, pilot):
    pilot.send(axis_1=-1.0)
    ctl.request_arm("test")
    ctl.step(0.02)
    assert not ctl.armed
    pilot.send(**NEUTRAL)
    ctl.request_arm("test")
    ctl.step(0.02)
    assert ctl.armed


def test_arm_requires_link(ctl):
    ctl.request_arm("test")
    ctl.step(0.02)
    assert not ctl.armed


def arm(ctl, clock, pilot):
    pilot.send(**NEUTRAL)
    ctl.request_arm("test")
    ctl.step(0.02)
    assert ctl.armed


def test_slew_rate_limits_change(ctl, clock, pilot, cfg):
    arm(ctl, clock, pilot)
    pilot.send(axis_1=-1.0, axis_0=0.0, axis_3=0.0)
    clock.advance(0.02)
    ctl.step(0.02)
    assert ctl.output.last_written()["left"] == pytest.approx(cfg.motors.slew_rate * 0.02)
    run(ctl, clock, pilot, 1.0, axis_1=-1.0, axis_0=0.0, axis_3=0.0)
    assert ctl.output.last_written()["left"] == pytest.approx(0.8 * 0.8)


def test_link_timeout_triggers_failsafe(ctl, clock, pilot, cfg):
    arm(ctl, clock, pilot)
    run(ctl, clock, pilot, 1.0, axis_1=-1.0, axis_0=0.0, axis_3=0.0)
    assert ctl.output.last_written()["left"] > 0.5
    # stop sending: after timeout the state is LINK_LOST and outputs ramp to 0
    for _ in range(int((cfg.motors.timeout_s + 1.0) / 0.02)):
        clock.advance(0.02)
        ctl.step(0.02)
    assert ctl.state == MotorState.LINK_LOST
    assert all(v == pytest.approx(0.0) for v in ctl.output.last_written().values())


def test_link_recovery_resumes_control(ctl, clock, pilot, cfg):
    arm(ctl, clock, pilot)
    clock.advance(cfg.motors.timeout_s + 0.1)
    ctl.step(0.02)
    assert ctl.state == MotorState.LINK_LOST
    run(ctl, clock, pilot, 0.1, **NEUTRAL)
    assert ctl.state == MotorState.ACTIVE


def test_estop_is_immediate_and_latched(ctl, clock, pilot):
    arm(ctl, clock, pilot)
    run(ctl, clock, pilot, 1.0, axis_1=-1.0, axis_0=0.0, axis_3=0.0)
    ctl.emergency_stop("test")
    # zero immediately, before the next cycle
    assert all(v == 0 for v in ctl.output.last_written().values())
    run(ctl, clock, pilot, 0.5, axis_1=-1.0, axis_0=0.0, axis_3=0.0)
    assert ctl.state == MotorState.ESTOP
    assert all(v == 0 for v in ctl.output.last_written().values())
    # release leaves the vehicle disarmed
    ctl.release_estop("test")
    run(ctl, clock, pilot, 0.2, axis_1=-1.0, axis_0=0.0, axis_3=0.0)
    assert ctl.state == MotorState.DISARMED
    assert all(v == 0 for v in ctl.output.last_written().values())


def test_estop_blocks_arming(ctl, clock, pilot):
    ctl.emergency_stop("test")
    pilot.send(**NEUTRAL)
    ctl.request_arm("test")
    ctl.step(0.02)
    assert not ctl.armed


def test_stop_ends_in_neutral(ctl, clock, pilot):
    arm(ctl, clock, pilot)
    run(ctl, clock, pilot, 1.0, axis_1=-1.0, axis_0=0.0, axis_3=0.0)
    ctl.on_stop()
    assert all(v == 0 for v in ctl.output.last_written().values())


class _Corr:
    def __init__(self, clock, value):
        self.clock, self.value = clock, value

    def corrections(self):
        return ({"surge": 0.0, "yaw": 0.0, "heave": self.value}, self.clock())


def test_corrections_applied_only_when_fresh(ctl, clock, pilot):
    arm(ctl, clock, pilot)
    ctl.correction_source = _Corr(clock, 0.5)
    run(ctl, clock, pilot, 1.0, **NEUTRAL)
    assert ctl.output.last_written()["vertical"] > 0.3

    class Stale:
        def corrections(self):
            return ({"heave": 0.5}, clock() - 10)

    ctl.correction_source = Stale()
    run(ctl, clock, pilot, 1.0, **NEUTRAL)
    assert ctl.output.last_written()["vertical"] == pytest.approx(0.0)


def test_corrections_never_applied_to_physical_output(ctl, clock, pilot):
    arm(ctl, clock, pilot)
    ctl.output.is_physical = True  # pretend
    ctl.correction_source = _Corr(clock, 0.5)
    run(ctl, clock, pilot, 1.0, **NEUTRAL)
    assert ctl.output.last_written()["vertical"] == pytest.approx(0.0)


def test_controller_buttons(cfg, pilot, clock):
    cfg.input.buttons = {"arm": "button_0", "emergency_stop": "button_1"}
    out = SimulatedMotorOutput(cfg.motors.thrusters.keys())
    c = MotorController(cfg.motors, cfg.input, out, pilot, StateStore(), clock=clock)
    pilot.send(button_0=True, **NEUTRAL)
    c.step(0.02)
    assert c.armed
    pilot.send(button_1=True, **NEUTRAL)
    c.step(0.02)
    assert c.estopped and not c.armed
