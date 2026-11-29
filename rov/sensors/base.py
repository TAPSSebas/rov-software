"""Common sensor interface.

Vocabulary
----------
channel   A single physical quantity with a fixed name and unit
          ("pressure", "heading", "battery_voltage", ...). Channels are
          declared in config ``sensors.channels`` with their valid range.
provider  Something that produces samples for one or more channels: a serial
          link to an Arduino/ESP32, an I2C sensor, or the simulator.
sample    (channel, value, timestamp) produced by a provider. Raw, unchecked.
reading   A validated sample + status, owned by the SensorManager.

To add new hardware later, write a new provider (or a parser for the serial
provider) - the manager, the stabilization and the web interface do not
change.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from typing import Iterable, Optional


class Status:
    OK = "ok"                 # valid and fresh
    STALE = "stale"           # was valid, but too old
    INVALID = "invalid"       # last sample failed validation
    UNAVAILABLE = "unavailable"  # never received (sensor not fitted / not connected)


@dataclass(frozen=True)
class Sample:
    channel: str
    value: float
    timestamp: float  # time.time() at measurement (or receipt, if unknown)


@dataclass
class Reading:
    channel: str
    unit: str
    value: Optional[float]
    status: str
    timestamp: Optional[float]
    source: Optional[str]       # provider name
    simulated: bool
    error: Optional[str] = None

    @property
    def usable(self) -> bool:
        """Only OK readings may feed control loops."""
        return self.status == Status.OK and self.value is not None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["age_s"] = None if self.timestamp is None else round(time.time() - self.timestamp, 3)
        return d


class SensorProvider(ABC):
    #: unique name, appears in the UI and logs
    name: str = "provider"
    #: True for any provider that produces fake data
    simulated: bool = False

    @abstractmethod
    def start(self) -> None:
        """Open connections. Must not raise if the device is absent - report
        it through :attr:`connected` instead and retry later."""

    @abstractmethod
    def stop(self) -> None: ...

    @abstractmethod
    def poll(self) -> Iterable[Sample]:
        """Return samples received since the last call. Must not block."""

    @property
    @abstractmethod
    def connected(self) -> bool: ...

    def status(self) -> dict:
        return {"name": self.name, "connected": self.connected, "simulated": self.simulated}
