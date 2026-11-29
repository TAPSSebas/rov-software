"""Small signal filters for sensor inputs to control loops."""

from __future__ import annotations

from typing import Optional

from rov.stabilization.pid import wrap_error


class EmaFilter:
    """Exponential moving average. ``alpha`` = 1 means no filtering.

    With ``wrap`` set (e.g. 360 for heading) the filter averages the short
    way round, so 359° and 1° average to 0°, not 180°.
    """

    def __init__(self, alpha: float, wrap: Optional[float] = None) -> None:
        if not 0.0 < alpha <= 1.0:
            raise ValueError("alpha must be in (0, 1]")
        self.alpha = alpha
        self.wrap = wrap
        self.value: Optional[float] = None

    def reset(self) -> None:
        self.value = None

    def update(self, x: float) -> float:
        if self.value is None:
            self.value = x
        else:
            delta = wrap_error(x - self.value, self.wrap)
            self.value = self.value + self.alpha * delta
            if self.wrap:
                self.value %= self.wrap
        return self.value
