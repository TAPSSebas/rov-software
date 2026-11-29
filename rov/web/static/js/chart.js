// Minimal dependency-free time-series line chart (canvas).
// Gaps (null values) are drawn as breaks, never interpolated, so missing
// sensor data is visible as missing.
"use strict";

class LineChart {
  constructor(canvas, { series, unit = "", digits = 1, fixedRange = null }) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.series = series;          // [{key, label, color}]
    this.unit = unit;
    this.digits = digits;
    this.fixedRange = fixedRange;  // [min, max] or null for auto
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
  }

  resize() {
    const r = this.canvas.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    this.canvas.width = Math.max(1, Math.round(r.width * dpr));
    this.canvas.height = Math.max(1, Math.round(r.height * dpr));
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.w = r.width; this.h = r.height;
  }

  draw(data, tNow, windowS) {
    const { ctx, w, h } = this;
    const padL = 46, padR = 8, padT = 8, padB = 18;
    const pw = w - padL - padR, ph = h - padT - padB;
    ctx.clearRect(0, 0, w, h);
    if (pw <= 0 || ph <= 0) return;
    const t0 = tNow - windowS;

    // range
    let lo = Infinity, hi = -Infinity;
    for (const s of this.series) {
      for (const [t, v] of data[s.key] || []) {
        if (t < t0 || v === null) continue;
        if (v < lo) lo = v;
        if (v > hi) hi = v;
      }
    }
    if (this.fixedRange) [lo, hi] = this.fixedRange;
    const font = getComputedStyle(document.body).fontFamily;
    ctx.font = `10px ${font}`;
    if (!isFinite(lo)) {
      ctx.fillStyle = "#4d6b68"; ctx.textAlign = "center";
      ctx.fillText("NO VALID DATA", padL + pw / 2, padT + ph / 2);
      this._frame(padL, padT, pw, ph);
      return;
    }
    if (hi - lo < 1e-6) { hi += 0.5; lo -= 0.5; }
    const span = hi - lo;
    lo -= span * 0.08; hi += span * 0.08;
    const X = (t) => padL + ((t - t0) / windowS) * pw;
    const Y = (v) => padT + (1 - (v - lo) / (hi - lo)) * ph;

    // grid
    ctx.strokeStyle = "#0f262c"; ctx.fillStyle = "#4d6b68"; ctx.lineWidth = 1; ctx.textAlign = "right";
    for (let i = 0; i <= 4; i++) {
      const v = lo + ((hi - lo) * i) / 4, y = Y(v);
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(padL + pw, y); ctx.stroke();
      ctx.fillText(v.toFixed(this.digits), padL - 4, y + 3);
    }
    ctx.textAlign = "center";
    const step = windowS <= 60 ? 10 : windowS <= 300 ? 60 : 120;
    for (let s = 0; s <= windowS; s += step) {
      const x = X(tNow - s);
      ctx.beginPath(); ctx.moveTo(x, padT); ctx.lineTo(x, padT + ph); ctx.stroke();
      ctx.fillText(s === 0 ? "now" : `-${s >= 60 ? s / 60 + "m" : s + "s"}`, x, h - 5);
    }
    this._frame(padL, padT, pw, ph);

    // series
    ctx.lineWidth = 1.5;
    for (const s of this.series) {
      ctx.strokeStyle = s.color;
      ctx.beginPath();
      let pen = false;
      for (const [t, v] of data[s.key] || []) {
        if (t < t0) continue;
        if (v === null) { pen = false; continue; }
        const x = X(t), y = Y(v);
        if (pen) ctx.lineTo(x, y); else { ctx.moveTo(x, y); pen = true; }
      }
      ctx.stroke();
    }
  }

  _frame(x, y, w, h) {
    this.ctx.strokeStyle = "#12323a";
    this.ctx.strokeRect(x + 0.5, y + 0.5, w, h);
  }
}
