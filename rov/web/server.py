"""FastAPI backend: pages, REST API, WebSocket telemetry, MJPEG stream.

The web layer is a *reader* of the state store plus a small set of safe
commands. It cannot set thruster values - there is no API for that.

Commands it may send to the motor controller:
    estop            always allowed (only makes things safer)
    estop_release    clears the latch; motors stay DISARMED
    disarm           always allowed
    arm              ONLY when the motor output backend is simulated
Stabilization commands (engage/disengage hold) only when corrections are
allowed to be applied, i.e. in simulation mode.

If every browser disconnects nothing changes: the motor controller keeps
running on UDP input and its own timeout.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from rov import __version__
from rov.app import Rov
from rov.core.history import History
from rov.web.warnings import build_warnings

log = logging.getLogger("rov.web")
STATIC = Path(__file__).parent / "static"

HISTORY_SENSORS = [
    "depth", "pressure", "battery_voltage", "battery_current", "battery_soc",
    "internal_temp", "water_temp", "heading", "pitch", "roll", "gyro_z",
    "accel_x", "accel_y", "accel_z",
]


class CommandError(Exception):
    pass


def create_app(rov: Rov, manage_lifecycle: bool = True) -> FastAPI:
    cfg = rov.cfg
    points = int(cfg.web.history_seconds * cfg.web.history_sample_hz)
    history = History(points)

    async def sample_history() -> None:
        period = 1.0 / cfg.web.history_sample_hz
        while True:
            snap = rov.store.snapshot()
            values: Dict[str, Any] = {}
            readings = snap.get("sensors", {}).get("readings", {})
            for k in HISTORY_SENSORS:
                r = readings.get(k)
                values[k] = r["value"] if r and r["status"] == "ok" else None
            for k, v in snap.get("motors", {}).get("output", {}).items():
                values[f"motor_{k}"] = v
            history.record(time.time(), values)
            await asyncio.sleep(period)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if manage_lifecycle:
            rov.start()
        task = asyncio.create_task(sample_history())
        try:
            yield
        finally:
            task.cancel()
            if manage_lifecycle:
                rov.stop()

    app = FastAPI(title="ROV control", version=__version__, lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    def telemetry() -> Dict[str, Any]:
        snap = rov.store.snapshot()
        snap["warnings"] = build_warnings(snap)
        snap["type"] = "telemetry"
        snap["server_time"] = time.time()
        return snap

    def run_command(cmd: str, args: Dict[str, Any]) -> str:
        m, st = rov.motors, rov.stabilizer
        if cmd == "estop":
            m.emergency_stop("web", str(args.get("reason", "")))
            return "emergency stop engaged"
        if cmd == "estop_release":
            m.release_estop("web")
            return "e-stop released - motors remain disarmed"
        if cmd == "disarm":
            m.disarm("web")
            return "disarmed"
        if cmd == "arm":
            if rov.motor_output.is_physical:
                raise CommandError("arming from the website is not allowed with physical motors")
            m.request_arm("web")
            return "arm requested (needs controller link and neutral sticks)"
        if cmd in ("hold_engage", "hold_disengage", "hold_setpoint"):
            hold = args.get("hold")
            if hold not in st.holds:
                raise CommandError(f"unknown hold '{hold}'")
            if not st.apply_allowed:
                raise CommandError("stabilization is only available in simulation mode")
            try:
                if cmd == "hold_engage":
                    st.engage(hold, args.get("setpoint"))
                    return f"{hold} hold engaged"
                if cmd == "hold_setpoint":
                    st.set_setpoint(hold, float(args["setpoint"]))
                    return f"{hold} setpoint {float(args['setpoint']):.2f}"
                st.disengage(hold, "disengaged by operator")
                return f"{hold} hold disengaged"
            except (RuntimeError, KeyError, TypeError, ValueError) as exc:
                raise CommandError(str(exc)) from None
        if cmd == "calibrate_surface":
            try:
                p = rov.sensors.calibrate_surface()
            except RuntimeError as exc:
                raise CommandError(str(exc)) from None
            return f"surface pressure set to {p:.0f} Pa"
        raise CommandError(f"unknown command '{cmd}'")

    # -- pages ---------------------------------------------------------
    @app.get("/", include_in_schema=False)
    def hud_page():
        return FileResponse(STATIC / "index.html")

    @app.get("/sensors", include_in_schema=False)
    def sensors_page():
        return FileResponse(STATIC / "sensors.html")

    # -- REST ----------------------------------------------------------
    @app.get("/api/status")
    def status():
        return telemetry()

    @app.get("/api/history")
    def get_history(keys: str = ""):
        wanted: List[str] = [k for k in keys.split(",") if k] or None  # type: ignore[assignment]
        return history.get(wanted)

    @app.get("/api/config")
    def get_config():
        return {
            "version": __version__,
            "simulation": cfg.system.simulation,
            "thrusters": list(cfg.motors.thrusters),
            "channels": {k: v.model_dump() for k, v in cfg.sensors.channels.items()},
            "timeout_s": cfg.motors.timeout_s,
            "telemetry_hz": cfg.web.telemetry_hz,
            "history_seconds": cfg.web.history_seconds,
        }

    @app.post("/api/command/{cmd}")
    def post_command(cmd: str, args: Dict[str, Any] | None = None):
        try:
            return {"ok": True, "message": run_command(cmd, args or {})}
        except CommandError as exc:
            return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)

    # -- video ---------------------------------------------------------
    @app.get("/video/stream.mjpg")
    def video_stream():
        cam = rov.camera
        if cam is None:
            raise HTTPException(503, "camera disabled")

        def frames():
            cam.clients += 1
            last = -1
            try:
                while True:
                    frame, fid = cam.wait_frame(last, timeout=1.0)
                    if frame is None or fid == last:
                        continue
                    last = fid
                    yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                           + str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n")
            finally:
                cam.clients -= 1

        return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame",
                                 headers={"Cache-Control": "no-store"})

    @app.get("/video/snapshot.jpg")
    def video_snapshot():
        cam = rov.camera
        if cam is None:
            raise HTTPException(503, "camera disabled")
        frame, _ = cam.wait_frame(-1, timeout=0.01)
        if frame is None:
            raise HTTPException(503, "no frame available")
        return Response(frame, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    # -- websocket -----------------------------------------------------
    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        await ws.accept()
        period = 1.0 / cfg.web.telemetry_hz

        async def sender():
            while True:
                await ws.send_text(json.dumps(telemetry()))
                await asyncio.sleep(period)

        send_task = asyncio.create_task(sender())
        try:
            while True:
                msg = await ws.receive_text()
                try:
                    data = json.loads(msg)
                    cmd = str(data.get("cmd", ""))
                    reply = {"type": "ack", "id": data.get("id"), "cmd": cmd, "ok": True,
                             "message": run_command(cmd, data.get("args") or {})}
                except CommandError as exc:
                    reply = {"type": "ack", "id": data.get("id"), "cmd": cmd, "ok": False, "message": str(exc)}
                except (json.JSONDecodeError, AttributeError):
                    reply = {"type": "ack", "ok": False, "message": "bad message"}
                await ws.send_text(json.dumps(reply))
        except WebSocketDisconnect:
            pass
        finally:
            send_task.cancel()

    return app
