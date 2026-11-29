"""Base class for long-running modules that own a background thread."""

from __future__ import annotations

import logging
import threading
import time
from typing import Optional


class Service:
    """A module with its own thread and a fixed-rate loop.

    Subclasses implement :meth:`step` (called ``rate_hz`` times per second)
    and optionally :meth:`on_start` / :meth:`on_stop`. An exception inside
    ``step`` is logged and the loop continues: one faulty module must never
    take down the others. Subclasses that must react to repeated faults
    (e.g. the motor controller) handle that themselves.
    """

    name = "service"

    def __init__(self, rate_hz: float) -> None:
        self.rate_hz = rate_hz
        self.log = logging.getLogger(f"rov.{self.name}")
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.loop_overruns = 0

    # -- lifecycle --------------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.on_start()
        self._thread = threading.Thread(target=self._run, name=self.name, daemon=True)
        self._thread.start()
        self.log.info("started (%.1f Hz)", self.rate_hz)

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)
        try:
            self.on_stop()
        finally:
            self.log.info("stopped")

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())

    # -- hooks ------------------------------------------------------------
    def on_start(self) -> None:  # pragma: no cover - default no-op
        pass

    def on_stop(self) -> None:  # pragma: no cover - default no-op
        pass

    def step(self, dt: float) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    # -- loop -------------------------------------------------------------
    def _run(self) -> None:
        period = 1.0 / self.rate_hz
        last = time.monotonic()
        next_tick = last
        while not self._stop.is_set():
            now = time.monotonic()
            dt = now - last
            last = now
            try:
                self.step(dt)
            except Exception:  # noqa: BLE001 - keep the loop alive, log it
                self.log.exception("error in step()")
            next_tick += period
            sleep = next_tick - time.monotonic()
            if sleep > 0:
                self._stop.wait(sleep)
            else:
                self.loop_overruns += 1
                next_tick = time.monotonic()
