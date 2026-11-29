"""In-memory time-series ring buffer for dashboard graphs."""

from __future__ import annotations

import threading
from collections import deque
from typing import Deque, Dict, Iterable, List, Optional, Tuple


class History:
    def __init__(self, max_points: int) -> None:
        self.max_points = max_points
        self._lock = threading.Lock()
        self._series: Dict[str, Deque[Tuple[float, Optional[float]]]] = {}

    def record(self, t: float, values: Dict[str, Optional[float]]) -> None:
        """``None`` values are stored as gaps (sensor unavailable/invalid)."""
        with self._lock:
            for key, v in values.items():
                series = self._series.get(key)
                if series is None:
                    series = self._series[key] = deque(maxlen=self.max_points)
                series.append((round(t, 2), None if v is None else round(float(v), 4)))

    def get(self, keys: Optional[Iterable[str]] = None) -> Dict[str, List[Tuple[float, Optional[float]]]]:
        with self._lock:
            wanted = self._series.keys() if keys is None else keys
            return {k: list(self._series[k]) for k in wanted if k in self._series}
