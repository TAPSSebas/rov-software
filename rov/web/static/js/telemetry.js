// Shared WebSocket client used by both pages.
// - reconnects automatically with backoff
// - exposes the latest telemetry snapshot and a subscribe() hook
// - sends commands and resolves on the server's ack
// The website never sends thruster values: only safety/mode commands.
"use strict";

const Telemetry = (() => {
  const listeners = new Set();
  const statusListeners = new Set();
  const pending = new Map();
  let ws = null;
  let latest = null;
  let lastMsgAt = 0;
  let backoff = 500;
  let nextId = 1;
  let state = "connecting";

  function setState(s) {
    if (s === state) return;
    state = s;
    statusListeners.forEach((fn) => fn(state));
  }

  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws`);
    setState("connecting");
    ws.onopen = () => { backoff = 500; setState("open"); };
    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch { return; }
      lastMsgAt = performance.now();
      if (msg.type === "telemetry") {
        latest = msg;
        listeners.forEach((fn) => { try { fn(msg); } catch (e) { console.error(e); } });
      } else if (msg.type === "ack" && pending.has(msg.id)) {
        pending.get(msg.id)(msg);
        pending.delete(msg.id);
      }
    };
    ws.onclose = () => {
      setState("closed");
      setTimeout(connect, backoff);
      backoff = Math.min(backoff * 2, 5000);
    };
    ws.onerror = () => ws.close();
  }

  // Detect a silent (half-open) connection.
  setInterval(() => {
    if (state === "open" && performance.now() - lastMsgAt > 3000) setState("stalled");
    else if (state === "stalled" && performance.now() - lastMsgAt < 1000) setState("open");
  }, 500);

  function command(cmd, args = {}) {
    return new Promise((resolve) => {
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        // Fall back to REST so E-STOP still works while the socket reconnects.
        fetch(`/api/command/${cmd}`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(args),
        }).then((r) => r.json()).then(resolve).catch(() => resolve({ ok: false, message: "backend unreachable" }));
        return;
      }
      const id = nextId++;
      pending.set(id, resolve);
      ws.send(JSON.stringify({ id, cmd, args }));
      setTimeout(() => { if (pending.has(id)) { pending.delete(id); resolve({ ok: false, message: "no reply" }); } }, 3000);
    });
  }

  connect();
  return {
    subscribe: (fn) => { listeners.add(fn); if (latest) fn(latest); return () => listeners.delete(fn); },
    onStatus: (fn) => { statusListeners.add(fn); fn(state); },
    command,
    get latest() { return latest; },
    get state() { return state; },
  };
})();

// ---------- small shared helpers ----------
const Fmt = {
  num(v, digits = 1) { return v === null || v === undefined || !isFinite(v) ? "---" : Number(v).toFixed(digits); },
  reading(r, digits = 1) { return r && r.status === "ok" ? Fmt.num(r.value, digits) : "---"; },
  statusClass(r) {
    if (!r || r.status === "unavailable") return "na";
    if (r.status === "invalid") return "bad";
    if (r.status === "stale") return "warn";
    return "";
  },
};

function setText(id, text, cls) {
  const el = document.getElementById(id);
  if (!el) return;
  if (el.textContent !== text) el.textContent = text;
  if (cls !== undefined) {
    el.classList.remove("na", "warn", "bad");
    if (cls) el.classList.add(cls);
  }
}

function toast(text, isError = false) {
  let el = document.getElementById("toast");
  if (!el) { el = document.createElement("div"); el.id = "toast"; el.className = "toast"; document.body.appendChild(el); }
  el.textContent = text;
  el.classList.toggle("err", isError);
  el.classList.add("show");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("show"), 2500);
}

async function sendCommand(cmd, args) {
  const r = await Telemetry.command(cmd, args);
  toast(r.message || (r.ok ? "ok" : "failed"), !r.ok);
  return r;
}

// Connection indicator + simulation badge in the top bar (both pages).
function bindTopbar() {
  Telemetry.onStatus((s) => {
    const dot = document.getElementById("ws-dot");
    const txt = document.getElementById("ws-text");
    if (!dot) return;
    dot.className = "dot " + (s === "open" ? "ok" : s === "connecting" ? "warn" : "bad");
    txt.textContent = s === "open" ? "LINK WEB" : s === "stalled" ? "WEB STALLED" : s === "connecting" ? "CONNECTING" : "WEB LOST";
  });
  Telemetry.subscribe((t) => {
    const b = document.getElementById("mode-badge");
    if (b) {
      const sim = t.system && t.system.simulation;
      b.textContent = sim ? "SIMULATION" : "LIVE";
      b.className = "badge " + (sim ? "sim" : "live");
    }
    const ud = document.getElementById("udp-dot");
    if (ud) {
      const ok = t.motors && t.motors.link_ok;
      ud.className = "dot " + (ok ? "ok" : t.motors && t.motors.state === "LINK_LOST" ? "bad" : "warn");
    }
    const clk = document.getElementById("clock");
    if (clk) clk.textContent = new Date(t.server_time * 1000).toLocaleTimeString([], { hour12: false });
  });
}
