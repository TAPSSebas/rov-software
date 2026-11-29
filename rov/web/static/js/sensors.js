// Sensor dashboard: live cards, history charts, motor/comms/provider tables.
"use strict";

const CHANNELS = [
  ["depth", "Depth", 2], ["pressure", "Pressure", 0], ["water_temp", "Water temp", 1],
  ["internal_temp", "Internal temp", 1], ["battery_voltage", "Battery voltage", 2],
  ["battery_current", "Battery current", 2], ["battery_soc", "State of charge", 0],
  ["heading", "Heading", 1], ["pitch", "Pitch", 1], ["roll", "Roll", 1], ["gyro_z", "Yaw rate", 1],
  ["accel_x", "Accel X", 2], ["accel_y", "Accel Y", 2], ["accel_z", "Accel Z", 2], ["leak", "Leak", 0],
];

const CHARTS = [
  { title: "Depth", unit: "m", digits: 2, series: [{ key: "depth", label: "depth", color: "#38d9ff" }] },
  { title: "Battery", unit: "V / A", digits: 1, series: [
    { key: "battery_voltage", label: "voltage V", color: "#3cff8f" },
    { key: "battery_current", label: "current A", color: "#ffb627" }] },
  { title: "Temperature", unit: "°C", digits: 1, series: [
    { key: "internal_temp", label: "internal", color: "#ffb627" },
    { key: "water_temp", label: "water", color: "#38d9ff" }] },
  { title: "Pressure", unit: "Pa", digits: 0, series: [{ key: "pressure", label: "pressure", color: "#3cff8f" }] },
  { title: "Attitude (pitch / roll)", unit: "°", digits: 1, series: [
    { key: "pitch", label: "pitch", color: "#3cff8f" }, { key: "roll", label: "roll", color: "#ffb627" }] },
  { title: "Heading", unit: "°", digits: 0, fixedRange: [0, 360], series: [{ key: "heading", label: "heading", color: "#38d9ff" }] },
  { title: "Thruster output", unit: "-1..1", digits: 1, fixedRange: [-1, 1], series: [
    { key: "motor_left", label: "left", color: "#3cff8f" }, { key: "motor_right", label: "right", color: "#38d9ff" },
    { key: "motor_vertical", label: "vertical", color: "#ffb627" }] },
  { title: "State of charge", unit: "%", digits: 0, fixedRange: [0, 100], series: [{ key: "battery_soc", label: "SoC", color: "#3cff8f" }] },
];

let windowS = 300;
let maxAge = 600;
const data = {};      // key -> [[t, v|null], ...]
const charts = [];
let lastSample = 0;

bindTopbar();
buildCards();
buildCharts();
loadHistory();
Telemetry.subscribe(onTelemetry);

fetch("/api/config").then((r) => r.json()).then((c) => { maxAge = c.history_seconds; }).catch(() => {});

document.getElementById("range").addEventListener("click", (e) => {
  const w = e.target.dataset && e.target.dataset.w;
  if (!w) return;
  windowS = Number(w);
  document.querySelectorAll("#range button").forEach((b) => b.classList.toggle("on", b === e.target));
});
document.getElementById("btn-calib").onclick = () => {
  if (confirm("Set the CURRENT pressure as the 0 m (surface) reference?\nOnly do this with the ROV at the surface.")) sendCommand("calibrate_surface");
};

// ------------------------------------------------------------------ build
function buildCards() {
  document.getElementById("cards").innerHTML = CHANNELS.map(([k, label]) => `
    <div class="card unavailable" id="card-${k}">
      <div class="name"><span>${label}</span><span class="st unavailable" id="st-${k}">N/A</span></div>
      <div class="val" id="val-${k}">---</div>
      <div class="err" id="err-${k}"></div>
    </div>`).join("");
}

function buildCharts() {
  const host = document.getElementById("charts");
  for (const c of CHARTS) {
    const div = document.createElement("div");
    div.className = "chart";
    div.innerHTML = `<div class="ch-head"><span>${c.title} <span class="na">[${c.unit}]</span></span>
      <span class="keys">${c.series.map((s) => `<span><i style="background:${s.color}"></i>${s.label}</span>`).join("")}</span></div>
      <canvas></canvas>`;
    host.appendChild(div);
    charts.push(new LineChart(div.querySelector("canvas"), c));
  }
  const tick = () => {
    const now = Telemetry.latest ? Telemetry.latest.server_time : Date.now() / 1000;
    charts.forEach((ch) => ch.draw(data, now, windowS));
    setTimeout(() => requestAnimationFrame(tick), 500);
  };
  tick();
}

async function loadHistory() {
  try {
    const h = await (await fetch("/api/history")).json();
    for (const [k, pts] of Object.entries(h)) data[k] = pts;
  } catch (e) { console.warn("history unavailable", e); }
}

// ------------------------------------------------------------------ live
function onTelemetry(t) {
  const readings = (t.sensors && t.sensors.readings) || {};
  const ch = {};
  for (const [k, , digits] of CHANNELS) {
    const r = readings[k];
    updateCard(k, r, digits);
  }
  // append to local history at ~2 Hz
  if (t.server_time - lastSample >= 0.5) {
    lastSample = t.server_time;
    for (const c of CHARTS) for (const s of c.series) {
      let v = null;
      if (s.key.startsWith("motor_")) v = ((t.motors && t.motors.output) || {})[s.key.slice(6)] ?? null;
      else { const r = readings[s.key]; v = r && r.status === "ok" ? r.value : null; }
      ch[s.key] = v;
    }
    for (const [k, v] of Object.entries(ch)) {
      (data[k] = data[k] || []).push([t.server_time, v]);
      const cutoff = t.server_time - maxAge;
      while (data[k].length && data[k][0][0] < cutoff) data[k].shift();
    }
  }
  updateTables(t);
  setText("sim-note", t.system && t.system.simulation ? "Simulated data, not real measurements" : "");
}

