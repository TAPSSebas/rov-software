"""Thruster mixer: motion axes (surge/yaw/heave) -> per-thruster output.

    raw_i = surge*g_surge_i + yaw*g_yaw_i + heave*g_heave_i

If any |raw_i| > 1 *within one group of coupled thrusters*, that group is
scaled down together so the ratio between them (and therefore the direction
of motion) is preserved instead of one motor clipping. Then per-thruster
``limit`` and the ``global_limit`` scale the result, and ``invert`` flips it
for reversed wiring / propellers.
"""

from __future__ import annotations

from typing import Dict, Mapping

from rov.config import ThrusterConfig
from rov.motors.input_mapping import clamp


def mix(
    axes: Mapping[str, float],
    thrusters: Mapping[str, ThrusterConfig],
    global_limit: float,
) -> Dict[str, float]:
    raw = {
        name: axes.get("surge", 0.0) * t.surge
        + axes.get("yaw", 0.0) * t.yaw
        + axes.get("heave", 0.0) * t.heave
        for name, t in thrusters.items()
    }

    # Horizontal thrusters (any surge/yaw gain) are normalised together;
    # pure-heave thrusters are independent of them.
    horizontal = [n for n, t in thrusters.items() if t.surge or t.yaw]
    peak = max((abs(raw[n]) for n in horizontal), default=0.0)
    if peak > 1.0:
        for n in horizontal:
            raw[n] /= peak

    out: Dict[str, float] = {}
    for name, t in thrusters.items():
        v = clamp(raw[name]) * t.limit * global_limit
        out[name] = -v if t.invert else v
    return out
