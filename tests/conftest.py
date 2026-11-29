import pytest

from rov.config import load_config


@pytest.fixture
def cfg():
    """Default config only (ignores config/local.yaml so tests are reproducible)."""
    return load_config(use_local=False)


class FakeClock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


class FakePilot:
    """Stands in for the UDP receiver."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self._latest = None

    def send(self, **fields):
        from rov.comms.protocol import DecodedPacket

        self._latest = (DecodedPacket(fields), self.clock())

    def latest(self):
        return self._latest


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def pilot(clock):
    return FakePilot(clock)