function updateCard(k, r, digits) {
  const card = document.getElementById(`card-${k}`);
  const status = r ? r.status : "unavailable";
  card.className = `card ${status}`;
  const st = document.getElementById(`st-${k}`);
  // chip only when something is wrong (or simulated), so normal cards stay quiet
  st.className = r && r.status === "ok" ? (r.simulated ? "tag-sim" : "hidden") : `st ${status}`;
  st.textContent = r && r.status === "ok" ? "SIM" : status === "unavailable" ? "N/A" : status.toUpperCase();
  st.title = r && r.source ? `source: ${r.source}${r.age_s != null ? `, ${r.age_s.toFixed(1)} s old` : ""}` : "no source";
  const val = document.getElementById(`val-${k}`);
  if (r && r.status === "ok") {
    let txt = Number(r.value).toFixed(digits);
    if (k === "leak") txt = r.value >= 0.5 ? "LEAK" : "DRY";
    val.innerHTML = `${txt}<small>${k === "leak" ? "" : r.unit}</small>`;
  } else if (r && r.status === "stale" && r.value !== null) {
    val.innerHTML = `${Number(r.value).toFixed(digits)}<small>${r.unit} (old)</small>`;
  } else {
    val.textContent = status === "invalid" ? "INVALID" : status === "stale" ? "STALE" : "UNAVAILABLE";
  }
  document.getElementById(`err-${k}`).textContent = r && r.status !== "ok" && r.error ? r.error : "";
}

function row(cells) { return `<tr>${cells.map((c) => typeof c === "number" ? `<td class="num">${c}</td>` : `<td>${c}</td>`).join("")}</tr>`; }
function setHtml(id, html) { const el = document.getElementById(id); if (el.innerHTML !== html) el.innerHTML = html; }

function updateTables(t) {
  const m = t.motors || {};
  const thr = Object.keys(m.output || {});
  setHtml("motor-table",
    "<tr><th>Thruster</th><th>Target</th><th>Output</th></tr>" +
    thr.map((n) => row([n, (m.target[n] ?? 0).toFixed(2), (m.output[n] ?? 0).toFixed(2)])).join("") +
    row(["State", "", m.state || "---"]) +
    row(["Backend", "", `${m.output_backend || "---"}${m.physical ? "" : ' <span class="tag-sim">SIM</span>'}`]) +
    row(["Pilot cmd", "", `S ${fx(m.pilot && m.pilot.surge)} Y ${fx(m.pilot && m.pilot.yaw)} H ${fx(m.pilot && m.pilot.heave)}`]) +
    row(["Stab corr", "", `Y ${fx(m.corrections && m.corrections.yaw)} H ${fx(m.corrections && m.corrections.heave)}`]) +
    row(["Loop overruns", "", String(m.loop_overruns ?? "---")]));

  const u = t.udp || {}, c = t.camera || {};
  setHtml("comm-table",
    "<tr><th>Item</th><th>Value</th></tr>" +
    row(["Web socket", Telemetry.state.toUpperCase()]) +
    row(["Ctrl link", m.link_ok ? "OK" : (m.state === "LINK_LOST" ? "LOST (failsafe)" : "no packets")]) +
    row(["UDP port / proto", `${u.port ?? "---"} / ${u.protocol ?? "---"}`]) +
    row(["Packet rate", `${fx(u.packet_rate_hz, 0)} Hz`]) +
    row(["Last packet age", u.last_packet_age_s != null ? `${(u.last_packet_age_s * 1000).toFixed(0)} ms` : "---"]) +
    row(["OK / bad / rejected", `${u.packets_ok ?? 0} / ${u.packets_bad ?? 0} / ${(u.packets_rejected_source ?? 0) + (u.packets_out_of_order ?? 0)}`]) +
    row(["Sender", u.last_sender || "---"]) +
    row(["Last error", u.last_error || "-"]) +
    row(["Camera", c.connected ? `${c.source} ${c.actual_size ? c.actual_size.join("x") : ""} @ ${fx(c.fps, 0)} fps` : `DOWN: ${c.error || "-"}`]) +
    row(["Video clients", String(c.clients ?? 0)]));

  const s = t.sensors || {};
  setHtml("prov-table",
    "<tr><th>Provider</th><th>Status</th></tr>" +
    ((s.providers || []).map((p) => row([`${p.name}${p.simulated ? '<span class="tag-sim">SIM</span>' : ""}`,
      p.connected ? "connected" : `<span class="v bad">disconnected</span>`])).join("") ||
      row(["(none configured)", "-"])) +
    row(["Rejected samples", String(s.rejected ?? 0)]));
  setText("surf", s.surface_pressure ? `${s.surface_pressure.toFixed(0)} Pa · ρ ${s.water_density}` : "---");
}

function fx(v, d = 2) { return v === undefined || v === null || !isFinite(v) ? "---" : Number(v).toFixed(d); }
