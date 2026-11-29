"""Quantities calculated from other readings (depth, battery SoC)."""

from __future__ import annotations

from typing import Optional

G = 9.80665  # m/s²


def depth_from_pressure(pressure_pa: float, surface_pa: float, density: float) -> float:
    """Hydrostatic depth in metres: (P - P_surface) / (rho * g)."""
    return (pressure_pa - surface_pa) / (density * G)


# Rough resting (open-circuit) voltage per cell -> state of charge.
# Under load the voltage sags, so this is only an ESTIMATE. A coulomb counter
# (integrating current) will replace/augment it once current sensing exists.
_SOC_CURVES = {
    "li-ion": [(3.00, 0), (3.30, 5), (3.50, 12), (3.60, 20), (3.70, 38),
               (3.80, 58), (3.90, 72), (4.00, 84), (4.10, 94), (4.20, 100)],
    "lifepo4": [(2.50, 0), (3.00, 8), (3.15, 18), (3.20, 30), (3.25, 50),
                (3.30, 70), (3.35, 90), (3.40, 97), (3.60, 100)],
}
_SOC_CURVES["lipo"] = _SOC_CURVES["li-ion"]


def soc_from_voltage(pack_v: float, cells: int, chemistry: str) -> Optional[float]:
    curve = _SOC_CURVES.get(chemistry)
    if curve is None or cells <= 0:
        return None
    v = pack_v / cells
    if v <= curve[0][0]:
        return 0.0
    if v >= curve[-1][0]:
        return 100.0
    for (v0, s0), (v1, s1) in zip(curve, curve[1:]):
        if v0 <= v <= v1:
            return s0 + (s1 - s0) * (v - v0) / (v1 - v0)
    return None
