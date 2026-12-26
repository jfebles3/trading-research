// Canvas drawing for the app. Every function draws one finished frame; k runs from 0 to 1 while it appears.
const Charts = (() => {
  "use strict";
  const root = document.documentElement;
  const css = name => getComputedStyle(root).getPropertyValue(name).trim();
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const usd = v => (v < 0 ? "−$" : "$") + Math.abs(Math.round(v)).toLocaleString("en-US");
  const money = v => (v > 0 ? "+" : "") + usd(v);
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const hex = c => [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16));
  const mix = (a, b, t) => {
    const from = hex(a), to = hex(b);
    return "#" + from.map((v, i) => Math.round(v + (to[i] - v) * t).toString(16).padStart(2, "0")).join("");
  };
  function random(seed) {
    return () => {
      seed = (seed + 0x6d2b79f5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // One animation per canvas; a new one replaces the old one.
  const running = new Map(), last = new Map();
  function frame(canvas) {
    const w = canvas.clientWidth, h = Math.min(+canvas.dataset.h, Math.max(230, Math.round(w * 1.1))), d = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(w * d) || canvas.height !== Math.round(h * d) || !canvas.style.height) {
      canvas.width = Math.round(w * d);
      canvas.height = Math.round(h * d);
      canvas.style.height = h + "px";
    }
    const g = canvas.getContext("2d");
    g.setTransform(d, 0, 0, d, 0, 0);
    g.clearRect(0, 0, w, h);
    g.font = '12px "Plex Mono", monospace';
    return [g, w, h];
  }
  function paint(canvas, draw, ms = 0) {
    const id = {};
    running.set(canvas, id);
    last.set(canvas, draw);
    const go = k => canvas.clientWidth && draw(...frame(canvas), k);
    if (still || !ms) return go(1);
    let begin;
    const step = now => {
      if (running.get(canvas) !== id) return;
      begin ??= now;
      const k = clamp((now - begin) / ms, 0, 1);
      go(1 - (1 - k) ** 3);
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  function repaint() {
    for (const [canvas, draw] of last) {
      if (!canvas.isConnected) last.delete(canvas);
      else if (canvas.clientWidth) paint(canvas, draw);
    }
  }

  const line = (g, points) => {
    g.beginPath();
    points.forEach((p, i) => g[i ? "lineTo" : "moveTo"](...p));
    g.stroke();
  };
  const say = (g, text, x, y, align = "left", color = "--dim") => {
    g.fillStyle = css(color);
    g.textAlign = align;
    g.fillText(text, x, y);
  };
  function dash(g, x1, y1, x2, y2, color) {
    g.strokeStyle = css(color);
    g.lineWidth = 1;
    g.setLineDash([4, 5]);
    line(g, [[x1, y1], [x2, y2]]);
    g.setLineDash([]);
  }
  function glow(g, color, size, draw) {
    g.shadowColor = color;
    g.shadowBlur = size;
    draw();
    g.shadowBlur = 0;
  }
  const dot = (g, x, y, r) => {
    g.beginPath();
    g.arc(x, y, r, 0, 7);
    g.fill();
  };

  function area(g, values, x, y, base, color) {
    const fill = g.createLinearGradient(0, Math.min(...values.map(y)), 0, base);
    fill.addColorStop(0, color + "55");
    fill.addColorStop(1, color + "05");
    g.fillStyle = fill;
    g.beginPath();
    g.moveTo(x(0), base);
    values.forEach((v, i) => g.lineTo(x(i), y(v)));
    g.lineTo(x(values.length - 1), base);
    g.fill();
    g.strokeStyle = color;
    g.lineWidth = 2.2;
    g.lineJoin = "round";
    glow(g, color, 16, () => line(g, values.map((v, i) => [x(i), y(v)])));
  }

  // Running profit. split marks where the later half begins.
  function curve(values, {split = null, labels = [], plain = false} = {}) {
    return (g, w, h, k) => {
      const right = plain ? 0 : 66, hi = Math.max(...values, 1), lo = Math.min(...values, 0), foot = plain ? 4 : 26;
      const x = i => i / Math.max(1, values.length - 1) * (w - right), y = v => 10 + (hi - v) / (hi - lo || 1) * (h - foot - 14);
      const color = css("--accent"), n = Math.max(2, Math.ceil(values.length * k));
      if (split) {
        g.fillStyle = color + "12";
        g.fillRect(x(split), 0, w - right - x(split), h - foot);
        say(g, "Later years", x(split) + 10, 18);
      }
      dash(g, 0, y(0), w - right, y(0), "--dim");
      area(g, values.slice(0, n), x, y, y(0), color);
      if (plain) return;
      say(g, "$0", w, y(0) + 4, "right");
      if (y(0) - y(hi) > 18) say(g, usd(hi), w, y(hi) + 6, "right", "--ink");
      if (y(lo) - y(0) > 18) say(g, usd(lo), w, y(lo) + 4, "right", "--ink");
      if (labels.length) {
        say(g, labels[0], 0, h - 4);
        say(g, labels[1], w - right, h - 4, "right");
      }
    };
  }

  // Overview: every idea travels until the test that stopped it.
  function race(stages, waiting) {
    // stages: [label, how many got this far]. waiting: family colors of ideas not run yet.
    let ready = null;
    return (g, w, h, k) => {
      const count = stages.length - 1, left = 118, gap = (w - left - 40) / count, gate = i => left + gap * i + gap * .62, mid = h / 2 + 12;
      if (!ready || ready.w !== w) {
        const rnd = random(7), bell = () => (rnd() + rnd() + rnd() + rnd() - 2) / 2;
        const dots = [];
        for (let s = 0; s < count; s++) {
          const lost = stages[s][1] - stages[s + 1][1];
          const spread = clamp(Math.sqrt(lost) * 2.6, 10, h * .44);
          for (let n = 0; n < lost; n++) {
            const back = Math.abs(bell()) * clamp(Math.sqrt(lost) * 5.4, 16, gap * .92) + 9;
            dots.push([gate(s) - back, mid + bell() * spread * 1.25, s, rnd()]);
          }
        }
        ready = {w, dots};
      }
      const accent = css("--accent"), cold = css("--continuation"), size = clamp(w / 700, 1.2, 2);
      const colors = stages.map((_, s) => mix("#3a4156", accent, s / Math.max(1, count - 1)));
      for (const [tx, ty, s, late] of ready.dots) {
        const t = clamp(k * 1.7 - late * .7, 0, 1), px = 20 + (tx - 20) * t, py = mid + (ty - mid) * (.25 + .75 * t);
        g.fillStyle = colors[s];
        g.globalAlpha = s ? .95 : .3 + late * .55;
        const r = size + s * 1.1;
        if (s > 1) glow(g, accent, 14, () => dot(g, px, py, r));
        else g.fillRect(px - r / 2, py - r / 2, r, r);
      }
      g.globalAlpha = 1;
      for (let i = 0; i < count; i++) {
        const x = gate(i), beam = g.createLinearGradient(0, 34, 0, h);
        beam.addColorStop(0, cold + "00");
        beam.addColorStop(.5, i === count - 1 ? accent : cold);
        beam.addColorStop(1, cold + "00");
        g.fillStyle = beam;
        glow(g, i === count - 1 ? accent : cold, 20, () => g.fillRect(x - 1, 34, 2, h - 40));
        if (gap > 110) say(g, stages[i + 1][0], x, 20, "center", "--ink");
      }
      waiting.forEach((color, i) => {
        const rows = 10, x = 18 + Math.floor(i / rows) * 19, y = mid + (i % rows - (rows - 1) / 2) * 24;
        g.fillStyle = color;
        g.globalAlpha = k;
        glow(g, color, 12, () => dot(g, x, y, 4));
      });
      g.globalAlpha = 1;
      if (waiting.length) say(g, `${waiting.length} new, waiting`, 8, h - 8, "left", "--ink");
    };
  }

  // Every Big Search idea as a surface: 72 entry rules by 40 filters.
  function terrain(nets, view) {
    const R = 72, C = 40, grid = Array.from({length: R}, (_, r) => nets.slice(r * C, r * C + C).map(v => v ?? 0));
    const mean = list => list.reduce((a, b) => a + b, 0) / list.length;
    const rows = [...grid.keys()].sort((a, b) => mean(grid[a]) - mean(grid[b]));
    const cols = [...Array(C).keys()].sort((a, b) => mean(grid.map(r => r[a])) - mean(grid.map(r => r[b])));
    // Put the best rules in the middle so the shape reads as one hill.
    const middle = list => [...list.filter((_, i) => i % 2), ...list.filter((_, i) => i % 2 === 0).reverse()];
    const order = middle(rows), across = middle(cols);
    const top = Math.max(...nets.filter(v => v != null), 1), low = Math.min(...nets.filter(v => v != null), -1);
    let points = [];
    const draw = (g, w, h, k) => {
      const a = view.turn, cos = Math.cos(a), sin = Math.sin(a), tilt = .5, wide = Math.min(w * .5, h * .78), tall = wide * .6;
      const accent = css("--accent"), deep = "#1b2740", mud = "#3d5a86";
      const place = (r, c, v) => {
        const x = (r / (R - 1) - .5) * 1.7, z = c / (C - 1) - .5, X = x * cos - z * sin, Z = x * sin + z * cos;
        const up = v > 0 ? v / top * .62 : v / -low * .5;
        return [w / 2 + X * wide, h * .45 + Z * wide * tilt - up * tall * k, Z];
      };
      points = order.map((r, i) => across.map((c, j) => [...place(i, j, grid[r][c]), r, c]));
      const quads = [];
      for (let i = 0; i < R - 1; i++) for (let j = 0; j < C - 1; j++) {
        const p = [points[i][j], points[i + 1][j], points[i + 1][j + 1], points[i][j + 1]];
        quads.push([p, p[0][2] + p[2][2], (grid[p[0][3]][p[0][4]] + grid[p[2][3]][p[2][4]] + grid[p[1][3]][p[1][4]] + grid[p[3][3]][p[3][4]]) / 4]);
      }
      quads.sort((a, b) => a[1] - b[1]);
      for (const [p, , v] of quads) {
        const t = v > 0 ? clamp(v / top * 2.4, .25, 1) : 0;
        g.fillStyle = v > 0 ? mix(mud, accent, t) : mix(mud, deep, clamp(v / low * 1.5, 0, 1));
        g.strokeStyle = v > 0 ? accent + "aa" : "#7fa6dc22";
        g.lineWidth = .6;
        g.beginPath();
        p.forEach((q, i) => g[i ? "lineTo" : "moveTo"](q[0], q[1]));
        g.closePath();
        g.fill();
        g.stroke();
      }
      // The water line: zero profit.
      g.strokeStyle = css("--continuation") + "99";
      g.fillStyle = css("--continuation") + "14";
      g.lineWidth = 1;
      g.beginPath();
      [[0, 0], [R - 1, 0], [R - 1, C - 1], [0, C - 1]].forEach(([r, c], i) => g[i ? "lineTo" : "moveTo"](...place(r, c, 0).slice(0, 2)));
      g.closePath();
      g.fill();
      g.stroke();
      if (view.pick) {
        const hit = points.flat().find(q => q[3] === view.pick[0] && q[4] === view.pick[1]);
        g.fillStyle = css("--ink");
        glow(g, accent, 18, () => dot(g, hit[0], hit[1], 5));
      }
    };
    draw.near = (x, y) => {
      let best = null, far = 16 ** 2;
      for (const row of points) for (const p of row) {
        const d = (p[0] - x) ** 2 + (p[1] - y) ** 2;
        if (d < far || (d === far && p[2] > best[2])) [best, far] = [p, d];
      }
      return best && {rule: best[3], filter: best[4], net: grid[best[3]][best[4]]};
    };
    return draw;
  }

  // Candles with the setup drawn on top. bars are [open, high, low, close] in quarter points.
  function candles({bars, from = 0, to = null, at = null, side = 1, marks = [], levels = [], lines = [], color, fade = 0}) {
    return (g, w, h, k) => {
      const right = 78, foot = 24, end = Math.max(to ?? bars.length, from + 30), slot = (w - right) / (end - from), shown = bars.slice(from, end);
      if (!shown.length) return;
      const x = i => (i - from + .5) * slot;
      const wanted = [...lines.map(l => l.price), ...marks.flatMap(m => [m[4], m[5]])];
      let hi = Math.max(...shown.map(b => b[1]), ...wanted), lo = Math.min(...shown.map(b => b[2]), ...wanted);
      const pad = (hi - lo) * .07 + 4;
      hi += pad;
      lo -= pad;
      const y = v => 6 + (hi - v) / (hi - lo) * (h - foot - 10), price = v => (v / 4).toLocaleString("en-US", {minimumFractionDigits: 2});
      const step = [20, 40, 100, 200, 400, 1000, 2000, 4000].find(s => (hi - lo) / s < 7) ?? 8000;
      for (let v = Math.ceil(lo / step) * step; v < hi; v += step) {
        g.fillStyle = "#ffffff0a";
        g.fillRect(0, y(v), w - right, 1);
        if (!lines.some(l => Math.abs(y(l.price) - y(v)) < 15)) say(g, price(v), w, y(v) + 4, "right");
      }
      for (let m = Math.ceil(from / 30) * 30; m < end; m += 30) {
        const clock = 570 + m;
        if (x(m) > 24 && x(m) < w - right - 20 && (slot > 2 || m % 60 === 30)) say(g, `${Math.floor(clock / 60) > 12 ? Math.floor(clock / 60) - 12 : Math.floor(clock / 60)}:${String(clock % 60).padStart(2, "0")}`, x(m), h - 4, "center");
      }
      for (const [label, v] of levels) {
        if (v == null || v > hi || v < lo) continue;
        g.globalAlpha = .55;
        dash(g, 0, y(v), w - right, y(v), "--dim");
        g.globalAlpha = 1;
        say(g, label, 4, y(v) - 5);
      }
      const tone = color || css("--accent");
      for (const [kind, label, a, b, low, high] of marks) {
        const x1 = Math.max(0, x(Math.max(a, from)) - slot / 2), x2 = x(Math.min(b, end)) + slot / 2;
        if (kind === "zone") {
          g.fillStyle = tone + "26";
          g.strokeStyle = tone + "88";
          g.lineWidth = 1;
          g.beginPath();
          g.roundRect(x1, y(high), (x2 - x1) * k, Math.max(2, y(low) - y(high)), 4);
          g.fill();
          g.stroke();
        } else if (kind === "line") {
          g.strokeStyle = tone;
          g.lineWidth = 1.6;
          glow(g, tone, 10, () => line(g, [[x1, y(low)], [x1 + (x2 - x1) * k, y(low)]]));
        }
      }
      const n = Math.ceil(shown.length * (fade ? 1 : k)), body = Math.max(1, slot * .62);
      for (let i = 0; i < n; i++) {
        const [o, up, down, c] = shown[i], cx = (i + .5) * slot, rise = c >= o;
        const late = fade && from + i > at ? clamp((k * (shown.length - (at - from)) - (from + i - at)) / 3, 0, 1) : 1;
        if (!late) break;
        g.globalAlpha = late;
        g.fillStyle = rise ? "#e9e7e0" : "#6d7690";
        g.fillRect(cx - .5, y(up), 1, y(down) - y(up));
        g.fillRect(cx - body / 2, y(Math.max(o, c)), body, Math.max(1, y(Math.min(o, c)) - y(Math.max(o, c))));
      }
      g.globalAlpha = 1;
      for (const [kind, label, a, , low, high] of marks) {
        const at = clamp(x(Math.max(a, from)), 6, w - right - 110), above = side < 0;
        if (kind === "point") {
          g.fillStyle = tone;
          glow(g, tone, 14, () => dot(g, x(a), y(above ? high : low) + (above ? -9 : 9), 4));
        }
        const ty = kind === "zone" ? y(high) - 7 : kind === "line" ? y(low) - 7 : y(above ? high : low) + (above ? -18 : 25);
        g.globalAlpha = k;
        say(g, label, at, clamp(ty, 14, h - foot - 4), "left", "--ink");
        g.globalAlpha = 1;
      }
      for (const {price: v, label, color: c, start = from} of lines) {
        const paint = css(c);
        g.strokeStyle = paint;
        g.lineWidth = 1.4;
        g.setLineDash([6, 5]);
        line(g, [[x(start), y(v)], [w - right, y(v)]]);
        g.setLineDash([]);
        g.fillStyle = paint;
        g.beginPath();
        g.roundRect(w - right + 6, y(v) - 10, right - 6, 20, 5);
        g.fill();
        say(g, price(v), w - 5, y(v) + 4, "right", "--bg");
        say(g, label, w - right - 6, y(v) - 6, "right", "--ink");
      }
    };
  }

  // Where the account sits between failing and passing.
  function gauge({balance, floor, target}) {
    return (g, w, h, k) => {
      const lo = Math.min(floor, -200000) * 1.05, hi = Math.max(target, balance) * 1.05, y = v => 12 + (hi - v) / (hi - lo) * (h - 24), wide = 64;
      g.fillStyle = "#ffffff0a";
      g.beginPath();
      g.roundRect(0, y(target), wide, y(floor) - y(target), 12);
      g.fill();
      const color = css("--accent"), now = floor + (balance - floor) * k, fill = g.createLinearGradient(0, y(now), 0, y(floor));
      fill.addColorStop(0, color);
      fill.addColorStop(1, color + "22");
      g.fillStyle = fill;
      glow(g, color, 22, () => {
        g.beginPath();
        g.roundRect(0, y(now), wide, Math.max(2, y(floor) - y(now)), 12);
        g.fill();
      });
      const spots = [[target, "Pass at " + usd(target / 100), "--good"], [balance, "Now " + money(balance / 100), "--ink"], [floor, "Fail at " + usd(floor / 100), "--bad"]];
      let before = -99;
      for (const [v, label, tone] of spots) {
        const at = Math.max(y(v), before + 18);
        before = at;
        g.fillStyle = css(tone);
        g.fillRect(wide + 8, y(v) - 1, 14, 2);
        g.font = '14px "Plex Sans", sans-serif';
        say(g, label, wide + 32, at + 5, "left", "--ink");
      }
    };
  }

  function fan(paths, [target, floor]) {
    return (g, w, h, k) => {
      const right = 70, days = 60, hi = target * 1.14, lo = floor * 1.12, x = d => d / days * (w - right), y = v => 8 + (hi - clamp(v, lo, hi)) / (hi - lo) * (h - 34);
      const n = days * k, tone = {passed: css("--good"), failed: css("--bad"), open: css("--dim")};
      g.lineWidth = 1.1;
      for (const {path, end} of paths) {
        const last = path.length - 1, stop = Math.min(last, Math.floor(n)), done = stop === last;
        g.strokeStyle = done ? tone[end] : tone.open;
        g.globalAlpha = done && end !== "open" ? .34 : .2;
        line(g, path.slice(0, stop + 1).map((v, i) => [x(i), y(v)]));
        if (done && end !== "open") {
          g.globalAlpha = 1;
          g.fillStyle = tone[end];
          glow(g, tone[end], 10, () => dot(g, x(last), y(path[last]), 2.4));
        }
      }
      g.globalAlpha = 1;
      dash(g, 0, y(target), w - right, y(target), "--good");
      dash(g, 0, y(floor), w - right, y(floor), "--bad");
      say(g, money(target), w, y(target) + 4, "right", "--ink");
      say(g, money(floor), w, y(floor) + 4, "right", "--ink");
      say(g, "Pass", 2, y(target) - 7, "left", "--ink");
      say(g, w < 480 ? "Loss limit, day 1" : "Loss limit on day 1. It moves up as the account grows.", 2, y(floor) + 17);
      say(g, "Day 60", w - right, h - 2, "right");
    };
  }

  function results(nets, pick = null) {
    return (g, w, h, k) => {
      const top = Math.max(...nets.map(Math.abs), 1), mid = h / 2, slot = Math.min(48, w / nets.length), body = Math.max(1.5, slot * .7);
      g.fillStyle = css("--line");
      g.fillRect(0, mid, w, 1);
      nets.forEach((v, i) => {
        const t = clamp(k * 1.6 - i / nets.length * .6, 0, 1), tall = Math.abs(v) / top * (mid - 12) * t, tone = css(v < 0 ? "--bad" : "--good");
        g.fillStyle = tone;
        g.globalAlpha = pick == null || pick === i ? 1 : .35;
        const bar = () => {
          g.beginPath();
          g.roundRect(i * slot + 1, v < 0 ? mid + 1 : mid - tall, body, Math.max(1, tall), 3);
          g.fill();
        };
        pick === i ? glow(g, tone, 16, bar) : bar();
      });
      g.globalAlpha = 1;
    };
  }

  // One picture for each test on the Report screen.
  function histogram(values, {mark = null, label = "", limit = false} = {}) {
    return (g, w, h, k) => {
      const lo = Math.min(...values, mark ?? Infinity, limit ? 0 : Infinity), hi = Math.max(...values, mark ?? -Infinity), pad = (hi - lo) * .04 || 1;
      const n = 40, bins = Array(n).fill(0), x = v => (v - lo + pad) / (hi - lo + 2 * pad) * w, floor = h - 22, slot = w / n;
      for (const v of values) bins[clamp(Math.floor(x(v) / slot), 0, n - 1)]++;
      const most = Math.max(...bins);
      bins.forEach((c, i) => {
        const tall = c / most * (floor - 24) * k, over = mark != null && (i + .5) * slot > x(mark);
        g.fillStyle = css(over ? (limit ? "--bad" : "--good") : "--accent");
        g.globalAlpha = .85;
        g.beginPath();
        g.roundRect(i * slot + 1, floor - tall, slot - 2, tall, 2);
        g.fill();
      });
      g.globalAlpha = 1;
      if (mark != null) {
        dash(g, x(mark), 18, x(mark), floor, limit ? "--bad" : "--ink");
        say(g, label, clamp(x(mark), 60, w - 60), 11, "center", "--ink");
      }
      say(g, usd(lo), 0, h - 4);
      say(g, usd(hi), w, h - 4, "right");
    };
  }
  const pictures = {
    "Enough trades": r => (g, w, h, k) => {
      const most = Math.max(...r.years.map(y => y[1] + y[2]), 1), slot = w / r.years.length, room = h - 42;
      r.years.forEach(([year, done, skipped], i) => {
        const x = i * slot + 3, wide = slot - 6, a = done / most * room * k, b = skipped / most * room * k;
        g.fillStyle = css("--accent");
        g.beginPath();
        g.roundRect(x, h - 22 - a, wide, a, 4);
        g.fill();
        g.fillStyle = "#ffffff1c";
        g.fillRect(x, h - 24 - a - b, wide, b);
        say(g, String(year).slice(2), x + wide / 2, h - 4, "center");
        say(g, done, x + wide / 2, h - 29 - a - b, "center", "--ink");
      });
    },
    "Profit after costs": r => curve(r.curve, {}),
    "Profit with higher costs": r => (g, w, h, k) => {
      const most = Math.max(Math.abs(r.net), Math.abs(r.stressed), 1);
      [["Normal costs", r.net], ["Higher costs", r.stressed]].forEach(([label, v], i) => {
        const y = 16 + i * 62, wide = Math.abs(v) / most * (w - 90) * k;
        say(g, label, 0, y);
        g.fillStyle = css(v < 0 ? "--bad" : i ? "--accent" : "--dim");
        g.beginPath();
        g.roundRect(0, y + 10, Math.max(3, wide), 24, 6);
        g.fill();
        say(g, money(v / 100), wide + 10, y + 27, "left", "--ink");
      });
    },
    "Nearby settings work": r => (g, w, h, k) => {
      const across = Math.ceil(r.nearby.length / 2), wide = w / across, tall = h / 2;
      r.nearby.forEach((v, i) => {
        const x = i % across * wide + 3, y = Math.floor(i / across) * tall + 3, tone = css(v > 0 ? "--accent" : "--line");
        g.fillStyle = tone;
        g.globalAlpha = clamp(k * r.nearby.length - i, 0, 1) * (v > 0 ? .9 : 1);
        g.beginPath();
        g.roundRect(x, y, wide - 6, tall - 6, 10);
        g.fill();
        g.globalAlpha = 1;
        if (Math.abs(v) > 1) say(g, money(v / 100), x + wide / 2 - 3, y + tall / 2 + 1, "center", v > 0 ? "--on" : "--ink");
      });
    },
    "More than luck": r => (g, w, h, k) => {
      const all = [...r.scores, r.luck, r.sharpe].filter(v => v != null), lo = Math.min(...all), hi = Math.max(...all), pad = (hi - lo) * .06 || .01;
      const x = v => (v - lo + pad) / (hi - lo + 2 * pad) * w, floor = h - 22, piles = {};
      for (const v of [...r.scores].sort((a, b) => a - b)) {
        const slot = Math.round(x(v) / 11), n = piles[slot] = (piles[slot] || 0) + 1, ours = v === r.sharpe;
        g.fillStyle = css(ours ? "--accent" : "--dim");
        g.globalAlpha = ours ? 1 : .5;
        const draw = () => dot(g, slot * 11, floor - (n - .5) * 11 * k, ours ? 7 : 4.5);
        ours ? glow(g, css("--accent"), 18, draw) : draw();
        g.globalAlpha = 1;
        if (ours) say(g, "This idea", clamp(slot * 11, 34, w - 34), floor - n * 11 * k - 12, "center", "--ink");
      }
      if (r.luck != null) {
        dash(g, x(r.luck), 20, x(r.luck), floor, "--bad");
        say(g, "Luck alone", clamp(x(r.luck), 40, w - 40), 12, "center", "--ink");
      }
      say(g, "Weak", 0, h - 4);
      say(g, "Strong", w, h - 4, "right");
    },
    "Survives bad order": r => (g, w, h, k) => {
      const all = r.paths.flat(), hi = Math.max(...all, 1), lo = Math.min(...all, 0), y = v => 8 + (hi - v) / (hi - lo) * (h - 18), n = Math.max(2, Math.ceil(91 * k));
      dash(g, 0, y(0), w - 62, y(0), "--dim");
      g.strokeStyle = css("--accent");
      g.globalAlpha = .3;
      for (const p of r.paths) line(g, p.slice(0, n).map((v, i) => [i / 90 * (w - 62), y(v)]));
      g.globalAlpha = 1;
      say(g, usd(hi), w, y(hi) + 8, "right");
      say(g, "$0", w, y(0) + 4, "right");
    },
    "Survives remixed history": r => histogram(r.drops, {mark: r.limit / 100, label: "Limit " + usd(r.limit / 100), limit: true}),
    "Beats random entries": r => histogram(r.control, {mark: r.net / 100, label: "This idea " + money(r.net / 100)}),
    "Pays after firm fees": r => (g, w, h, k) => {
      const list = Object.values(r.firms), most = Math.max(...list.map(f => Math.abs(f.result.mean_net_cents)), 1);
      list.forEach((f, i) => {
        const y = 14 + i * 47, v = f.result.mean_net_cents, wide = Math.abs(v) / most * (w - 135) * k;
        say(g, f.rules.name.split(",")[0], 0, y);
        g.fillStyle = css(v < 0 ? "--bad" : "--accent");
        g.beginPath();
        g.roundRect(0, y + 7, Math.max(3, wide), 17, 5);
        g.fill();
        say(g, money(v / 100) + " a year", wide + 12, y + 20, "left", "--ink");
      });
    },
  };
  pictures["Keeps its strength"] = r => (g, w, h, k) => {
    const all = r.folds.flat().filter(v => v != null), hi = Math.max(...all, 0), lo = Math.min(...all, 0), y = v => 10 + (hi - v) / (hi - lo || 1) * (h - 22), slot = w / r.folds.length;
    dash(g, 0, y(0), w, y(0), "--dim");
    r.folds.forEach(([a, b], i) => {
      if (a == null || b == null) return;
      const x = (i + .5) * slot, v = a + (b - a) * k;
      g.strokeStyle = "#ffffff2a";
      g.lineWidth = 3;
      line(g, [[x, y(a)], [x, y(v)]]);
      for (const [q, tone] of [[a, "--ink"], [v, b < 0 ? "--bad" : "--good"]]) {
        g.fillStyle = css(tone);
        dot(g, x, y(q), 4.5);
      }
    });
  };
  pictures["Holds up in later years"] = r => (g, w, h, k) => {
    const pair = [["Early half", r.first ?? 0], ["Later half", r.second ?? 0]], most = Math.max(...pair.map(p => Math.abs(p[1])), 1e-9), mid = h * .56;
    dash(g, 0, mid, w, mid, "--dim");
    pair.forEach(([label, v], i) => {
      const x = w * (.18 + i * .36), tall = Math.abs(v) / most * (h * .4) * k;
      g.fillStyle = css(v < 0 ? "--bad" : i ? "--accent" : "--dim");
      g.beginPath();
      g.roundRect(x, v < 0 ? mid : mid - tall, w * .28, Math.max(2, tall), 6);
      g.fill();
      say(g, label, x + w * .14, h - 4, "center");
    });
  };

  return {css, still, usd, money, clamp, paint, repaint, curve, race, terrain, candles, gauge, fan, results, pictures};
})();
