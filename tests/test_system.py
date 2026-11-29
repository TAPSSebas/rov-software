"""Config validation + full system in simulation mode via the HTTP/WS API."""

import json
import socket
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from rov.app import Rov
from rov.config import RovConfig, deep_merge, load_config
from rov.web.server import create_app


def test_default_config_is_safe(cfg):
    assert cfg.system.simulation is True
    assert cfg.motors.output_backend == "simulated"
    assert cfg.motors.failsafe.mode == "neutral"


def test_config_rejects_typos(cfg):
    data = cfg.model_dump()
    data["motors"]["slew_rat"] = 1.0
    with pytest.raises(ValidationError):
        RovConfig.model_validate(data)


def test_config_rejects_out_of_range(cfg):
    data = cfg.model_dump()
    data["motors"]["global_limit"] = 1.5
    with pytest.raises(ValidationError):
        RovConfig.model_validate(data)


def test_deep_merge():
    assert deep_merge({"a": {"b": 1, "c": 2}}, {"a": {"c": 3}}) == {"a": {"b": 1, "c": 3}}


def test_unknown_motor_backend_refuses_to_start():
    cfg = load_config(use_local=False, overrides={"motors": {"output_backend": "pwm"}})
    with pytest.raises(ValueError):
        Rov(cfg)


def _free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def system():
    port = _free_port()
    cfg = load_config(use_local=False, overrides={
        "udp": {"port": port, "bind_host": "127.0.0.1"},
        "camera": {"fps": 5},
    })
    rov = Rov(cfg)
    with TestClient(create_app(rov)) as client:
        yield rov, client, port


def _send(port, **fields):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.sendto(json.dumps(fields).encode(), ("127.0.0.1", port))
    s.close()


def _wait(pred, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def test_simulation_end_to_end(system):
    rov, client, port = system
    assert _wait(lambda: client.get("/api/status").json().get("sensors", {}).get("readings", {})
                 .get("depth", {}).get("status") == "ok")
    status = client.get("/api/status").json()
    assert status["system"]["simulation"] is True
    assert status["sensors"]["readings"]["depth"]["simulated"] is True
    assert status["motors"]["state"] == "DISARMED"
    assert any(w["code"] == "simulation" for w in status["warnings"])

    # arm via web (allowed only because backend is simulated)
    for _ in range(5):
        _send(port, axis_0=0.0, axis_1=0.0, axis_3=0.0)
        time.sleep(0.03)
    assert client.post("/api/command/arm").json()["ok"]
    assert _wait(lambda: rov.motors.armed)

    # drive forward
    end = time.time() + 1.0
    while time.time() < end:
        _send(port, axis_0=0.0, axis_1=-1.0, axis_3=0.0)
        time.sleep(0.03)
    assert rov.motor_output.last_written()["left"] > 0.3

    # stop sending -> link lost -> outputs ramp to zero
    assert _wait(lambda: rov.motors.state == "LINK_LOST", 2.0)
    assert _wait(lambda: all(abs(v) < 1e-6 for v in rov.motor_output.last_written().values()), 2.0)

    # e-stop over websocket
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "telemetry"
        ws.send_text(json.dumps({"id": 1, "cmd": "estop"}))
        for _ in range(50):
            msg = ws.receive_json()
            if msg["type"] == "ack":
                break
        assert msg["ok"]
    assert rov.motors.estopped and not rov.motors.armed


def test_web_cannot_set_thrust(system):
    _, client, _ = system
    r = client.post("/api/command/set_motor", json={"left": 1.0})
    assert r.status_code == 400


def test_history_and_video(system):
    _, client, _ = system
    time.sleep(1.2)
    h = client.get("/api/history?keys=depth").json()
    assert "depth" in h
    assert _wait(lambda: client.get("/video/snapshot.jpg").status_code == 200, 3.0)
    assert client.get("/video/snapshot.jpg").content[:2] == b"\xff\xd8"  # JPEG


def test_pages_served(system):
    _, client, _ = system
    assert "HUD" in client.get("/").text
    assert "Sensor" in client.get("/sensors").text
