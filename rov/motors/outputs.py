"""Motor output backends.

The motor controller only talks to the :class:`MotorOutput` interface.
A physical ESC backend (PWM, DShot, I2C PWM board, ...) will be a new class
here once the ESC protocol, GPIO pins and arming sequence are confirmed.

SAFETY: :func:`create_output` refuses every backend except ``simulated``.
Adding a physical backend is a deliberate, reviewed code change - never a
config typo.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from typing import Dict, Iterable


class MotorOutput(ABC):
    #: True if this backend can move a real propeller.
    is_physical: bool = False
    name: str = "abstract"

    @abstractmethod
    def start(self) -> None:
        """Initialise hardware into the NEUTRAL (stopped) state."""

    @abstractmethod
    def write(self, values: Dict[str, float]) -> None:
        """Apply normalised values (-1..1) per thruster."""

    @abstractmethod
    def stop(self) -> None:
        """Command neutral and release hardware. Must be safe to call twice."""

    @abstractmethod
    def last_written(self) -> Dict[str, float]:
        """What was last sent to the outputs (for telemetry)."""


class SimulatedMotorOutput(MotorOutput):
    is_physical = False
    name = "simulated"

    def __init__(self, thrusters: Iterable[str]) -> None:
        self._names = list(thrusters)
        self._lock = threading.Lock()
        self._values = {n: 0.0 for n in self._names}
        self.write_count = 0

    def start(self) -> None:
        self.write({n: 0.0 for n in self._names})

    def write(self, values: Dict[str, float]) -> None:
        with self._lock:
            for n in self._names:
                self._values[n] = float(values.get(n, 0.0))
            self.write_count += 1

    def stop(self) -> None:
        self.write({n: 0.0 for n in self._names})

    def last_written(self) -> Dict[str, float]:
        with self._lock:
            return dict(self._values)


def create_output(backend: str, thrusters: Iterable[str]) -> MotorOutput:
    if backend == "simulated":
        return SimulatedMotorOutput(thrusters)
    raise ValueError(
        f"motor output backend '{backend}' is not implemented. Only 'simulated' "
        "exists until the ESC protocol and pin assignment are confirmed "
        "(docs/HARDWARE_QUESTIONS.md)."
    )
