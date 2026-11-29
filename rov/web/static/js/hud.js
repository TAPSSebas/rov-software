// Pilot HUD: side panels + canvas overlay (heading tape, depth tape,
// attitude ladder) drawn over the live camera image.
"use strict";

const COLORS = { green: "#3cff8f", cyan: "#38d9ff", amber: "#ffb627", red: "#ff4141", dim: "#4d6b68" };
let T = null;            // latest telemetry
let shown = { heading: null, pitch: 0, roll: 0 };  // smoothed values for drawing
let depthHist = [];      // for vertical speed
let videoOk = true;      // MJPEG <img> currently loading fine

bindTopbar();
Telemetry.subscribe(onTelemetry);

// ------------------------------------------------------------------ panels
function rd(name) { return T && T.sensors && T.sensors.readings ? T.sensors.readings[name] : null; }

function onTelemetry(t) {
  T = t;
  const m = t.motors || {};
  const sb = document.getElementById("state-badge");
  sb.textContent = m.state || "----";
  sb.className = "badge " + ({ ACTIVE: "live", ESTOP: "bad", LINK_LOST: "bad" }[m.state] || "off");

  // power
  const soc = rd("battery_soc"), v = rd("battery_voltage"), a = rd("battery_current");
  setText("batt-pct", Fmt.reading(soc, 0), Fmt.statusClass(soc) || (soc && soc.value < 25 ? "warn" : ""));
  const bar = document.getElementById("batt-bar");
  bar.style.width = soc && soc.status === "ok" ? `${soc.value}%` : "0";
  bar.style.background = soc && soc.value < 25 ? COLORS.amber : COLORS.green;
  setText("batt-v", unit(v, 2, "V"), Fmt.statusClass(v));
  setText("batt-a", unit(a, 1, "A"), Fmt.statusClass(a));
  document.getElementById("batt-sim").innerHTML = v && v.simulated ? '<span class="tag-sim">SIM</span>' : "";

  // environment
  const ti = rd("internal_temp"), tw = rd("water_temp"), p = rd("pressure"), lk = rd("leak");
  setText("t-int", unit(ti, 1, "°C"), Fmt.statusClass(ti));
  setText("t-water", unit(tw, 1, "°C"), Fmt.statusClass(tw));
  setText("press", p && p.status === "ok" ? `${(p.value / 1000).toFixed(1)} kPa` : statusWord(p), Fmt.statusClass(p));
  setText("leak", lk && lk.status === "ok" ? (lk.value >= 0.5 ? "LEAK!" : "DRY") : statusWord(lk),
    lk && lk.status === "ok" && lk.value >= 0.5 ? "bad" : Fmt.statusClass(lk));

  // comms
  const u = t.udp || {};
  setText("c-link", m.link_ok ? "OK" : m.state === "LINK_LOST" ? "LOST" : "NONE", m.link_ok ? "" : "bad");
  setText("c-rate", u.packet_rate_hz !== undefined ? `${Fmt.num(u.packet_rate_hz, 0)} Hz` : "---");
  setText("c-age", u.last_packet_age_s != null ? `${Fmt.num(u.last_packet_age_s * 1000, 0)} ms` : "---",
    u.last_packet_age_s != null && u.last_packet_age_s > (m.link_ok ? 0.2 : 0) ? "warn" : "");
  const cam = t.camera || {};
  setText("c-video", cam.connected ? `${Fmt.num(cam.fps, 0)} FPS` : "LOST", cam.connected ? "" : "bad");
  document.getElementById("cam-sim").classList.toggle("hidden", !cam.simulated);
  const rec = document.getElementById("rec");
  rec.className = "rec " + (cam.recording ? "on" : "off");
  rec.title = cam.recording_supported ? "" : "Recording not implemented yet";

  // video placeholder
  const nov = document.getElementById("novideo");
  nov.classList.toggle("hidden", !!cam.connected && videoOk);
  document.getElementById("novideo-reason").textContent = cam.error || (videoOk ? "" : "stream unavailable");

  // motors
  for (const name of ["left", "right", "vertical"]) {
    const val = (m.output || {})[name] || 0;
    const el = document.getElementById(`m-${name}`);
    const h = Math.min(Math.abs(val), 1) * 50;
    el.style.height = `${h}%`;
    el.style.top = val >= 0 ? `${50 - h}%` : "50%";
    el.style.background = Math.abs(val) > 0.75 ? COLORS.amber : COLORS.green;
    setText(`mv-${name}`, `${Math.round(val * 100)}`);
  }
  document.getElementById("mot-backend").textContent = m.physical ? "" : (m.output_backend || "").toUpperCase();

  // safety buttons
  setText("mstate", m.state || "---", m.state === "ACTIVE" ? "" : m.state === "DISARMED" ? "warn" : "bad");
  document.getElementById("btn-estop").classList.toggle("latched", !!m.estop);
  document.getElementById("btn-release").disabled = !m.estop;
  const physical = t.system && t.system.motor_physical;
  document.getElementById("btn-arm").disabled = !!physical || m.armed || m.estop;
  document.getElementById("btn-arm").title = physical ? "Arm from the controller only" : "Simulated motors only";
  document.getElementById("btn-disarm").disabled = !m.armed;

  // autopilot
  const st = t.stabilization || {};
  const holds = st.holds || {};
  document.getElementById("ap-note").textContent = st.apply_allowed ? "SIM" : "DISABLED";
  for (const [key, btn, lab, fmt] of [["depth", "btn-depth", "ap-depth", (x) => `${x.toFixed(1)} m`],
                                      ["heading", "btn-heading", "ap-heading", (x) => `${x.toFixed(0).padStart(3, "0")}°`]]) {
    const h = holds[key] || {};
    const b = document.getElementById(btn);
    b.disabled = !st.apply_allowed;
    b.classList.toggle("on", !!h.engaged);
    setText(lab, h.engaged ? (h.overridden ? "PILOT" : fmt(h.setpoint ?? 0)) : "OFF",
      h.engaged ? (h.overridden ? "warn" : "") : "na");
  }

  // warnings
  const wl = document.getElementById("warnings");
  const html = (t.warnings || [])
    .filter((w) => w.level !== "info" || w.code === "simulation")
    .slice(0, 5)
    .map((w) => `<div class="warn-item ${w.level}">${escapeHtml(w.text)}</div>`).join("");
  if (wl.innerHTML !== html) wl.innerHTML = html;

  // event line
  const ev = (m.events || []).slice(-3).reverse()
    .map((e) => `<b>${new Date(e.t * 1000).toLocaleTimeString([], { hour12: false })}</b>${escapeHtml(e.text)}`).join("&nbsp;&nbsp;·&nbsp;&nbsp;");
  const evEl = document.getElementById("events");
  if (evEl.innerHTML !== ev) evEl.innerHTML = ev;

  // vertical speed from depth
  const d = rd("depth");
  if (d && d.status === "ok") {
    depthHist.push([t.server_time, d.value]);
    depthHist = depthHist.filter((x) => t.server_time - x[0] < 2);
  } else depthHist = [];
}

