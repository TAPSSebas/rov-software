"""Derive operator warnings from a state snapshot (pure function)."""

from __future__ import annotations

from typing import Any, Dict, List

LOW_SOC = 25.0
CRIT_SOC = 12.0
INTERNAL_TEMP_WARN = 55.0


def build_warnings(snap: Dict[str, Any]) -> List[Dict[str, str]]:
    w: List[Dict[str, str]] = []

    def add(level: str, code: str, text: str) -> None:
        w.append({"level": level, "code": code, "text": text})

    motors = snap.get("motors", {})
    if motors.get("estop"):
        add("critical", "estop", f"EMERGENCY STOP ({motors.get('estop_reason') or 'active'})")
    if motors.get("state") == "LINK_LOST":
        add("critical", "link_lost", "CONTROLLER LINK LOST - failsafe active")
    elif not motors.get("link_ok", False):
        add("warning", "no_link", "No controller packets")

    readings = snap.get("sensors", {}).get("readings", {})
    leak = readings.get("leak", {})
    if leak.get("status") == "ok" and (leak.get("value") or 0) >= 0.5:
        add("critical", "leak", "LEAK DETECTED")
    soc = readings.get("battery_soc", {})
    if soc.get("status") == "ok" and soc.get("value") is not None:
        if soc["value"] < CRIT_SOC:
            add("critical", "battery_critical", f"BATTERY CRITICAL {soc['value']:.0f}%")
        elif soc["value"] < LOW_SOC:
            add("warning", "battery_low", f"Battery low {soc['value']:.0f}%")
    t = readings.get("internal_temp", {})
    if t.get("status") == "ok" and (t.get("value") or 0) > INTERNAL_TEMP_WARN:
        add("warning", "hot", f"Internal temperature {t['value']:.0f} °C")
    for name, r in readings.items():
        if r.get("status") in ("invalid", "stale"):
            add("warning", f"sensor_{name}", f"Sensor {name}: {r['status'].upper()}")

    for hold in snap.get("stabilization", {}).get("holds", {}).values():
        msg = hold.get("message")
        if msg and msg.startswith("auto-disengaged"):
            add("warning", "hold_lost", f"{hold.get('channel', '').upper()} HOLD {msg}")

    cam = snap.get("camera", {})
    if cam and not cam.get("connected"):
        add("warning", "camera", f"Camera: {cam.get('error') or 'disconnected'}")

    if snap.get("system", {}).get("simulation"):
        add("info", "simulation", "SIMULATION MODE - no hardware")
    return w
