"""UDP receiver for pilot commands from the surface PC.

Runs in its own thread. It only *receives, validates and stores* the latest
packet; it never touches motors. The motor controller polls
:meth:`UdpReceiver.latest` every control cycle and decides what to do -
including treating an old packet as "link lost".
"""

from __future__ import annotations

import logging
import socket
import threading
import time
from typing import Optional, Tuple

from rov.comms.protocol import DecodeError, DecodedPacket, get_decoder
from rov.config import UdpConfig
from rov.core.state import StateStore

log = logging.getLogger("rov.udp")

# If a new seq is lower than the last one by more than this, assume the
# surface script restarted (seq reset) instead of a reordered packet.
_SEQ_RESET_GAP = 1000
# Reordering only happens within a short window. If the last accepted packet
# is older than this, a lower seq means the sender restarted: resync to it.
_SEQ_RESYNC_S = 0.25


class UdpReceiver:
    name = "udp"

    def __init__(self, cfg: UdpConfig, store: StateStore) -> None:
        self.cfg = cfg
        self.store = store
        self.decode = get_decoder(cfg.protocol)
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._latest: Optional[Tuple[DecodedPacket, float]] = None
        self._last_seq: Optional[int] = None
        # statistics
        self.packets_ok = 0
        self.packets_bad = 0
        self.packets_rejected_source = 0
        self.packets_out_of_order = 0
        self.last_sender: Optional[str] = None
        self.last_error: Optional[str] = None
        self._rate_count = 0
        self._rate_t0 = time.monotonic()
        self.packet_rate = 0.0

    # -- public API ------------------------------------------------------
    def latest(self) -> Optional[Tuple[DecodedPacket, float]]:
        """Latest valid packet and its ``time.monotonic()`` receive time."""
        with self._lock:
            return self._latest

    def start(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.cfg.bind_host, self.cfg.port))
        sock.settimeout(0.1)
        self._sock = sock
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="udp", daemon=True)
        self._thread.start()
        log.info("listening on %s:%d (protocol=%s)", self.cfg.bind_host, self.cfg.port, self.cfg.protocol)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(1.0)
        if self._sock:
            self._sock.close()
        log.info("stopped")

    # -- internals -------------------------------------------------------
    def handle_datagram(self, data: bytes, addr: Tuple[str, int]) -> bool:
        """Validate and store one datagram. Returns True if accepted.

        Separated from the socket loop so it can be unit-tested directly.
        """
        host = addr[0]
        if self.cfg.allowed_sources and host not in self.cfg.allowed_sources:
            self.packets_rejected_source += 1
            return False
        if len(data) > self.cfg.max_packet_bytes:
            self.packets_bad += 1
            self.last_error = "packet too large"
            return False
        try:
            pkt = self.decode(data)
        except DecodeError as exc:
            self.packets_bad += 1
            self.last_error = str(exc)
            return False

        now = time.monotonic()
        if pkt.seq is not None and self._last_seq is not None:
            last_t = self._latest[1] if self._latest else 0.0
            recent = (now - last_t) < _SEQ_RESYNC_S
            if pkt.seq <= self._last_seq and (self._last_seq - pkt.seq) < _SEQ_RESET_GAP and recent:
                self.packets_out_of_order += 1
                return False
        self._last_seq = pkt.seq

        with self._lock:
            self._latest = (pkt, now)
        self.packets_ok += 1
        self._rate_count += 1
        self.last_sender = host
        return True

    def _run(self) -> None:
        assert self._sock is not None
        last_publish = 0.0
        while not self._stop.is_set():
            try:
                data, addr = self._sock.recvfrom(65535)
                self.handle_datagram(data, addr)
            except socket.timeout:
                pass
            except OSError as exc:
                if self._stop.is_set():
                    break
                self.last_error = str(exc)
                log.warning("socket error: %s", exc)
                time.sleep(0.1)

            now = time.monotonic()
            if now - self._rate_t0 >= 1.0:
                self.packet_rate = self._rate_count / (now - self._rate_t0)
                self._rate_count = 0
                self._rate_t0 = now
            if now - last_publish >= 0.2:
                self._publish(now)
                last_publish = now

    def _publish(self, now: float) -> None:
        latest = self.latest()
        age = None if latest is None else round(now - latest[1], 3)
        self.store.publish(
            "udp",
            {
                "port": self.cfg.port,
                "protocol": self.cfg.protocol,
                "last_packet_age_s": age,
                "packet_rate_hz": round(self.packet_rate, 1),
                "packets_ok": self.packets_ok,
                "packets_bad": self.packets_bad,
                "packets_rejected_source": self.packets_rejected_source,
                "packets_out_of_order": self.packets_out_of_order,
                "last_sender": self.last_sender,
                "last_error": self.last_error,
            },
        )
