"""Generic serial (USB/UART) sensor provider for Arduino / ESP32 boards.

This handles the *transport*: opening the port, reading lines in a
background thread, detecting disconnects and reconnecting. It does NOT
define a message format. Each board gets a *parser* - a function that turns
one received line into zero or more :class:`Sample` objects - registered with
:func:`register_parser`.

No parser is shipped yet because the board firmware and its message format
have not been decided (docs/HARDWARE_QUESTIONS.md). A recommended format is
proposed in docs/PROTOCOL.md for when the firmware is written.

Requires ``pyserial`` (imported lazily so the rest of the system works
without it).
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Callable, Dict, Iterable, List, Optional

from rov.sensors.base import Sample, SensorProvider

Parser = Callable[[str, float], List[Sample]]
_PARSERS: Dict[str, Parser] = {}


class ParseError(ValueError):
    pass


def register_parser(name: str) -> Callable[[Parser], Parser]:
    def wrap(fn: Parser) -> Parser:
        _PARSERS[name] = fn
        return fn

    return wrap


def get_parser(name: str) -> Parser:
    try:
        return _PARSERS[name]
    except KeyError:
        raise ValueError(f"unknown serial parser '{name}'") from None


class SerialProvider(SensorProvider):
    simulated = False

    def __init__(
        self,
        name: str,
        port: str,
        baud: int,
        parser: Parser,
        reconnect_interval_s: float = 2.0,
        timeout_s: float = 2.0,
        open_fn: Optional[Callable[[], object]] = None,
    ) -> None:
        self.name = name
        self.port = port
        self.baud = baud
        self.parser = parser
        self.reconnect_interval_s = reconnect_interval_s
        self.timeout_s = timeout_s  # no line for this long = disconnected
        self._open_fn = open_fn or self._open_pyserial
        self.log = logging.getLogger(f"rov.sensors.{name}")
        self._queue: "queue.Queue[Sample]" = queue.Queue(maxsize=1000)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_line = 0.0
        self._port_open = False
        self.lines_ok = 0
        self.lines_bad = 0
        self.last_error: Optional[str] = None

    def _open_pyserial(self):
        import serial  # pyserial

        return serial.Serial(self.port, self.baud, timeout=0.2)

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=f"serial-{self.name}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(1.0)

    @property
    def connected(self) -> bool:
        return self._port_open and (time.monotonic() - self._last_line) < self.timeout_s

    def poll(self) -> Iterable[Sample]:
        out = []
        while True:
            try:
                out.append(self._queue.get_nowait())
            except queue.Empty:
                return out

    def status(self) -> dict:
        s = super().status()
        s.update(port=self.port, lines_ok=self.lines_ok, lines_bad=self.lines_bad, last_error=self.last_error)
        return s

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                dev = self._open_fn()
            except Exception as exc:  # noqa: BLE001 - port absent, permission, ...
                self._port_open = False
                self.last_error = f"open failed: {exc}"
                self._stop.wait(self.reconnect_interval_s)
                continue
            self._port_open = True
            self._last_line = time.monotonic()
            self.log.info("opened %s @ %d", self.port, self.baud)
            try:
                self._read_loop(dev)
            except Exception as exc:  # noqa: BLE001 - unplugged cable etc.
                self.last_error = f"read failed: {exc}"
                self.log.warning("%s: %s - reconnecting", self.port, exc)
            finally:
                self._port_open = False
                try:
                    dev.close()
                except Exception:  # noqa: BLE001
                    pass
            self._stop.wait(self.reconnect_interval_s)

    def _read_loop(self, dev) -> None:
        while not self._stop.is_set():
            raw = dev.readline()
            if not raw:
                continue
            self._last_line = time.monotonic()
            try:
                line = raw.decode("ascii", errors="strict").strip()
                if not line:
                    continue
                for sample in self.parser(line, time.time()):
                    try:
                        self._queue.put_nowait(sample)
                    except queue.Full:
                        pass  # manager is behind; newest data will follow
                self.lines_ok += 1
            except (UnicodeDecodeError, ParseError, ValueError) as exc:
                self.lines_bad += 1
                self.last_error = f"bad line: {exc}"
