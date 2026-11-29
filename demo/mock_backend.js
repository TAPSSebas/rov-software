// Browser-only demo backend for the public GitHub Pages demo.
//
// The real HUD and sensor pages are used unchanged. This script is loaded
// BEFORE telemetry.js and replaces `WebSocket` and `fetch("/api/...")` with
// an in-browser simulation, so the pages behave as if a simulated ROV were
// connected. Nothing here is used by the real system on the Raspberry Pi.
//
// It mirrors the real safety logic in a simplified form: starts DISARMED,
// arming needs neutral sticks, E-STOP is immediate and latched, release
// leaves the vehicle disarmed. A scripted "demo pilot" moves the sticks.
"use strict";

(() => {
  const REPO_URL = "https://github.com/TAPSSebas/rov-software";
  const HZ = 20, DT = 1 / HZ;
  const LIMIT = 0.8 * 0.8;            // per-thruster limit x global limit (config defaults)
  const SLEW = 2.0;                   // per second
  const SURFACE_PA = 101325, RHO = 997, G = 9.80665;

  const CHANNELS = {
    battery_voltage: ["V", 0, 60], battery_current: ["A", -10, 120], internal_temp: ["°C", -20, 100],
    water_temp: ["°C", -5, 45], pressure: ["Pa", 50000, 3000000], heading: ["°", 0, 360],
    pitch: ["°", -90, 90], roll: ["°", -180, 180], accel_x: ["m/s²", -160, 160],
    accel_y: ["m/s²", -160, 160], accel_z: ["m/s²", -160, 160], gyro_z: ["°/s", -2000, 2000],
    leak: ["", 0, 1],
  };
  const HISTORY_KEYS = ["depth", "pressure", "battery_voltage", "battery_current", "battery_soc",
    "internal_temp", "water_temp", "heading", "pitch", "roll", "gyro_z", "accel_x", "accel_y", "accel_z"];

  // ------------------------------------------------------------------ state
  const v = { depth: 1.2, vz: 0, heading: 75, yawRate: 0, surge: 0, pitch: 0, roll: 0,
              soc: 0.93, current: 0.9, temp: 24 };
  const m = { state: "DISARMED", armed: false, estop: false, estopReason: null,
              out: { left: 0, right: 0, vertical: 0 }, target: { left: 0, right: 0, vertical: 0 },
              pilot: { surge: 0, yaw: 0, heave: 0 }, corr: { surge: 0, yaw: 0, heave: 0 }, events: [] };
  const holds = {
    depth: { engaged: false, overridden: false, channel: "depth", setpoint: null, measurement: null,
             output: 0, i: 0, lastMeas: null, message: null, kp: 0.6, ki: 0.08, kd: 0.35, lim: 0.6, ilim: 0.4 },
    heading: { engaged: false, overridden: false, channel: "heading", setpoint: null, measurement: null,
               output: 0, i: 0, lastMeas: null, message: null, kp: 0.015, ki: 0.001, kd: 0.008, lim: 0.4, ilim: 0.2 },
  };
  const history = {};
  let simT = 0, packets = 0, surfacePa = SURFACE_PA, readings = {};

  const now = () => Date.now() / 1000;
  const clamp = (x, lo = -1, hi = 1) => Math.max(lo, Math.min(hi, x));
  const wrap = (e) => ((e + 540) % 360) - 180;
  const noise = (s) => (Math.random() * 2 - 1) * s;
  function event(text) { m.events.push({ t: now(), text }); m.events = m.events.slice(-20); }

  // ------------------------------------------------------------------ demo pilot
  // 20 s cycle: 5 s neutral (time to arm), then gentle manoeuvres.
  function demoSticks(t) {
    const c = t % 20;
    if (c < 5) return { surge: 0, yaw: 0, heave: 0 };
    return {
      surge: 0.55 * Math.max(0, Math.sin((c - 5) * 0.35)),
      yaw: 0.45 * Math.sin((c - 5) * 0.5),
      heave: 0.35 * Math.sin((c - 5) * 0.25 + 1),
    };
  }

  // ------------------------------------------------------------------ one step
  function step(dt) {
    simT += dt;
    packets += 30 * dt;
    const pilot = demoSticks(simT);
    m.pilot = pilot;
    if (!m.armed && !m.estop && simT > 3 && simT < 3 + dt * 1.5) arm("demo pilot");

    m.state = m.estop ? "ESTOP" : m.armed ? "ACTIVE" : "DISARMED";
    const active = m.state === "ACTIVE";

    // stabilization (simplified copy of the real PID: clamped I, D on measurement)
    m.corr = { surge: 0, yaw: 0, heave: 0 };
    for (const [name, h] of Object.entries(holds)) {
      if (!h.engaged) { h.output = 0; continue; }
      const meas = name === "depth" ? v.depth : v.heading;
      h.measurement = meas;
      const axis = name === "depth" ? "heave" : "yaw";
      if (!active) { h.i = 0; h.lastMeas = null; h.output = 0; continue; }
      if (Math.abs(pilot[axis]) > 0.15) { h.overridden = true; h.setpoint = meas; h.i = 0; h.output = 0; continue; }
      if (h.overridden) { h.overridden = false; h.setpoint = meas; }
      const err = name === "heading" ? wrap(h.setpoint - meas) : h.setpoint - meas;
      const dMeas = h.lastMeas === null ? 0 : (name === "heading" ? wrap(meas - h.lastMeas) : meas - h.lastMeas) / dt;
      h.lastMeas = meas;
      h.i = clamp(h.i + h.ki * err * dt, -h.ilim, h.ilim);
      const out = clamp(h.kp * err + h.i - h.kd * dMeas, -h.lim, h.lim);
      h.output = name === "depth" ? -out : out;      // heave + is up
      m.corr[axis] += h.output;
    }

    // mixer + slew
    let target = { left: 0, right: 0, vertical: 0 };
    if (active) {
      const s = pilot.surge, y = pilot.yaw + m.corr.yaw, hv = pilot.heave + m.corr.heave;
      let l = s + y, r = s - y;
      const peak = Math.max(Math.abs(l), Math.abs(r), 1);
      target = { left: (l / peak) * LIMIT, right: (r / peak) * LIMIT, vertical: clamp(hv) * LIMIT };
    }
    m.target = target;
    for (const k of Object.keys(m.out)) {
      if (!active) { m.out[k] = 0; continue; }
      const d = clamp(target[k] - m.out[k], -SLEW * dt, SLEW * dt);
      m.out[k] += d;
    }

    // vehicle physics (same model as rov/simulation/vehicle.py)
    const { left, right, vertical } = m.out;
    const acc = -vertical * 0.6 - 0.03 - 1.2 * v.vz * Math.abs(v.vz) * 4;
    v.vz += acc * dt;
    v.depth += v.vz * dt;
    if (v.depth < 0) { v.depth = 0; v.vz = Math.max(v.vz, 0); }
    v.yawRate += (((left - right) / 2) * 60 - v.yawRate) * Math.min(1, 2.5 * dt);
    v.heading = (v.heading + v.yawRate * dt + 360) % 360;
    const prev = v.surge;
    v.surge += (((left + right) / 2) * 0.8 - v.surge) * Math.min(1, 1.5 * dt);
    const surgeAcc = (v.surge - prev) / dt;
    v.pitch += ((-surgeAcc * 8 + vertical * 3) - v.pitch) * Math.min(1, 2 * dt) + 0.4 * Math.sin(simT * 0.7) * dt;
    v.roll += ((v.yawRate * 0.05) - v.roll) * Math.min(1, 2 * dt) + 0.3 * Math.sin(simT * 0.9 + 1) * dt;
    const load = Math.abs(left) ** 1.5 + Math.abs(right) ** 1.5 + Math.abs(vertical) ** 1.5;
    v.current = 0.9 + 12 * load;
    v.soc = Math.max(0, v.soc - (v.current * dt) / 3600 / 10);
    v.temp += ((24 + v.current * 0.6) - v.temp) * 0.02 * dt;
  }

  // ------------------------------------------------------------------ readings
  function reading(name, unit, value) {
    return { channel: name, unit, value, status: "ok", timestamp: now(), source: "browser demo",
             simulated: true, error: null, age_s: 0.03 };
  }
  function socFromVoltage(pack) {
    const curve = [[3.0, 0], [3.3, 5], [3.5, 12], [3.6, 20], [3.7, 38], [3.8, 58], [3.9, 72], [4.0, 84], [4.1, 94], [4.2, 100]];
    const c = pack / 4;
    if (c <= curve[0][0]) return 0;
    if (c >= 4.2) return 100;
    for (let i = 0; i < curve.length - 1; i++) {
      const [v0, s0] = curve[i], [v1, s1] = curve[i + 1];
      if (c >= v0 && c <= v1) return s0 + ((s1 - s0) * (c - v0)) / (v1 - v0);
    }
    return null;
  }
  function makeReadings() {
    const volts = (3.3 + 0.9 * v.soc) * 4 - v.current * 0.015 + noise(0.02);
    const vals = {
      pressure: surfacePa + RHO * G * v.depth + noise(15), heading: (v.heading + noise(0.3) + 360) % 360,
      pitch: v.pitch + noise(0.2), roll: v.roll + noise(0.2), gyro_z: v.yawRate + noise(0.5),
      accel_x: noise(0.05), accel_y: noise(0.05), accel_z: G + noise(0.05),
      battery_voltage: volts, battery_current: v.current + noise(0.05),
      internal_temp: v.temp + noise(0.05), water_temp: 14 - 0.15 * v.depth + noise(0.03), leak: 0,
    };
    const r = {};
    for (const [k, [unit]] of Object.entries(CHANNELS)) r[k] = reading(k, unit, vals[k]);
    r.depth = reading("depth", "m", (vals.pressure - surfacePa) / (RHO * G));
    r.battery_soc = reading("battery_soc", "%", socFromVoltage(volts));
    readings = r;
  }

  function record() {
    const t = now();
    for (const k of HISTORY_KEYS) (history[k] = history[k] || []).push([t, readings[k] ? readings[k].value : null]);
    for (const [k, val] of Object.entries(m.out)) (history[`motor_${k}`] = history[`motor_${k}`] || []).push([t, val]);
    for (const s of Object.values(history)) while (s.length > 1200) s.shift();
  }

  // ------------------------------------------------------------------ telemetry
  function warnings() {
    const w = [];
    if (m.estop) w.push({ level: "critical", code: "estop", text: `EMERGENCY STOP (${m.estopReason})` });
    const soc = readings.battery_soc;
    if (soc && soc.value < 25) w.push({ level: "warning", code: "battery_low", text: `Battery low ${soc.value.toFixed(0)}%` });
    w.push({ level: "info", code: "simulation", text: "SIMULATION MODE - no hardware" });
    return w;
  }
  const r3 = (x) => Math.round(x * 1000) / 1000;
  const round = (o) => Object.fromEntries(Object.entries(o).map(([k, x]) => [k, r3(x)]));

  function telemetry() {
    const hs = {};
    for (const [k, h] of Object.entries(holds)) {
      hs[k] = { engaged: h.engaged, overridden: h.overridden, channel: h.channel, setpoint: h.setpoint,
                measurement: h.measurement, output: r3(h.output), p: null, i: r3(h.i), d: null, message: h.message };
    }
    return {
      type: "telemetry", server_time: now(),
      system: { simulation: true, motor_backend: "simulated", motor_physical: false, udp_protocol: "demo",
                stabilization_apply_allowed: true },
      motors: { state: m.state, armed: m.armed, estop: m.estop, estop_reason: m.estopReason, link_ok: true,
                link_age_s: 0.02, output_backend: "simulated", physical: false, pilot: round(m.pilot),
                corrections: round(m.corr), target: round(m.target), output: round(m.out), loop_overruns: 0,
                events: m.events.slice(-8) },
      sensors: { readings, providers: [{ name: "browser demo", connected: true, simulated: true }],
                 surface_pressure: surfacePa, water_density: RHO, rejected: 0 },
      stabilization: { apply_allowed: true, holds: hs, corrections: round(m.corr) },
      udp: { port: 5005, protocol: "demo pilot", last_packet_age_s: 0.02, packet_rate_hz: 30,
             packets_ok: Math.floor(packets), packets_bad: 0, packets_rejected_source: 0,
             packets_out_of_order: 0, last_sender: "demo pilot", last_error: null },
      camera: { source: "none", simulated: true, connected: false, error: null, fps: 0,
                recording: false, recording_supported: false, clients: 0 },
      warnings: warnings(),
    };
  }

  // ------------------------------------------------------------------ commands
  function arm(source) {
    if (m.armed) return "already armed";
    if (m.estop) { event(`arm refused (${source}): E-STOP is active`); throw new Error("E-STOP is active"); }
    const p = m.pilot;
    if (Math.max(Math.abs(p.surge), Math.abs(p.yaw), Math.abs(p.heave)) > 0.05) {
      event(`arm refused (${source}): sticks not neutral`);
      throw new Error("sticks not neutral - the demo pilot centres them for 5 s every 20 s");
    }
    m.armed = true;
    event(`armed by ${source}`);
    return "armed";
  }
  function command(cmd, args = {}) {
    switch (cmd) {
      case "estop":
        if (!m.estop) event(`EMERGENCY STOP by web ${args.reason || ""}`.trim());
        m.estop = true; m.armed = false; m.estopReason = `web: ${args.reason || ""}`;
        m.out = { left: 0, right: 0, vertical: 0 };
        return "emergency stop engaged";
      case "estop_release":
        if (m.estop) event("E-STOP released by web (still disarmed)");
        m.estop = false; m.estopReason = null;
        return "e-stop released - motors remain disarmed";
      case "arm": return arm("web") === "armed" ? "armed" : "already armed";
      case "disarm":
        if (m.armed) event("disarmed by web");
        m.armed = false;
        return "disarmed";
      case "hold_engage": case "hold_disengage": case "hold_setpoint": {
        const h = holds[args.hold];
        if (!h) throw new Error(`unknown hold '${args.hold}'`);
        if (cmd === "hold_disengage") { h.engaged = false; h.message = "disengaged by operator"; return `${args.hold} hold disengaged`; }
        h.setpoint = args.setpoint ?? (args.hold === "depth" ? v.depth : v.heading);
        h.engaged = true; h.overridden = false; h.i = 0; h.lastMeas = null; h.message = null;
        return `${args.hold} hold engaged`;
      }
      case "calibrate_surface":
        surfacePa = readings.pressure.value;
        return `surface pressure set to ${surfacePa.toFixed(0)} Pa`;
      default: throw new Error(`unknown command '${cmd}'`);
    }
  }
  function run(cmd, args) {
    try { return { ok: true, message: command(cmd, args) }; }
    catch (e) { return { ok: false, message: e.message }; }
  }

  // ------------------------------------------------------------------ warm up
  // Run 3 simulated minutes instantly so the graphs already have data.
  (function warmUp() {
    const start = now() - 180;
    for (let i = 0; i < 180 * HZ; i++) {
      step(DT);
      if (i % (HZ / 2) === 0) {
        makeReadings();
        const t = start + i * DT;
        for (const k of HISTORY_KEYS) (history[k] = history[k] || []).push([t, readings[k].value]);
        for (const [k, val] of Object.entries(m.out)) (history[`motor_${k}`] = history[`motor_${k}`] || []).push([t, val]);
      }
    }
    m.events = [{ t: now(), text: "browser demo started - no ROV connected" }];
  })();

  setInterval(() => { step(DT); makeReadings(); }, 1000 / HZ);
  setInterval(record, 500);
  makeReadings();

  // ------------------------------------------------------------------ fake WebSocket + fetch
  class DemoSocket {
    static CONNECTING = 0; static OPEN = 1; static CLOSING = 2; static CLOSED = 3;
    constructor() {
      this.readyState = 0;
      setTimeout(() => {
        this.readyState = 1;
        this.onopen && this.onopen();
        this._timer = setInterval(() => this._emit(telemetry()), 100);
      }, 150);
    }
    _emit(obj) { this.onmessage && this.onmessage({ data: JSON.stringify(obj) }); }
    send(text) {
      const msg = JSON.parse(text);
      setTimeout(() => this._emit({ type: "ack", id: msg.id, cmd: msg.cmd, ...run(msg.cmd, msg.args || {}) }), 20);
    }
    close() { clearInterval(this._timer); this.readyState = 3; this.onclose && this.onclose(); }
  }
  window.WebSocket = DemoSocket;

  const realFetch = window.fetch.bind(window);
  const json = (obj, status = 200) => Promise.resolve(new Response(JSON.stringify(obj), {
    status, headers: { "Content-Type": "application/json" } }));
  window.fetch = (url, opts = {}) => {
    const path = new URL(url, location.href).pathname;
    if (path.endsWith("/api/history")) return json(history);
    if (path.endsWith("/api/status")) return json(telemetry());
    if (path.endsWith("/api/config")) {
      const channels = Object.fromEntries(Object.entries(CHANNELS).map(([k, [unit, min, max]]) =>
        [k, { unit, min, max, stale_s: 1 }]));
      return json({ version: "demo", simulation: true, thrusters: ["left", "right", "vertical"], channels,
                    timeout_s: 0.5, telemetry_hz: 10, history_seconds: 600 });
    }
    const cmd = path.match(/\/api\/command\/([a-z_]+)$/);
    if (cmd) {
      const res = run(cmd[1], opts.body ? JSON.parse(opts.body) : {});
      return json(res, res.ok ? 200 : 400);
    }
    return realFetch(url, opts);
  };

  // ------------------------------------------------------------------ demo label
  document.addEventListener("DOMContentLoaded", () => {
    const bar = document.querySelector(".topbar .spacer");
    if (!bar) return;
    const tag = document.createElement("a");
    tag.href = REPO_URL;
    tag.target = "_blank";
    tag.rel = "noopener";
    tag.className = "badge sim demo-tag";
    tag.title = "This page runs entirely in your browser. No ROV is connected.";
    tag.textContent = "BROWSER DEMO · no ROV connected ↗";
    bar.before(tag);
  });
})();
