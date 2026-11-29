"""Shared, thread-safe state store.

Every module *publishes* its latest status under its own topic name
("motors", "sensors", "udp", "camera", "stabilization", ...). Readers - most
importantly the web server - take immutable snapshots. Nobody reaches into
another module's internals.

This is deliberately a *latest-value* store, not a message queue: a slow
reader (e.g. a browser on a bad connection) can never back-pressure or block
the control loop. Writing is O(1) and holds the lock for microseconds.
"""

from __future__ import annotations

import copy
import threading
import time
from typing import Any, Dict


class StateStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: Dict[str, Dict[str, Any]] = {}
        self._stamps: Dict[str, float] = {}

    def publish(self, topic: str, value: Dict[str, Any]) -> None:
        """Replace the value of ``topic``. ``value`` must be JSON-serialisable."""
        with self._lock:
            self._data[topic] = value
            self._stamps[topic] = time.time()

    def get(self, topic: str) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data.get(topic, {}))

    def age(self, topic: str) -> float:
        """Seconds since ``topic`` was last published (inf if never)."""
        with self._lock:
            stamp = self._stamps.get(topic)
        return float("inf") if stamp is None else time.time() - stamp

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)
