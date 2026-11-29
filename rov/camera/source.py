"""Camera sources.

A camera source runs its own capture thread and keeps only the *latest*
JPEG frame. Streaming clients wait on a condition for the next frame, so any
number of browsers can watch without slowing capture down, and a camera
failure can never block or crash anything else (motor control does not even
know the camera exists).

Sources:
    OpenCvCamera     USB UVC camera via OpenCV (V4L2 on the Pi)
    SimulatedCamera  generated test pattern, clearly labelled SIMULATED
"""

from __future__ import annotations

import logging
import math
import threading
import time
from typing import Optional, Tuple

from rov.config import CameraConfig
from rov.core.state import StateStore

try:  # OpenCV is optional on the dev PC; required for real or simulated video
    import cv2  # type: ignore
    import numpy as np  # type: ignore
except Exception:  # noqa: BLE001
    cv2 = None
    np = None


class CameraSource:
    name = "camera"
    simulated = False

    def __init__(self, cfg: CameraConfig, store: StateStore) -> None:
        self.cfg = cfg
        self.store = store
        self.log = logging.getLogger("rov.camera")
        self._cond = threading.Condition()
        self._frame: Optional[bytes] = None
        self._frame_id = 0
        self._frame_time = 0.0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.connected = False
        self.error: Optional[str] = None
        self.actual_size: Optional[Tuple[int, int]] = None
        self.actual_fps = 0.0
        self.clients = 0

    # -- public ---------------------------------------------------------
    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run_wrapper, name="camera", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread:
            self._thread.join(2.0)

    def wait_frame(self, last_id: int, timeout: float = 1.0) -> Tuple[Optional[bytes], int]:
        """Block until a frame newer than ``last_id`` exists (or timeout)."""
        with self._cond:
            if self._frame_id == last_id:
                self._cond.wait(timeout)
            return self._frame, self._frame_id

    def status(self) -> dict:
        age = None if not self._frame_time else round(time.time() - self._frame_time, 2)
        return {
            "source": "simulated" if self.simulated else "opencv",
            "simulated": self.simulated,
            "connected": self.connected,
            "error": self.error,
            "device": str(self.cfg.device),
            "requested": f"{self.cfg.width}x{self.cfg.height}@{self.cfg.fps}",
            "actual_size": self.actual_size,
            "fps": round(self.actual_fps, 1),
            "frame_age_s": age,
            "clients": self.clients,
            "recording": False,
            "recording_supported": False,
        }

    # -- internals ------------------------------------------------------
    def _set_frame(self, jpeg: bytes) -> None:
        with self._cond:
            self._frame = jpeg
            self._frame_id += 1
            self._frame_time = time.time()
            self._cond.notify_all()

    def _run_wrapper(self) -> None:
        try:
            self._run()
        except Exception as exc:  # noqa: BLE001
            self.connected = False
            self.error = f"camera thread crashed: {exc}"
            self.log.exception("camera thread crashed")

    def _run(self) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def _publish(self) -> None:
        self.store.publish("camera", self.status())


class OpenCvCamera(CameraSource):
    def _open(self):
        dev = self.cfg.device
        backend = cv2.CAP_V4L2 if hasattr(cv2, "CAP_V4L2") and isinstance(dev, int) and _is_linux() else cv2.CAP_ANY
        cap = cv2.VideoCapture(dev, backend)
        if not cap.isOpened():
            cap.release()
            return None
        # Ask the camera for MJPG so USB bandwidth allows high resolutions.
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.cfg.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.cfg.height)
        cap.set(cv2.CAP_PROP_FPS, self.cfg.fps)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _run(self) -> None:
        if cv2 is None:
            self.error = "OpenCV not installed"
            self._publish()
            return
        params = [int(cv2.IMWRITE_JPEG_QUALITY), self.cfg.jpeg_quality]
        while not self._stop.is_set():
            cap = self._open()
            if cap is None:
                self.connected = False
                self.error = f"camera {self.cfg.device} not found"
                self._publish()
                self._stop.wait(self.cfg.reconnect_interval_s)
                continue
            self.connected, self.error = True, None
            self.log.info("camera %s opened", self.cfg.device)
            fails, n, t0 = 0, 0, time.monotonic()
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    fails += 1
                    if fails > 10:
                        self.error = "camera stopped delivering frames (disconnected?)"
                        self.log.warning(self.error)
                        break
                    time.sleep(0.05)
                    continue
                fails = 0
                self.actual_size = (frame.shape[1], frame.shape[0])
                ok, buf = cv2.imencode(".jpg", frame, params)
                if ok:
                    self._set_frame(buf.tobytes())
                n += 1
                if time.monotonic() - t0 >= 1.0:
                    self.actual_fps = n / (time.monotonic() - t0)
                    n, t0 = 0, time.monotonic()
                    self._publish()
            cap.release()
            self.connected = False
            self._publish()
            self._stop.wait(self.cfg.reconnect_interval_s)


class SimulatedCamera(CameraSource):
    """Animated test pattern. Uses a lower default size to save CPU."""

    simulated = True

    def _run(self) -> None:
        if cv2 is None:
            self.error = "OpenCV not installed - simulated video unavailable"
            self._publish()
            return
        w, h = min(self.cfg.width, 960), min(self.cfg.height, 540)
        self.actual_size = (w, h)
        fps = min(self.cfg.fps, 15)
        params = [int(cv2.IMWRITE_JPEG_QUALITY), self.cfg.jpeg_quality]
        # static gradient background (deep-water blue/green)
        y = np.linspace(0, 1, h, dtype=np.float32)[:, None]
        base = np.zeros((h, w, 3), dtype=np.uint8)
        base[..., 0] = (70 - 45 * y).astype(np.uint8)   # B
        base[..., 1] = (60 - 40 * y).astype(np.uint8)   # G
        base[..., 2] = (18 - 12 * y).astype(np.uint8)   # R
        self.connected = True
        t0 = time.monotonic()
        last_pub = 0.0
        while not self._stop.is_set():
            t = time.monotonic() - t0
            img = base.copy()
            # drifting "particles"
            for i in range(40):
                px = int((i * 97 + t * (8 + i % 5) * 3) % w)
                py = int((i * 53 + math.sin(t * 0.5 + i) * 20 + t * 4) % h)
                cv2.circle(img, (px, py), 1 + i % 3, (120, 130, 90), -1)
            # grid
            for gx in range(0, w, 80):
                cv2.line(img, (gx, 0), (gx, h), (55, 60, 25), 1)
            for gy in range(0, h, 80):
                cv2.line(img, (0, gy), (w, gy), (55, 60, 25), 1)
            text = "SIMULATED CAMERA"
            cv2.putText(img, text, (w // 2 - 170, h // 2), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 190, 255), 2, cv2.LINE_AA)
            cv2.putText(img, time.strftime("%H:%M:%S"), (w // 2 - 60, h // 2 + 40),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 190, 255), 1, cv2.LINE_AA)
            ok, buf = cv2.imencode(".jpg", img, params)
            if ok:
                self._set_frame(buf.tobytes())
            self.actual_fps = fps
            if t - last_pub > 1.0:
                self._publish()
                last_pub = t
            self._stop.wait(1.0 / fps)


def _is_linux() -> bool:
    import sys

    return sys.platform.startswith("linux")


def create_camera(cfg: CameraConfig, store: StateStore, simulation: bool) -> CameraSource:
    use_sim = cfg.source == "simulated" or (cfg.source == "auto" and simulation)
    return SimulatedCamera(cfg, store) if use_sim else OpenCvCamera(cfg, store)
