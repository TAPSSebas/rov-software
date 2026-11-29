"""Turn decoded UDP fields into normalised motion-axis commands.

Pure functions / plain objects, no threads, no I/O: easy to unit-test.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Mapping

from rov.config import InputConfig

AXES = ("surge", "yaw", "heave")


def clamp(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else x


def apply_deadzone(x: float, deadzone: float) -> float:
    """Zero inside the deadzone, then rescale so the output still reaches ±1."""
    ax = abs(x)
    if ax <= deadzone:
        return 0.0
    return math.copysign((ax - deadzone) / (1.0 - deadzone), x)


def apply_expo(x: float, expo: float) -> float:
    """Blend linear and cubic response. Keeps sign, keeps ±1 at the ends."""
    return (1.0 - expo) * x + expo * x * x * x


@dataclass
class PilotCommand:
    surge: float = 0.0
    yaw: float = 0.0
    heave: float = 0.0
    buttons: Dict[str, bool] = field(default_factory=dict)

    def axes(self) -> Dict[str, float]:
        return {"surge": self.surge, "yaw": self.yaw, "heave": self.heave}

    def is_neutral(self, threshold: float) -> bool:
        return all(abs(v) <= threshold for v in self.axes().values())


class InputMapper:
    def __init__(self, cfg: InputConfig) -> None:
        self.cfg = cfg

    def map(self, fields: Mapping[str, object]) -> PilotCommand:
        values: Dict[str, float] = {}
        for axis in AXES:
            mapping = self.cfg.axes.get(axis)
            raw = fields.get(mapping.field) if mapping else None
            # Missing or non-numeric field = 0 (safe), never "keep last value".
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                v = 0.0
            else:
                v = clamp(float(raw))
                if mapping.invert:
                    v = -v
                v = apply_expo(apply_deadzone(v, self.cfg.deadzone), self.cfg.expo)
            values[axis] = v

        buttons: Dict[str, bool] = {}
        for name, fld in self.cfg.buttons.items():
            if fld:
                buttons[name] = fields.get(fld) is True
        return PilotCommand(buttons=buttons, **values)
