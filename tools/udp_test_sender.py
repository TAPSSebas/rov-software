"""Send test pilot packets to the ROV over UDP (provisional json_v0 format).

This is a TEST TOOL, not the surface controller. It lets you exercise the
UDP link, the failsafe timeout and the simulator without a PS4 controller.

    python tools/udp_test_sender.py                     # scripted pattern to localhost
    python tools/udp_test_sender.py --host 192.168.1.50 # to the Pi
    python tools/udp_test_sender.py --pattern neutral   # sticks centred
    python tools/udp_test_sender.py --pygame            # real gamepad via pygame

Field names follow pygame indices (axis_0, axis_1, ..., button_0, ...), which
is what config/default.yaml maps by default.
"""

from __future__ import annotations

import argparse
import json
import math
import socket
import time


def pattern_values(name: str, t: float) -> dict:
    if name == "neutral":
        return {"axis_0": 0.0, "axis_1": 0.0, "axis_3": 0.0}
    if name == "dive":
        # 6 s neutral (time to arm), then down, then neutral
        heave = 0.0 if t < 6 else (0.7 if (t % 20) < 8 else 0.0)  # axis_3 + = stick down = dive
        return {"axis_0": 0.0, "axis_1": 0.0, "axis_3": heave}
    # "demo": neutral first so the vehicle can be armed, then gentle motion
    if t < 6:
        return {"axis_0": 0.0, "axis_1": 0.0, "axis_3": 0.0}
    return {
        "axis_0": round(0.5 * math.sin(t * 0.4), 3),
        "axis_1": round(-0.6 * max(0.0, math.sin(t * 0.25)), 3),
        "axis_3": round(0.4 * math.sin(t * 0.15), 3),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5005)
    ap.add_argument("--rate", type=float, default=30.0, help="packets per second")
    ap.add_argument("--pattern", default="demo", choices=["demo", "neutral", "dive"])
    ap.add_argument("--pygame", action="store_true", help="read a real gamepad with pygame")
    args = ap.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    js = None
    if args.pygame:
        import pygame  # noqa: PLC0415

        pygame.init()
        pygame.joystick.init()
        if pygame.joystick.get_count() == 0:
            raise SystemExit("no joystick found")
        js = pygame.joystick.Joystick(0)
        js.init()
        print(f"using {js.get_name()}")

    seq, t0 = 0, time.monotonic()
    print(f"sending to {args.host}:{args.port} at {args.rate:.0f} Hz - Ctrl+C to stop")
    try:
        while True:
            t = time.monotonic() - t0
            if js is not None:
                import pygame  # noqa: PLC0415

                pygame.event.pump()
                values = {f"axis_{i}": round(js.get_axis(i), 3) for i in range(js.get_numaxes())}
                values.update({f"button_{i}": bool(js.get_button(i)) for i in range(js.get_numbuttons())})
            else:
                values = pattern_values(args.pattern, t)
            values["seq"] = seq
            sock.sendto(json.dumps(values).encode(), (args.host, args.port))
            seq += 1
            time.sleep(1.0 / args.rate)
    except KeyboardInterrupt:
        print("\nstopped - the ROV should enter LINK_LOST failsafe within the timeout")


if __name__ == "__main__":
    main()
