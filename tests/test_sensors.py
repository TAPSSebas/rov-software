import time

import pytest

from rov.core.state import StateStore
from rov.sensors.base import Sample, SensorProvider, Status
from rov.sensors.derived import depth_from_pressure, soc_from_voltage
from rov.sensors.manager import SensorManager
from rov.sensors.serial_provider import ParseError, SerialProvider


class ListProvider(SensorProvider):
    name = "test"
    simulated = False

    def __init__(self):
        self.queue = []

    def start(self):
        pass

    def stop(self):
        pass

    def poll(self):
        out, self.queue = self.queue, []
        return out

    @property
    def connected(self):
        return True


@pytest.fixture
def mgr(cfg):
    p = ListProvider()
    m = SensorManager(cfg.sensors, [p], StateStore(), "li-ion", 4)
    return m, p


def test_unreported_channels_are_unavailable(mgr):
    m, _ = mgr
    m.step(0.05)
    r = m.reading("water_temp")
    assert r.status == Status.UNAVAILABLE and r.value is None and not r.usable


def test_valid_sample_ok(mgr):
    m, p = mgr
    p.queue.append(Sample("water_temp", 12.5, time.time()))
    m.step(0.05)
    r = m.reading("water_temp")
    assert r.usable and r.value == 12.5 and r.source == "test"


@pytest.mark.parametrize("value", [999.0, float("nan"), float("inf"), "12", True])
def test_invalid_samples_rejected(mgr, value):
    m, p = mgr
    p.queue.append(Sample("water_temp", value, time.time()))
    m.step(0.05)
    r = m.reading("water_temp")
    assert r.status == Status.INVALID and not r.usable and r.error


def test_unknown_channel_ignored(mgr):
    m, p = mgr
    p.queue.append(Sample("made_up", 1.0, time.time()))
    m.step(0.05)
    assert m.reading("made_up") is None
    assert m.rejected == 1


def test_stale_detection(mgr, cfg):
    m, p = mgr
    old = time.time() - cfg.sensors.channels["pressure"].stale_s - 0.5
    p.queue.append(Sample("pressure", 110000.0, old))
    m.step(0.05)
    assert m.reading("pressure").status == Status.STALE
    # derived depth inherits the problem and is not usable
    assert not m.reading("depth").usable


def test_depth_derived_from_pressure(mgr, cfg):
    m, p = mgr
    surface = cfg.sensors.depth.surface_pressure
    p.queue.append(Sample("pressure", surface + 997.0 * 9.80665 * 2.0, time.time()))
    m.step(0.05)
    assert m.reading("depth").value == pytest.approx(2.0, abs=1e-3)


def test_surface_calibration(mgr):
    m, p = mgr
    p.queue.append(Sample("pressure", 102000.0, time.time()))
    m.step(0.05)
    m.calibrate_surface()
    m.step(0.05)
    assert m.reading("depth").value == pytest.approx(0.0)


def test_calibration_refused_without_pressure(mgr):
    m, _ = mgr
    with pytest.raises(RuntimeError):
        m.calibrate_surface()


def test_soc_unavailable_without_battery_config(cfg):
    p = ListProvider()
    m = SensorManager(cfg.sensors, [p], StateStore(), None, None)
    p.queue.append(Sample("battery_voltage", 16.0, time.time()))
    m.step(0.05)
    assert m.reading("battery_soc").status == Status.UNAVAILABLE


def test_derived_helpers():
    assert depth_from_pressure(101325.0, 101325.0, 997.0) == 0.0
    assert soc_from_voltage(16.8, 4, "li-ion") == 100.0
    assert soc_from_voltage(12.0, 4, "li-ion") == 0.0
    assert 0 < soc_from_voltage(14.8, 4, "li-ion") < 100
    assert soc_from_voltage(14.8, 4, "unknown") is None


# ---------------------------------------------------------------- serial transport
class FakePort:
    def __init__(self, lines):
        self.lines = list(lines)
        self.closed = False

    def readline(self):
        if self.lines:
            return self.lines.pop(0)
        raise OSError("device unplugged")

    def close(self):
        self.closed = True


def test_serial_provider_parses_and_survives_bad_lines():
    def parser(line, t):
        k, v = line.split("=")
        if k != "water_temp":
            raise ParseError("unknown key")
        return [Sample(k, float(v), t)]

    port = FakePort([b"water_temp=12.0\n", b"\xff\xff\n", b"junk=1\n", b"water_temp=12.5\n"])
    sp = SerialProvider("t", "FAKE", 115200, parser, reconnect_interval_s=10, open_fn=lambda: port)
    sp.start()
    deadline = time.time() + 2
    samples = []
    while time.time() < deadline and len(samples) < 2:
        samples += list(sp.poll())
        time.sleep(0.01)
    sp.stop()
    assert [s.value for s in samples] == [12.0, 12.5]
    assert sp.lines_bad == 2
    assert port.closed  # disconnect detected and port closed
    assert not sp.connected