function unit(r, digits, u) { return r && r.status === "ok" ? `${Fmt.num(r.value, digits)} ${u}` : statusWord(r); }
function statusWord(r) { return !r || r.status === "unavailable" ? "N/A" : r.status.toUpperCase(); }
function escapeHtml(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

// ------------------------------------------------------------------ video
const video = document.getElementById("video");
video.addEventListener("error", () => {
  videoOk = false;
  setTimeout(() => { video.src = `/video/stream.mjpg?t=${Date.now()}`; }, 3000);
});
video.addEventListener("load", () => { videoOk = true; });

// ------------------------------------------------------------------ controls
document.getElementById("btn-estop").onclick = () => sendCommand("estop", { reason: "HUD button" });
document.getElementById("btn-release").onclick = () => {
  if (confirm("Release EMERGENCY STOP?\nMotors stay DISARMED until re-armed with neutral sticks.")) sendCommand("estop_release");
};
document.getElementById("btn-arm").onclick = () => sendCommand("arm");
document.getElementById("btn-disarm").onclick = () => sendCommand("disarm");
for (const [key, btn] of [["depth", "btn-depth"], ["heading", "btn-heading"]]) {
  document.getElementById(btn).onclick = () => {
    const h = ((T && T.stabilization && T.stabilization.holds) || {})[key] || {};
    sendCommand(h.engaged ? "hold_disengage" : "hold_engage", { hold: key });
  };
}
document.addEventListener("keydown", (e) => {
  if (e.code === "Space" && !e.repeat && e.target.tagName !== "INPUT") {
    e.preventDefault();
    sendCommand("estop", { reason: "keyboard" });
  }
});

// ------------------------------------------------------------------ overlay
const canvas = document.getElementById("overlay");
const ctx = canvas.getContext("2d");

function resize() {
  const r = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(r.width * dpr);
  canvas.height = Math.round(r.height * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
new ResizeObserver(resize).observe(canvas);

function angDiff(a, b) { return ((a - b + 540) % 360) - 180; }

function frame() {
  requestAnimationFrame(frame);
  const W = canvas.clientWidth, H = canvas.clientHeight;
  ctx.clearRect(0, 0, W, H);
  if (!T) return;
  const hdg = rd("heading"), pit = rd("pitch"), rol = rd("roll"), dep = rd("depth");
  if (hdg && hdg.status === "ok") {
    shown.heading = shown.heading === null ? hdg.value : (shown.heading + angDiff(hdg.value, shown.heading) * 0.25 + 360) % 360;
  }
  if (pit && pit.status === "ok") shown.pitch += (pit.value - shown.pitch) * 0.25;
  if (rol && rol.status === "ok") shown.roll += (rol.value - shown.roll) * 0.25;

  ctx.lineWidth = 1.5;
  ctx.font = `12px ${getComputedStyle(document.body).fontFamily}`;
  ctx.shadowColor = "rgba(0,0,0,0.9)";
  ctx.shadowBlur = 3;

  drawAttitude(W, H, pit && pit.status === "ok", rol && rol.status === "ok");
  drawHeadingTape(W, H, hdg && hdg.status === "ok" ? shown.heading : null);
  drawDepthTape(W, H, dep);
  drawFooter(W, H, pit, rol);
}
requestAnimationFrame(frame);

function drawHeadingTape(W, H, heading) {
  const w = Math.min(W * 0.5, 520), x0 = (W - w) / 2, y = 26, pxPerDeg = w / 60;
  ctx.strokeStyle = ctx.fillStyle = heading === null ? COLORS.amber : COLORS.green;
  ctx.textAlign = "center";
  if (heading === null) {
    ctx.fillText("HDG ---  (no valid heading)", W / 2, y);
    return;
  }
  ctx.save();
  ctx.beginPath(); ctx.rect(x0, 0, w, 40); ctx.clip();
  for (let d = Math.floor(heading - 32); d <= heading + 32; d++) {
    if (d % 5) continue;
    const x = W / 2 + (d - heading) * pxPerDeg;
    const n = ((d % 360) + 360) % 360;
    const major = n % 10 === 0;
    ctx.beginPath(); ctx.moveTo(x, y + 4); ctx.lineTo(x, y + (major ? 14 : 9)); ctx.stroke();
    if (major) {
      const lab = { 0: "N", 90: "E", 180: "S", 270: "W" }[n] ?? String(n).padStart(3, "0");
      ctx.fillText(lab, x, y);
    }
  }
  // heading-hold setpoint marker
  const hh = T.stabilization && T.stabilization.holds && T.stabilization.holds.heading;
  if (hh && hh.engaged && hh.setpoint != null) {
    const x = W / 2 + angDiff(hh.setpoint, heading) * pxPerDeg;
    ctx.fillStyle = COLORS.cyan;
    ctx.beginPath(); ctx.moveTo(x - 6, y + 18); ctx.lineTo(x + 6, y + 18); ctx.lineTo(x, y + 12); ctx.fill();
  }
  ctx.restore();
  // centre pointer + readout
  ctx.fillStyle = ctx.strokeStyle = COLORS.green;
  ctx.beginPath(); ctx.moveTo(W / 2 - 6, y + 22); ctx.lineTo(W / 2 + 6, y + 22); ctx.lineTo(W / 2, y + 15); ctx.fill();
  ctx.strokeRect(W / 2 - 26, y + 24, 52, 18);
  ctx.fillText(String(Math.round(heading) % 360).padStart(3, "0") + "°", W / 2, y + 37);
}

function drawDepthTape(W, H, dep) {
  const x = W - 70, h = Math.min(H * 0.55, 360), y0 = (H - h) / 2, cy = H / 2, range = 5, ppm = h / (2 * range);
  ctx.textAlign = "left";
  const ok = dep && dep.status === "ok";
  ctx.strokeStyle = ctx.fillStyle = ok ? COLORS.green : COLORS.amber;
  if (!ok) {
    ctx.fillText("DEPTH", x - 6, cy - 8);
    ctx.fillText(dep ? dep.status.toUpperCase() : "N/A", x - 6, cy + 8);
    return;
  }
  const d = dep.value;
  ctx.save();
  ctx.beginPath(); ctx.rect(x - 10, y0, 80, h); ctx.clip();
  ctx.beginPath(); ctx.moveTo(x, y0); ctx.lineTo(x, y0 + h); ctx.stroke();
  for (let m = Math.floor((d - range) * 2) / 2; m <= d + range; m += 0.5) {
    if (m < 0) continue;
    const y = cy + (m - d) * ppm;
    const major = Math.abs(m - Math.round(m)) < 1e-6;
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + (major ? 10 : 5), y); ctx.stroke();
    if (major) ctx.fillText(String(Math.round(m)), x + 14, y + 4);
  }
  if (d < range) { // surface line
    const ys = cy - d * ppm;
    ctx.strokeStyle = COLORS.cyan; ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.moveTo(x - 10, ys); ctx.lineTo(x + 60, ys); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = COLORS.cyan; ctx.fillText("SURF", x + 28, ys - 4);
  }
  const dh = T.stabilization && T.stabilization.holds && T.stabilization.holds.depth;
  if (dh && dh.engaged && dh.setpoint != null) {
    const y = cy + (dh.setpoint - d) * ppm;
    ctx.fillStyle = COLORS.cyan;
    ctx.beginPath(); ctx.moveTo(x - 2, y); ctx.lineTo(x - 10, y - 6); ctx.lineTo(x - 10, y + 6); ctx.fill();
  }
  ctx.restore();
  // readout box
  ctx.fillStyle = "rgba(0,0,0,0.55)";
  ctx.fillRect(x - 64, cy - 11, 58, 22);
  ctx.strokeStyle = ctx.fillStyle = COLORS.green;
  ctx.strokeRect(x - 64, cy - 11, 58, 22);
  ctx.textAlign = "right";
  ctx.fillText(`${(Math.abs(d) < 0.005 ? 0 : d).toFixed(2)}m`, x - 10, cy + 4);
  ctx.beginPath(); ctx.moveTo(x - 6, cy); ctx.lineTo(x, cy); ctx.stroke();
  // vertical speed (positive = descending)
  if (depthHist.length > 2) {
    const [t0, d0] = depthHist[0], [t1, d1] = depthHist[depthHist.length - 1];
    const vs = t1 > t0 ? (d1 - d0) / (t1 - t0) : 0;
    ctx.fillText(`${vs >= 0 ? "▼" : "▲"} ${Math.abs(vs).toFixed(2)} m/s`, x - 4, cy + 30);
  }
  ctx.textAlign = "left";
  ctx.fillText("DEPTH", x - 6, y0 - 8);
}

function drawAttitude(W, H, pitchOk, rollOk) {
  const cx = W / 2, cy = H / 2, ppd = H / 90;   // pixels per degree of pitch
  ctx.save();
  if (pitchOk && rollOk) {
    // keep the ladder inside a central window, clear of the tapes
    ctx.beginPath(); ctx.rect(W * 0.2, H * 0.22, W * 0.6, H * 0.58); ctx.clip();
    ctx.translate(cx, cy);
    ctx.rotate((-shown.roll * Math.PI) / 180);
    ctx.translate(0, shown.pitch * ppd);
    ctx.strokeStyle = ctx.fillStyle = "rgba(60,255,143,0.75)";
    ctx.textAlign = "left";
    // horizon
    ctx.beginPath(); ctx.moveTo(-W * 0.22, 0); ctx.lineTo(-40, 0); ctx.moveTo(40, 0); ctx.lineTo(W * 0.22, 0); ctx.stroke();
    // ladder
    for (let p = -20; p <= 20; p += 10) {
      if (!p) continue;
      const y = -p * ppd, half = 50;
      ctx.setLineDash(p < 0 ? [6, 4] : []);
      ctx.beginPath();
      ctx.moveTo(-half - 30, y); ctx.lineTo(-half, y); ctx.lineTo(-half, y + (p > 0 ? 6 : -6));
      ctx.moveTo(half + 30, y); ctx.lineTo(half, y); ctx.lineTo(half, y + (p > 0 ? 6 : -6));
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillText(String(p), half + 34, y + 4);
    }
  }
  ctx.restore();

  // fixed waterline reticle
  ctx.strokeStyle = COLORS.green;
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(cx - 34, cy); ctx.lineTo(cx - 14, cy); ctx.lineTo(cx - 7, cy + 8); ctx.lineTo(cx, cy);
  ctx.lineTo(cx + 7, cy + 8); ctx.lineTo(cx + 14, cy); ctx.lineTo(cx + 34, cy);
  ctx.stroke();
  ctx.lineWidth = 1.5;

  // roll arc
  const r = Math.min(W, H) * 0.28, top = cy;
  ctx.strokeStyle = ctx.fillStyle = rollOk ? "rgba(60,255,143,0.75)" : COLORS.dim;
  ctx.beginPath(); ctx.arc(cx, top, r, (-90 - 45) * Math.PI / 180, (-90 + 45) * Math.PI / 180); ctx.stroke();
  for (const a of [-45, -30, -20, -10, 0, 10, 20, 30, 45]) {
    const rad = (a - 90) * Math.PI / 180, len = a % 30 === 0 || Math.abs(a) === 45 ? 10 : 6;
    ctx.beginPath();
    ctx.moveTo(cx + Math.cos(rad) * r, top + Math.sin(rad) * r);
    ctx.lineTo(cx + Math.cos(rad) * (r + len), top + Math.sin(rad) * (r + len));
    ctx.stroke();
  }
  if (rollOk) {
    const rad = (-shown.roll - 90) * Math.PI / 180;
    const px = cx + Math.cos(rad) * (r - 2), py = top + Math.sin(rad) * (r - 2);
    ctx.save(); ctx.translate(px, py); ctx.rotate(rad + Math.PI / 2);
    ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(-6, 10); ctx.lineTo(6, 10); ctx.closePath(); ctx.fill();
    ctx.restore();
  }
  if (!(pitchOk && rollOk)) {
    ctx.fillStyle = COLORS.amber; ctx.textAlign = "center";
    ctx.fillText("ATTITUDE N/A", cx, cy + 34);
  }
}

function drawFooter(W, H, pit, rol) {
  const y = H - 14;
  ctx.textAlign = "center";
  const okP = pit && pit.status === "ok", okR = rol && rol.status === "ok";
  ctx.fillStyle = okP && okR ? COLORS.green : COLORS.amber;
  ctx.fillText(`PITCH ${okP ? fmtSigned(shown.pitch) : "---"}°   ROLL ${okR ? fmtSigned(shown.roll) : "---"}°`, W / 2, y);
  const m = T.motors || {};
  const p = m.pilot || {};
  ctx.textAlign = "left";
  ctx.fillStyle = m.link_ok ? COLORS.green : COLORS.dim;
  ctx.fillText(`CMD SRG ${fmtSigned(p.surge * 100, 0)} YAW ${fmtSigned(p.yaw * 100, 0)} HVE ${fmtSigned(p.heave * 100, 0)}`, 12, y - 20);
  if (rd("depth") && rd("depth").simulated) {
    ctx.textAlign = "right"; ctx.fillStyle = COLORS.amber;
    ctx.fillText("SIMULATED DATA", W - 12, y - 20);
  }
}

function fmtSigned(v, digits = 1) {
  if (v === undefined || v === null || !isFinite(v)) return "---";
  return (v >= 0 ? "+" : "") + v.toFixed(digits);
}
