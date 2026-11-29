"""Motor controller - the single owner of thruster outputs.

Runs at a fixed rate in its own thread, completely independent of the web
server and the browser. Every cycle it:

1. reads the latest pilot packet from the pilot source (UDP receiver),
2. decides the safety state (E-STOP > DISARMED > LINK LOST > ACTIVE),
3. computes target outputs (mixer + optional stabilization correction),
4. rate-limits the change (smooth transitions) - except E-STOP, which is
   immediate,
5. writes the outputs and publishes telemetry.

Priority order (highest first) - see docs/ARCHITECTURE.md "Safety":
    ESTOP     latched, all outputs 0 immediately, disarms. Needs explicit release.
    DISARMED  all outputs 0. Arming needs link OK + neutral sticks.
    LINK_LOST no valid packet for ``timeout_s``: configured failsafe target.
    ACTIVE    normal pilot control.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Dict, Optional, Protocol, Tuple

from rov.comms.protocol import DecodedPacket
from rov.config import InputConfig, MotorConfig
from rov.core.service import Service
from rov.core.state import StateStore
from rov.motors.input_mapping import AXES, InputMapper, PilotCommand
from rov.motors.mixer import mix
from rov.motors.outputs import MotorOutput

CORRECTION_MAX_AGE_S = 0.5


class PilotSource(Protocol):
    def latest(self) -> Optional[Tuple[DecodedPacket, float]]: ...


class CorrectionSource(Protocol):
    def corrections(self) -> Optional[Tuple[Dict[str, float], float]]: ...


class MotorState:
    ESTOP = "ESTOP"
    DISARMED = "DISARMED"
    LINK_LOST = "LINK_LOST"
    ACTIVE = "ACTIVE"


class MotorController(Service):
    name = "motors"

    def __init__(
        self,
        cfg: MotorConfig,
        input_cfg: InputConfig,
        output: MotorOutput,
        pilot: PilotSource,
        store: StateStore,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(cfg.loop_hz)
        self.cfg = cfg
        self.output = output
        self.pilot = pilot
        self.store = store
        self.clock = clock
        self.mapper = InputMapper(input_cfg)
        self.correction_source: Optional[CorrectionSource] = None

        self._lock = threading.Lock()
        self._estop = False
        self._estop_reason: Optional[str] = None
        self._armed = False
        self._arm_request: Optional[str] = None
        self._last_buttons: Dict[str, bool] = {}
        self._current = {n: 0.0 for n in cfg.thrusters}
        self._pilot_cmd = PilotCommand()
        self.state = MotorState.DISARMED
        self.events: list = []  # recent human-readable events (bounded)

    # -- commands (thread-safe, callable from any module) ---------------
    def emergency_stop(self, source: str, reason: str = "") -> None:
        """Latch E-STOP. Takes effect immediately, not on the next cycle."""
        with self._lock:
            already = self._estop
            self._estop = True
            self._armed = False
            self._estop_reason = f"{source}: {reason}" if reason else source
            self._current = {n: 0.0 for n in self.cfg.thrusters}
        self.output.write(dict(self._current))
        if not already:
            self._event(f"EMERGENCY STOP by {source} {reason}".strip())
            self.log.warning("EMERGENCY STOP (%s)", self._estop_reason)

    def release_estop(self, source: str) -> None:
        """Clear the E-STOP latch. Motors stay DISARMED until re-armed."""
        with self._lock:
            if not self._estop:
                return
            self._estop = False
            self._estop_reason = None
        self._event(f"E-STOP released by {source} (still disarmed)")
        self.log.warning("E-STOP released by %s", source)

    def request_arm(self, source: str) -> None:
        with self._lock:
            self._arm_request = source

    def disarm(self, source: str) -> None:
        with self._lock:
            was = self._armed
            self._armed = False
        if was:
            self._event(f"disarmed by {source}")

    def pilot_axes(self) -> Dict[str, float]:
        """Latest pilot axes after deadzone/expo (used by stabilization)."""
        with self._lock:
            return self._pilot_cmd.axes()

    @property
    def estopped(self) -> bool:
        return self._estop

    @property
    def armed(self) -> bool:
        return self._armed

    # -- lifecycle ------------------------------------------------------
    def on_start(self) -> None:
        self.output.start()  # neutral

    def on_stop(self) -> None:
        # Safe shutdown: always end in neutral, regardless of state.
        self._current = {n: 0.0 for n in self.cfg.thrusters}
        self.output.stop()

    # -- control cycle --------------------------------------------------
    def step(self, dt: float) -> None:
        now = self.clock()
        latest = self.pilot.latest()
        link_ok = latest is not None and (now - latest[1]) <= self.cfg.timeout_s
        cmd = self.mapper.map(latest[0].fields) if link_ok else PilotCommand()

        self._handle_buttons(cmd, link_ok)
        self._handle_arm_request(cmd, link_ok)

        with self._lock:
            self._pilot_cmd = cmd
            estop, armed = self._estop, self._armed

        if estop:
            state = MotorState.ESTOP
        elif not armed:
            state = MotorState.DISARMED
        elif not link_ok:
            state = MotorState.LINK_LOST
        else:
            state = MotorState.ACTIVE
        if state != self.state:
            self._event(f"state {self.state} -> {state}")
            self.state = state

        corrections = {a: 0.0 for a in AXES}
        if state in (MotorState.ESTOP, MotorState.DISARMED):
            target = {n: 0.0 for n in self.cfg.thrusters}
        elif state == MotorState.LINK_LOST:
            target = self._failsafe_target()
        else:
            corrections = self._fresh_corrections(now)
            axes = {a: cmd.axes()[a] + corrections[a] for a in AXES}
            target = mix(axes, self.cfg.thrusters, self.cfg.global_limit)

        if state in (MotorState.ESTOP, MotorState.DISARMED):
            new = target  # immediate zero
        else:
            new = self._slew(target, dt)

        with self._lock:
            if self._estop:  # E-STOP may have arrived during this cycle
                new = {n: 0.0 for n in self.cfg.thrusters}
            self._current = new
        self.output.write(new)
        self._publish(state, cmd, corrections, target, link_ok, latest, now)

    # -- helpers ---------------------------------------------------------
    def _handle_buttons(self, cmd: PilotCommand, link_ok: bool) -> None:
        if not link_ok:
            self._last_buttons = {}
            return
        rising = {k for k, v in cmd.buttons.items() if v and not self._last_buttons.get(k)}
        self._last_buttons = dict(cmd.buttons)
        if "emergency_stop" in rising:
            self.emergency_stop("controller", "button")
        if "disarm" in rising:
            self.disarm("controller")
        if "arm" in rising:
            self.request_arm("controller")

    def _handle_arm_request(self, cmd: PilotCommand, link_ok: bool) -> None:
        with self._lock:
            source, self._arm_request = self._arm_request, None
        if source is None or self._armed:
            return
        reason = None
        if self._estop:
            reason = "E-STOP is active"
        elif not link_ok:
            reason = "no controller link"
        elif self.cfg.require_neutral_to_arm and not cmd.is_neutral(self.cfg.neutral_threshold):
            reason = "sticks not neutral"
        if reason:
            self._event(f"arm refused ({source}): {reason}")
            return
        with self._lock:
            self._armed = True
        self._event(f"armed by {source}")
        self.log.warning("ARMED by %s (output=%s)", source, self.output.name)

    def _failsafe_target(self) -> Dict[str, float]:
        target = {n: 0.0 for n in self.cfg.thrusters}
        if self.cfg.failsafe.mode == "vertical_hold":
            for n, t in self.cfg.thrusters.items():
                if t.heave and not (t.surge or t.yaw):
                    target[n] = self.cfg.failsafe.vertical_output
        return target

    def _fresh_corrections(self, now: float) -> Dict[str, float]:
        zero = {a: 0.0 for a in AXES}
        if self.correction_source is None or self.output.is_physical:
            # HARD RULE: automatic control is never applied to physical motors
            # in this development phase.
            return zero
        got = self.correction_source.corrections()
        if got is None or now - got[1] > CORRECTION_MAX_AGE_S:
            return zero
        return {a: float(got[0].get(a, 0.0)) for a in AXES}

    def _slew(self, target: Dict[str, float], dt: float) -> Dict[str, float]:
        max_step = self.cfg.slew_rate * max(dt, 0.0)
        out = {}
        for n, tgt in target.items():
            cur = self._current.get(n, 0.0)
            delta = tgt - cur
            if delta > max_step:
                delta = max_step
            elif delta < -max_step:
                delta = -max_step
            out[n] = cur + delta
        return out

    def _event(self, text: str) -> None:
        self.events.append({"t": time.time(), "text": text})
        del self.events[:-20]

    def _publish(self, state, cmd, corrections, target, link_ok, latest, now) -> None:
        self.store.publish(
            "motors",
            {
                "state": state,
                "armed": self._armed,
                "estop": self._estop,
                "estop_reason": self._estop_reason,
                "link_ok": link_ok,
                "link_age_s": None if latest is None else round(now - latest[1], 3),
                "output_backend": self.output.name,
                "physical": self.output.is_physical,
                "pilot": {k: round(v, 3) for k, v in cmd.axes().items()},
                "corrections": {k: round(v, 3) for k, v in corrections.items()},
                "target": {k: round(v, 3) for k, v in target.items()},
                "output": {k: round(v, 3) for k, v in self._current.items()},
                "loop_overruns": self.loop_overruns,
                "events": self.events[-8:],
            },
        )
