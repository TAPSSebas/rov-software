// ASCII aquarium shown in the camera view when there is no real camera image.
//   - mouse movement over the view releases bubbles, and fish flee from the cursor
//   - a click drops fish food; fish chase it, eat it and grow
//   - a fish that eats too much explodes, and a new small fish swims in later
//   - when a real camera image arrives the fish swim off-screen and the
//     aquarium fades away; it comes back when the camera is lost
// Purely cosmetic: it never sends anything to the backend.
// hud.js controls it through window.Aquarium.setWanted(bool).
"use strict";

(() => {
  const tank = document.querySelector(".aquarium");
  const view = document.getElementById("view");
  const cover = document.getElementById("novideo");
  if (!tank || !view || !cover) return;

  const SPECIES = [
    { text: "><(((º>", size: 18, color: "var(--cyan)" },
    { text: "><>", size: 14, color: "var(--green)" },
    { text: "><((('>", size: 18, color: "var(--amber)" },
    { text: "><>", size: 13, color: "var(--green)" },
    { text: "><(((º>", size: 22, color: "var(--cyan)" },
  ];
  const GROW_PER_BITE = 0.18;
  const MAX_SCALE = 2.8;          // above this: boom (about 11 bites)
  const MAX_BUBBLES = 80;
  const MAX_FOOD = 40;
  const FLEE_RADIUS = 130;        // px: fish panic when the cursor is this close
  const LEAVE_TIMEOUT_S = 4;      // hide the aquarium at the latest after this

  const fish = [], food = [], bubbles = [], debris = [];
  let W = 0, H = 0;
  let mode = "shown";             // shown | leaving | hidden
  let leaveT = 0;
  let mouse = null;               // cursor position in tank coordinates

  function size() {
    const r = tank.getBoundingClientRect();
    W = r.width; H = r.height;
  }
  new ResizeObserver(size).observe(tank);
  size();

  const rand = (a, b) => a + Math.random() * (b - a);
  const active = () => mode === "shown" && W > 0;

  function el(cls, text, styles = {}) {
    const e = document.createElement("span");
    e.className = cls;
    e.textContent = text;
    Object.assign(e.style, styles);
    tank.appendChild(e);
    return e;
  }

  function clear(list) {
    list.forEach((o) => o.el.remove());
    list.length = 0;
  }

  // ---------------------------------------------------------------- show / leave
  function setWanted(want) {
    if (want && mode !== "shown") {
      mode = "shown";
      cover.classList.remove("hidden", "leaving");
      size();
      if (!fish.length) SPECIES.forEach((sp) => spawnFish(sp, true));
    } else if (!want && mode === "shown") {
      mode = "leaving";
      leaveT = 0;
      cover.classList.add("leaving");
      clear(food);
      // every fish heads for the nearest side, fast
      fish.forEach((f) => { f.exit = f.x < W / 2 ? -1 : 1; f.dir = f.exit; });
    }
  }
  window.Aquarium = { setWanted };

  function finishLeaving() {
    mode = "hidden";
    cover.classList.add("hidden");
    cover.classList.remove("leaving");
    clear(fish); clear(food); clear(bubbles); clear(debris);
  }

  // ---------------------------------------------------------------- fish
  function spawnFish(sp, fromEdge) {
    const dir = Math.random() < 0.5 ? 1 : -1;
    const f = {
      sp, dir, scale: 1, exit: 0,
      x: fromEdge ? (dir > 0 ? -50 : W + 50) : rand(0.08, 0.92) * W,
      y: rand(0.15, 0.75) * H,
      speed: rand(25, 55),
      phase: rand(0, 6.28),
      el: el("fish", sp.text, { fontSize: `${sp.size}px`, color: sp.color }),
    };
    fish.push(f);
    return f;
  }

  function explode(f) {
    const cx = f.x, cy = f.y;
    const bits = ["*", "+", "·", "°", "'", "~", "×", "o", "<", ">", "(", ")"];
    for (let i = 0; i < 22; i++) {
      const a = rand(0, Math.PI * 2), v = rand(60, 220);
      debris.push({
        x: cx, y: cy, vx: Math.cos(a) * v, vy: Math.sin(a) * v, life: rand(0.9, 1.6), age: 0,
        el: el("debris", bits[i % bits.length], { color: f.sp.color, fontSize: `${rand(12, 22)}px` }),
      });
    }
    debris.push({
      x: cx - 30, y: cy - 20, vx: 0, vy: -30, life: 1.2, age: 0,
      el: el("debris boom", "BLUB!", { color: "var(--amber)" }),
    });
    f.el.remove();
    fish.splice(fish.indexOf(f), 1);
    setTimeout(() => { if (mode === "shown") spawnFish(f.sp, true); }, rand(1500, 3500));
  }

  // ---------------------------------------------------------------- food + bubbles
  function dropFood(x, y) {
    for (let i = 0; i < 5 && food.length < MAX_FOOD; i++) {
      food.push({
        x: x + rand(-14, 14), y: y + rand(-6, 6), vy: rand(18, 32), sway: rand(0, 6.28), rest: 0,
        el: el("food", Math.random() < 0.5 ? "·" : "•"),
      });
    }
  }

  function addBubble(x, y) {
    if (bubbles.length >= MAX_BUBBLES) return;
    bubbles.push({
      x: x + rand(-6, 6), y, vy: rand(-75, -40), sway: rand(0, 6.28), age: 0, life: rand(1.4, 2.4),
      el: el("mbubble", ["o", "°", ".", "O"][Math.floor(rand(0, 4))]),
    });
  }

  let lastBubble = 0;
  view.addEventListener("mousemove", (e) => {
    const r = tank.getBoundingClientRect();
    mouse = { x: e.clientX - r.left, y: e.clientY - r.top };
    if (!active() || performance.now() - lastBubble < 35) return;
    lastBubble = performance.now();
    addBubble(mouse.x, mouse.y);
  });
  view.addEventListener("mouseleave", () => { mouse = null; });
  view.addEventListener("click", (e) => {
    if (!active() || e.target.closest("button")) return;
    const r = tank.getBoundingClientRect();
    dropFood(e.clientX - r.left, e.clientY - r.top);
  });

  // ---------------------------------------------------------------- simulation loop
  let last = performance.now(), t = 0;
  function tick(now) {
    requestAnimationFrame(tick);
    const dt = Math.min((now - last) / 1000, 0.05);
    last = now;
    if (mode === "hidden" || W === 0) return;
    t += dt;
    const floor = H - 40;

    if (mode === "leaving") {
      leaveT += dt;
      const allGone = fish.every((f) => f.x < -80 || f.x > W + 80);
      if (allGone || leaveT > LEAVE_TIMEOUT_S) { finishLeaving(); return; }
    }

    // food sinks, rests on the seabed for a while, then dissolves
    for (let i = food.length - 1; i >= 0; i--) {
      const p = food[i];
      if (p.y < floor) { p.y += p.vy * dt; p.x += Math.sin(t * 2 + p.sway) * 8 * dt; } else p.rest += dt;
      if (p.rest > 10) { p.el.remove(); food.splice(i, 1); continue; }
      p.el.style.opacity = p.rest > 7 ? String((10 - p.rest) / 3) : "1";
      p.el.style.transform = `translate(${p.x}px, ${p.y}px)`;
    }

    // fish. Priority: leave > flee from cursor > chase food > wander.
    // (f.x, f.y) is the fish's CENTRE; it grows and turns around that point.
    for (const f of [...fish]) {
      const bw = f.el.offsetWidth, bh = f.el.offsetHeight;
      const w = bw * f.scale, h = bh * f.scale;
      const mouthX = f.x + (f.dir * w) / 2, mouthY = f.y;
      const dm = mouse ? Math.hypot(f.x - mouse.x, f.y - mouse.y) : Infinity;

      if (f.exit) {
        // camera connected: dash off the nearest side
        f.dir = f.exit;
        f.x += f.exit * Math.max(f.speed, 40) * 6 * dt;
      } else if (dm < FLEE_RADIUS + w / 2) {
        // panic: swim directly away from the cursor, faster the closer it is
        const dx = f.x - mouse.x, dy = f.y - mouse.y, d = dm || 1;
        const v = f.speed * (2 + 3 * (1 - dm / (FLEE_RADIUS + w / 2)));
        f.x += (dx / d) * v * dt;
        f.y += (dy / d) * v * dt;
        if (Math.abs(dx) > 2) f.dir = dx > 0 ? 1 : -1;
        f.x = Math.max(w / 2, Math.min(W - w / 2, f.x));   // cornered fish stay in the tank
      } else {
        let target = null, best = Infinity;
        for (const p of food) {
          const d = Math.hypot(p.x - mouthX, p.y - mouthY);
          if (d < best) { best = d; target = p; }
        }
        if (target) {
          if (best < 10 + 6 * f.scale) {           // gulp
            target.el.remove();
            food.splice(food.indexOf(target), 1);
            f.scale += GROW_PER_BITE;
            if (f.scale > MAX_SCALE) { explode(f); continue; }
          } else {
            // Turn around only when the food is clearly behind the fish's CENTRE.
            // (Deciding from the mouth flip-flops: turning moves the mouth to the
            // other side, which then says "turn back" on the next frame.)
            if ((target.x - f.x) * f.dir < -w * 0.3) f.dir = -f.dir;
            const mx = f.x + (f.dir * w) / 2;
            const dx = target.x - mx, dy = target.y - mouthY, d = Math.hypot(dx, dy) || 1;
            const v = f.speed * 2.2;
            f.x += (dx / d) * v * dt;
            f.y += (dy / d) * v * dt;
          }
        } else {
          f.x += f.dir * f.speed * dt;
          f.y += Math.sin(t * 1.3 + f.phase) * 10 * dt;
          if (f.x - w / 2 > W + 30 && f.dir > 0) { f.dir = -1; f.y = rand(0.15, 0.75) * H; }
          if (f.x + w / 2 < -30 && f.dir < 0) { f.dir = 1; f.y = rand(0.15, 0.75) * H; }
        }
      }
      f.y = Math.max(h / 2 + 4, Math.min(floor - h / 2, f.y));
      // mirror the whole glyph string when swimming left: ><> becomes <><
      f.el.style.transform =
        `translate(${f.x - bw / 2}px, ${f.y - bh / 2}px) scale(${f.scale * f.dir}, ${f.scale})`;
    }

    // mouse bubbles rise, wobble and fade
    for (let i = bubbles.length - 1; i >= 0; i--) {
      const b = bubbles[i];
      b.age += dt;
      if (b.age > b.life || b.y < -20) { b.el.remove(); bubbles.splice(i, 1); continue; }
      b.y += b.vy * dt;
      b.x += Math.sin(b.age * 6 + b.sway) * 12 * dt;
      b.el.style.opacity = String(1 - b.age / b.life);
      b.el.style.transform = `translate(${b.x}px, ${b.y}px)`;
    }

    // explosion debris
    for (let i = debris.length - 1; i >= 0; i--) {
      const d = debris[i];
      d.age += dt;
      if (d.age > d.life) { d.el.remove(); debris.splice(i, 1); continue; }
      d.vx *= 1 - 1.8 * dt;            // water drag
      d.vy = d.vy * (1 - 1.8 * dt) + 25 * dt;
      d.x += d.vx * dt; d.y += d.vy * dt;
      d.el.style.opacity = String(1 - d.age / d.life);
      d.el.style.transform = `translate(${d.x}px, ${d.y}px)`;
    }
  }

  SPECIES.forEach((sp) => spawnFish(sp, false));
  requestAnimationFrame(tick);
})();
