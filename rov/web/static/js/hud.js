// Pilot HUD: sidebar + canvas overlay (heading tape, depth tape, attitude
// ladder) drawn over the live camera image, with a fullscreen camera mode.
"use strict";

const COLORS = { green: "#3cff8f", cyan: "#38d9ff", amber: "#ffb627", red: "#ff4141", dim: "#4d6b68" };
let T = null;            // latest telemetry
let shown = { heading: null, pitch: 0, roll: 0 };  // smoothed values for drawing
let depthHist = [];      // for vertical speed
let videoOk = false;     // MJPEG <img> has delivered a frame
let wantStream = null;   // whether the <img> should be streaming

bindTopbar();
Telemetry.subscribe(onTelemetry);

// ------------------------------------------------------------------ panels
function rd(name) { return T && T.sensors && T.sensors.readings ? T.sensors.readings[name] : null; }

function onTelemetry(t) {
  T = t;
  const m = t.motors || {};

  // vehicle state
  const stateCls = { ACTIVE: "ok", DISARMED: "warn", ESTOP: "bad", LINK_LOST: "bad" }[m.state] || "";
  const se = document.getElementById("state-badge");
  se.textContent = m.state === "LINK_LOST" ? "LINK LOST" : (m.state || "----");
  se.className = "state " + stateCls;
  document.getElementById("mot-backend").textContent = m.physical ? "" : "SIM MOTORS";
  const fs = document.getElementById("fs-state");
  fs.textContent = se.textContent;
  fs.className = "badge " + ({ ok: "live", warn: "off", bad: "bad" }[stateCls] || "off");

  // battery
  const soc = rd("battery_soc"), v = rd("battery_voltage"), a = rd("battery_current");
  const low = soc && soc.status === "ok" && soc.value < 25;
  setText("batt-pct", Fmt.reading(soc, 0), Fmt.statusClass(soc) || (low ? "warn" : ""));
  const bar = document.getElementById("batt-bar");
  bar.style.width = soc && soc.status === "ok" ? `${soc.value}%` : "0";
  bar.style.background = low ? COLORS.amber : COLORS.green;
  setText("batt-v", unit(v, 2, "V"), Fmt.statusClass(v));
  setText("batt-a", unit(a, 1, "A"), Fmt.statusClass(a));
  document.getElementById("batt-sim").innerHTML = v && v.simulated ? '<span class="tag-sim">SIM</span>' : "";
  setText("fs-batt", `BAT ${Fmt.reading(soc, 0)}%`, low ? "warn" : "");

  // temperature
  const ti = rd("internal_temp"), tw = rd("water_temp");
  setText("t-int", unit(ti, 1, "°C"), Fmt.statusClass(ti));
  setText("t-water", unit(tw, 1, "°C"), Fmt.statusClass(tw));

  // link
  const u = t.udp || {};
  const linkTxt = m.link_ok ? `OK ${Fmt.num(u.packet_rate_hz, 0)} Hz` : m.state === "LINK_LOST" ? "LOST" : "NONE";
  setText("c-link", linkTxt, m.link_ok ? "" : "bad");
  setText("fs-link", `CTRL ${m.link_ok ? "OK" : linkTxt}`, m.link_ok ? "" : "bad");
  const cam = t.camera || {};
  const realCam = !!cam.connected && !cam.simulated;
  setText("c-video", realCam ? `${Fmt.num(cam.fps, 0)} FPS` : cam.simulated ? "SIM" : "NONE", realCam ? "" : "warn");
  const rec = document.getElementById("rec");
  rec.className = "rec " + (cam.recording ? "on" : "off");
  rec.title = cam.recording_supported ? "Recording" : "Recording not implemented yet";

  // video: only stream a REAL camera; otherwise show the aquarium
  setStreaming(realCam);
  // aquarium.js animates the fish away instead of hiding them abruptly
  const wantAquarium = !(realCam && videoOk);
  if (window.Aquarium) Aquarium.setWanted(wantAquarium);
  else document.getElementById("novideo").classList.toggle("hidden", !wantAquarium);
  setText("novideo-title", cam.simulated ? "NO CAMERA" : "NO VIDEO");
  document.getElementById("novideo-reason").textContent =
    cam.simulated ? "simulation mode" : (cam.error || (realCam && !videoOk ? "waiting for stream" : ""));

  // thrusters
  for (const name of ["left", "right", "vertical"]) {
    const val = (m.output || {})[name] || 0;
    const el = document.getElementById(`m-${name}`);
    const w = Math.min(Math.abs(val), 1) * 50;
    el.style.width = `${w}%`;
    el.style.left = val >= 0 ? "50%" : `${50 - w}%`;
    el.style.background = Math.abs(val) > 0.75 ? COLORS.amber : COLORS.green;
    setText(`mv-${name}`, `${Math.round(val * 100)}`);
  }

  // safety buttons
  document.getElementById("btn-estop").classList.toggle("latched", !!m.estop);
  document.getElementById("fs-estop").classList.toggle("latched", !!m.estop);
  document.getElementById("btn-release").classList.toggle("hidden", !m.estop);
  const physical = t.system && t.system.motor_physical;
  document.getElementById("btn-arm").disabled = !!physical || m.armed || m.estop;
  document.getElementById("btn-arm").title = physical ? "Arm from the controller only" : "Simulated motors only";
  document.getElementById("btn-disarm").disabled = !m.armed;

  // autopilot
  const st = t.stabilization || {};
  const holds = st.holds || {};
  document.getElementById("ap-note").textContent = st.apply_allowed ? "SIM" : "OFF";
  for (const [key, btn, lab, fmt] of [["depth", "btn-depth", "ap-depth", (x) => `${x.toFixed(1)}m`],
                                      ["heading", "btn-heading", "ap-heading", (x) => `${x.toFixed(0).padStart(3, "0")}°`]]) {
    const h = holds[key] || {};
    const b = document.getElementById(btn);
    b.disabled = !st.apply_allowed;
    b.classList.toggle("on", !!h.engaged);
    setText(lab, h.engaged ? (h.overridden ? "PILOT" : fmt(h.setpoint ?? 0)) : "OFF");
  }

  // warnings: only real problems on the video (mode is shown in the top bar)
  const wl = document.getElementById("warnings");
  const html = (t.warnings || [])
    .filter((w) => w.level !== "info" && w.code !== "camera")
    .slice(0, 3)
    .map((w) => `<div class="warn-item ${w.level}">${escapeHtml(w.text)}</div>`).join("");
  if (wl.innerHTML !== html) wl.innerHTML = html;

  // last event only
  const e = (m.events || []).slice(-1)[0];
  const ev = e ? `<b>${new Date(e.t * 1000).toLocaleTimeString([], { hour12: false })}</b>${escapeHtml(e.text)}` : "";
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
video.removeAttribute("src");

// make the ASCII seabed wide enough for any screen
const seabed = document.querySelector(".seabed");
seabed.textContent = seabed.textContent.split("\n").map((row) => row.repeat(6)).join("\n");

function setStreaming(on) {
  if (on === wantStream) return;
  wantStream = on;
  if (on) {
    video.src = `/video/stream.mjpg?t=${Date.now()}`;
  } else {
    video.removeAttribute("src");
    videoOk = false;
  }
}
video.addEventListener("error", () => {
  videoOk = false;
  if (wantStream) setTimeout(() => { if (wantStream) video.src = `/video/stream.mjpg?t=${Date.now()}`; }, 3000);
});
video.addEventListener("load", () => { videoOk = true; });

// ------------------------------------------------------------------ fullscreen
function setFull(on) {
  document.body.classList.toggle("full", on);
  const root = document.documentElement;
  if (on && !document.fullscreenElement && root.requestFullscreen) root.requestFullscreen().catch(() => {});
  if (!on && document.fullscreenElement) document.exitFullscreen().catch(() => {});
}
document.getElementById("btn-full").onclick = () => setFull(!document.body.classList.contains("full"));
document.addEventListener("fullscreenchange", () => {
  if (!document.fullscreenElement) document.body.classList.remove("full");  // left via Esc
});

// ------------------------------------------------------------------ controls
const estop = (reason) => sendCommand("estop", { reason });
document.getElementById("btn-estop").onclick = () => estop("HUD button");
document.getElementById("fs-estop").onclick = () => estop("HUD fullscreen button");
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
  if (e.target.tagName === "INPUT" || e.repeat) return;
  if (e.code === "Space") {
    e.preventDefault();
    estop("keyboard");
  } else if (e.code === "KeyF") {
    setFull(!document.body.classList.contains("full"));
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
  ctx.textAlign = "center";
  const okP = pit && pit.status === "ok", okR = rol && rol.status === "ok";
  ctx.fillStyle = okP && okR ? COLORS.green : COLORS.amber;
  ctx.fillText(`PITCH ${okP ? fmtSigned(shown.pitch) : "---"}°   ROLL ${okR ? fmtSigned(shown.roll) : "---"}°`, W / 2, H - 14);
}

function fmtSigned(v, digits = 1) {
  if (v === undefined || v === null || !isFinite(v)) return "---";
  return (v >= 0 ? "+" : "") + v.toFixed(digits);
}
