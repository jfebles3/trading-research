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
    const w = canvas.clientWidth, d = window.devicePixelRatio || 1;
    let h = Math.min(+canvas.dataset.h, Math.max(230, Math.round(w * 1.1)));
    // data-fill: reach down to the bottom of the window, never shorter than data-h
    if ("fill" in canvas.dataset && innerWidth > 1260) h = Math.max(h, Math.round(innerHeight - canvas.getBoundingClientRect().top - scrollY - 54));
    if (canvas.width !== Math.round(w * d) || canvas.height !== Math.round(h * d) || !canvas.style.height) {
      canvas.width = Math.round(w * d);
      canvas.height = Math.round(h * d);
      canvas.style.height = h + "px";
    }
    const g = canvas.getContext("2d");
    g.setTransform(d, 0, 0, d, 0, 0);
    g.clearRect(0, 0, w, h);
    g.font = '500 12.5px Geist, sans-serif';
    return [g, w, h];
  }
  function paint(canvas, draw, ms = 0, ease = k => 1 - (1 - k) ** 3) {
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
      go(ease(k));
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
  const dot = (g, x, y, r) => {
    g.beginPath();
    g.arc(x, y, r, 0, 7);
    g.fill();
  };

  // The gunmetal fade, left to right
  function blend(g, w) {
    const stops = css("--sweep").split(" "), fill = g.createLinearGradient(0, 0, w, 0);
    stops.forEach((c, i) => fill.addColorStop(i / (stops.length - 1), c));
    return fill;
  }
  function area(g, values, x, y, base) {
    const color = blend(g, x(values.length - 1));
    g.globalAlpha = .11;
    g.fillStyle = color;
    g.beginPath();
    g.moveTo(x(0), base);
    values.forEach((v, i) => g.lineTo(x(i), y(v)));
    g.lineTo(x(values.length - 1), base);
    g.fill();
    g.globalAlpha = 1;
    g.strokeStyle = color;
    g.lineWidth = 2;
    g.lineJoin = "round";
    line(g, values.map((v, i) => [x(i), y(v)]));
  }

  // Round numbers for a few faint lines across a chart.
  function rungs(lo, hi) {
    const raw = (hi - lo) / 4 || 1, size = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].find(s => s * size >= raw) * size, out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) out.push(Math.round(v));
    return out;
  }
  function scale(g, lo, hi, y, wide, w, skip = []) {
    for (const v of rungs(lo, hi)) {
      g.fillStyle = "#ffffff0d";
      g.fillRect(0, y(v), wide, 1);
      if (!skip.some(s => Math.abs(y(s) - y(v)) < 15)) say(g, usd(v), w, y(v) + 4, "right");
    }
  }
  function years(g, ticks, x, h) {
    let before = -99;
    for (const [i, label] of ticks) {
      if (x(i) - before < 52) continue;
      before = x(i);
      say(g, label, x(i), h - 4);
    }
  }
  function cross(g, x, y, foot, color) {
    g.fillStyle = "#ffffff40";
    g.fillRect(x, 0, 1, foot);
    g.fillStyle = color;
    dot(g, x, y, 4.5);
  }

  // Running profit. split marks where the later half begins, ticks are [position, label], pick is the point under the mouse.
  function curve(values, {split = null, ticks = [], plain = false, pick = null} = {}) {
    return (g, w, h, k) => {
      const right = plain ? 0 : 70, hi = Math.max(...values, 1), lo = Math.min(...values, 0), foot = plain ? 4 : 26;
      const x = i => i / Math.max(1, values.length - 1) * (w - right), y = v => 10 + (hi - v) / (hi - lo || 1) * (h - foot - 14);
      const color = css("--chart"), n = Math.max(2, Math.ceil(values.length * k));
      if (split) {
        g.fillStyle = "#ffffff08";
        g.fillRect(x(split), 0, w - right - x(split), h - foot);
        say(g, "Later years", x(split) + 10, 18);
      }
      const end = values.at(-1);
      if (!plain) scale(g, lo, hi, y, w - right, w, [end]);
      dash(g, 0, y(0), w - right, y(0), "--dim");
      area(g, values.slice(0, n), x, y, y(0));
      if (plain) return;
      if (k === 1) say(g, usd(end), w, y(end) + 4, "right", "--ink");
      years(g, ticks, x, h);
      if (pick != null) cross(g, x(pick), y(values[pick]), h - foot, color);
    };
  }

  // The practice account between the line where it passes and the line where it fails.
  function account(values, target, floor, pick = null) {
    return (g, w, h, k) => {
      const pad = (target - floor) * .08, hi = Math.max(target, ...values) + pad, lo = Math.min(floor, ...values) - pad;
      const x = i => i / Math.max(1, values.length - 1) * (w - 6), y = v => (hi - v) / (hi - lo) * h, at = pick ?? values.length - 1;
      g.fillStyle = "#ffffff1a";
      g.fillRect(0, y(0), w, 1);
      dash(g, 0, y(target), w, y(target), "--dim");
      dash(g, 0, y(floor), w, y(floor), "--dim");
      say(g, "Passes at " + money(target), 0, y(target) + 19);
      if (values.length > 1) area(g, values.slice(0, Math.max(2, Math.ceil(values.length * k))), x, y, y(floor));
      say(g, "Fails at " + usd(floor), 0, y(floor) - 9);
      if (k < 1) return;
      g.fillStyle = css("--panel");
      dot(g, x(at), y(values[at]), 7);
      g.fillStyle = blend(g, w);
      dot(g, x(at), y(values[at]), 4.5);
    };
  }

  // How far below its best point the account sat. limits are [dollars, label].
  function under(values, limits, {ticks = [], pick = null} = {}) {
    return (g, w, h, k) => {
      const right = 70, foot = 26, lo = Math.min(...values, ...limits.map(l => -l[0])) * 1.08 || -1;
      const x = i => i / Math.max(1, values.length - 1) * (w - right), y = v => 8 + v / lo * (h - foot - 12);
      const n = Math.max(2, Math.ceil(values.length * k)), color = css("--dim");
      scale(g, lo, 0, y, w - right, w, limits.map(l => -l[0]));
      g.fillStyle = color + "38";
      g.beginPath();
      g.moveTo(0, y(0));
      values.slice(0, n).forEach((v, i) => g.lineTo(x(i), y(v)));
      g.lineTo(x(Math.min(n, values.length) - 1), y(0));
      g.fill();
      g.strokeStyle = color;
      g.lineWidth = 1.4;
      line(g, values.slice(0, n).map((v, i) => [x(i), y(v)]));
      for (const [v, label] of limits) {
        dash(g, 0, y(-v), w - right, y(-v), "--bad");
        say(g, usd(-v), w, y(-v) + 4, "right", "--ink");
        say(g, label, 4, y(-v) - 6, "left", "--ink");
      }
      years(g, ticks, x, h);
      if (pick != null) cross(g, x(pick), y(values[pick]), h - foot, css("--ink"));
    };
  }

  // Every bot on one scale. The picked one is lit, the rest stay gray.
  function compare(lines, picked) {
    return (g, w, h, k) => {
      const every = lines.flatMap(l => l.values), hi = Math.max(...every, 1), lo = Math.min(...every, 0), most = Math.max(2, ...lines.map(l => l.values.length));
      const right = 70, foot = 26, x = i => i / (most - 1) * (w - right), y = v => 12 + (hi - v) / (hi - lo) * (h - foot - 18);
      const lit = lines.find(l => l.key === picked), end = lit?.values.at(-1);
      scale(g, lo, hi, y, w - right, w, lit ? [end] : []);
      dash(g, 0, y(0), w - right, y(0), "--dim");
      for (const l of [...lines.filter(l => l !== lit), ...(lit ? [lit] : [])]) {
        const shown = l.values.slice(0, Math.max(2, Math.ceil(l.values.length * k))), last = shown.length - 1;
        g.strokeStyle = g.fillStyle = l === lit ? blend(g, w - right) : css("--dim");
        g.globalAlpha = l === lit ? 1 : .45;
        g.lineWidth = l === lit ? 2.4 : 1.3;
        line(g, shown.map((v, i) => [x(i), y(v)]));
        dot(g, x(last), y(shown[last]), l === lit ? 4.5 : 2.5);
        g.globalAlpha = 1;
      }
      if (lit) {
        const at = x(lit.values.length - 1), size = g.measureText(lit.name).width, left = at + 10 + size > w - right - 4, ty = clamp(y(end) - 14, 14, h - foot);
        g.fillStyle = css("--panel");
        g.fillRect(left ? at - 14 - size : at + 6, ty - 13, size + 8, 18);
        say(g, usd(end), w, y(end) + 4, "right", "--ink");
        say(g, lit.name, at + (left ? -10 : 10), ty, left ? "right" : "left", "--ink");
      }
      say(g, "First trade", 0, h - 4);
      say(g, `Trade ${most - 1}`, w - right, h - 4, "right");
    };
  }

  // Overview: one square per idea. They all start lit and go out at the test that stopped them.
  const steps = n => {
    const stops = [css("--off"), ...css("--sweep").split(" ")];
    return Array.from({length: n}, (_, i) => {
      const at = i / Math.max(1, n - 1) * (stops.length - 1), from = Math.min(Math.floor(at), stops.length - 2);
      return mix(stops[from], stops[from + 1], at - from);
    });
  };
  function squares(counts, failed) {
    // counts: ideas stopped at each test, then passed, then not run yet.
    const total = counts.reduce((a, b) => a + b, 0), rnd = random(7), late = Array.from({length: total}, rnd);
    return (g, w, h, k) => {
      const rows = Math.max(1, Math.floor(h / Math.sqrt(w * h / total))), size = w / Math.ceil(total / rows), tall = h / rows, lit = css("--chart");
      const colors = [...steps(failed), css("--good"), css("--ink")];
      let i = 0;
      counts.forEach((n, stage) => {
        for (const end = i + n; i < end; i++) {
          g.fillStyle = stage >= failed || k * (failed + .4) > stage + late[i] ? colors[stage] : lit;
          g.fillRect(Math.floor(i / rows) * size, i % rows * tall, size * .78, tall * .78);
        }
      });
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
      const a = view.turn, cos = Math.cos(a), sin = Math.sin(a), tilt = .62, wide = Math.min(w * .5, h * .78), tall = wide * .75;
      const accent = css("--chart"), deep = "#0e0e0f";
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
      const face = ([p, , v]) => {
        const t = v > 0 ? clamp(v / top * 2.4, .25, 1) : 0;
        g.fillStyle = v > 0 ? mix("#6a6a70", accent, t) : mix("#29292c", deep, clamp(v / low * 1.5, 0, 1));
        g.strokeStyle = v > 0 ? accent + "cc" : "#ffffff0d";
        g.lineWidth = .6;
        g.beginPath();
        p.forEach((q, i) => g[i ? "lineTo" : "moveTo"](q[0], q[1]));
        g.closePath();
        g.fill();
        g.stroke();
      };
      // Losing ground first, then the flat $0 plane over it, then the profitable peaks on top.
      quads.filter(q => q[2] <= 0).forEach(face);
      const corners = [[0, 0], [R - 1, 0], [R - 1, C - 1], [0, C - 1]].map(([r, c]) => place(r, c, 0));
      g.strokeStyle = css("--ink") + "bb";
      g.fillStyle = css("--ink") + "2e";
      g.lineWidth = 1.5;
      g.beginPath();
      corners.forEach((q, i) => g[i ? "lineTo" : "moveTo"](q[0], q[1]));
      g.closePath();
      g.fill();
      g.stroke();
      quads.filter(q => q[2] > 0).forEach(face);
      const edge = corners.reduce((m, q) => (q[0] < m[0] ? q : m));
      g.font = "600 15px Geist, sans-serif";
      g.fillStyle = css("--ink");
      g.fillText("$0", edge[0] + 12, edge[1] - 2);
      if (view.pick) {
        const hit = points.flat().find(q => q[3] === view.pick[0] && q[4] === view.pick[1]);
        g.fillStyle = css("--ink");
        dot(g, hit[0], hit[1], 5);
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

  // A minute bar part way through: out to one end, across to the other, then to its close. The real path inside a minute is unknown.
  function forming([o, up, down, c], part) {
    const stops = c >= o ? [o, down, up, c] : [o, up, down, c], leg = Math.min(2, Math.floor(part * 3)), t = part * 3 - leg, close = stops[leg] + (stops[leg + 1] - stops[leg]) * t * t * (3 - 2 * t);
    const seen = [...stops.slice(0, leg + 1), close];
    return [o, Math.max(...seen), Math.min(...seen), close];
  }
  // Candles with the setup drawn on top. bars are [open, high, low, close] in quarter points.
  function candles({bars, from = 0, to = null, at = null, side = 1, marks = [], levels = [], lines = [], fade = 0, last = false, view = null, glide = 1, trades = []}) {
    // view remembers what the chart last showed, so the next minutes slide in from there. glide is how far the price scale gets this time.
    const wanted = [...lines.map(l => l.price), ...marks.flatMap(m => [m[4], m[5]])], old = view?.now;
    const reach = (list, more = []) => {
      const hi = Math.max(...list.map(b => b[1]), ...more), lo = Math.min(...list.map(b => b[2]), ...more), pad = (hi - lo) * .07 + 4;
      return [hi + pad, lo - pad];
    };
    to = Math.max(to ?? bars.length, from + 30);
    let [top, bottom] = reach(bars.slice(from, to), wanted);
    if (old) {
      // Hold the price scale still until prices leave it or fill little of it, then leave spare room.
      const [, , , high, low] = view.goal, spare = (top - bottom) * .12;
      [top, bottom] = top <= high && bottom >= low && top - bottom > (high - low) * .5 ? [high, low] : [top + spare, bottom - spare];
    }
    const goal = [from, to, bars.length, top, bottom];
    if (view) view.goal = goal;
    return (g, w, h, k) => {
      const now = old ? goal.map((v, i) => old[i] + (v - old[i]) * (i > 2 ? k * glide : k)) : goal, [from, end, head] = now, first = Math.floor(from);
      const right = 78, foot = 24, slot = (w - right) / (end - from), shown = bars.slice(first, Math.min(Math.ceil(end), Math.ceil(head)));
      if (!shown.length) return;
      if (head % 1) shown[shown.length - 1] = forming(shown.at(-1), head % 1);
      const x = i => (i - from + .5) * slot;
      let [, , , hi, lo] = now;
      if (old) hi = Math.max(hi, ...shown.map(b => b[1] + 4)), lo = Math.min(lo, ...shown.map(b => b[2] - 4));
      if (view) view.now = [from, end, head, hi, lo];
      const drawn = old ? 1 : k;
      const y = v => 6 + (hi - v) / (hi - lo) * (h - foot - 10), price = v => (Math.round(v) / 4).toLocaleString("en-US", {minimumFractionDigits: 2});
      const close = last ? shown.at(-1)[3] : null, step = [20, 40, 100, 200, 400, 1000, 2000, 4000].find(s => (hi - lo) / s < 7) ?? 8000;
      for (let v = Math.ceil(lo / step) * step; v < hi; v += step) {
        g.fillStyle = "#ffffff0a";
        g.fillRect(0, y(v), w - right, 1);
        if (!lines.some(l => Math.abs(y(l.price) - y(v)) < 15) && !(close != null && Math.abs(y(close) - y(v)) < 15)) say(g, price(v), w, y(v) + 4, "right");
      }
      for (let m = Math.ceil(from / 30) * 30; m < end; m += 30) {
        const clock = 570 + m;
        if (x(m) > 24 && x(m) < w - right - 20 && (slot > 2 || m % 60 === 30)) say(g, `${Math.floor(clock / 60) > 12 ? Math.floor(clock / 60) - 12 : Math.floor(clock / 60)}:${String(clock % 60).padStart(2, "0")}`, x(m), h - 4, "center");
      }
      // A panel-colored backing keeps a label readable where it crosses candles.
      const tag = (text, tx, ty, align, color) => {
        const half = g.measureText(text).width;
        g.fillStyle = css("--panel") + "e6";
        g.fillRect(align === "right" ? tx - half - 3 : align === "center" ? tx - half / 2 - 3 : tx - 3, ty - 12, half + 6, 16);
        say(g, text, tx, ty, align, color);
      };
      const seen = levels.filter(([, v]) => v != null && v <= hi && v >= lo).sort((a, b) => b[1] - a[1]);
      g.globalAlpha = .55;
      for (const [, v] of seen) dash(g, 0, y(v), w - right, y(v), "--dim");
      g.globalAlpha = 1;
      const tone = css("--chart");
      for (const [kind, label, a, b, low, high] of marks) {
        const x1 = Math.max(0, x(Math.max(a, from)) - slot / 2), x2 = x(Math.min(b, end)) + slot / 2;
        if (kind === "zone") {
          g.fillStyle = tone + "26";
          g.strokeStyle = tone + "88";
          g.lineWidth = 1;
          g.beginPath();
          g.roundRect(x1, y(high), (x2 - x1) * drawn, Math.max(2, y(low) - y(high)), 4);
          g.fill();
          g.stroke();
        } else if (kind === "line") {
          g.strokeStyle = tone;
          g.lineWidth = 1.6;
          line(g, [[x1, y(low)], [x1 + (x2 - x1) * drawn, y(low)]]);
        }
      }
      const n = Math.ceil(shown.length * (fade ? 1 : drawn)), body = Math.max(1, slot * (view ? .72 : .62)), wick = view ? 1.5 : 1, soft = Math.min(2, body / 5);
      for (let i = 0; i < n; i++) {
        const [o, up, down, c] = shown[i], cx = x(first + i), rise = c >= o;
        const late = fade && first + i > at ? clamp((k * (shown.length - (at - first)) - (first + i - at)) / 3, 0, 1) : 1;
        if (!late) break;
        g.globalAlpha = late;
        g.fillStyle = css(rise ? "--good" : "--bad");
        g.fillRect(cx - wick / 2, y(up), wick, y(down) - y(up));
        g.beginPath();
        g.roundRect(cx - body / 2, y(Math.max(o, c)), body, Math.max(1, y(Math.min(o, c)) - y(Math.max(o, c))), soft);
        g.fill();
      }
      g.globalAlpha = 1;
      // Level names sit over the candles, and under their line when the name above is too close
      let above = -99;
      for (const [label, v] of seen) {
        above = y(v) - 5 < above + 17 ? y(v) + 15 : y(v) - 5;
        tag(label, 4, above, "left", "--dim");
      }
      for (const [kind, label, a, , low, high] of marks) {
        const at = clamp(x(Math.max(a, from)), 6, w - right - 110), above = side < 0;
        if (kind === "point") {
          g.fillStyle = tone;
          dot(g, x(a), y(above ? high : low) + (above ? -9 : 9), 4);
        }
        const ty = kind === "zone" ? y(high) - 7 : kind === "line" ? y(low) - 7 : y(above ? high : low) + (above ? -18 : 25);
        g.globalAlpha = drawn;
        tag(label, at, clamp(ty, 14, h - foot - 4), "left", "--ink");
        g.globalAlpha = 1;
      }
      // Where bots got in and out: an arrow in the trade's direction, then a dot with the result.
      for (const t of trades) {
        const x1 = x(t.opened), y1 = y(t.entry), x2 = x(t.closed), y2 = y(t.exit), up = t.side > 0 ? 1 : -1, won = t.net < 0 ? "--bad" : "--good";
        if (x2 < 0 || x1 > w - right) continue;
        g.strokeStyle = css(won);
        g.lineWidth = 1.5;
        line(g, [[x1, y1], [x2, y2]]);
        const base = y(bars[t.opened][up > 0 ? 2 : 1]) + up * 6;
        g.fillStyle = css("--ink");
        g.beginPath();
        g.moveTo(x1, base);
        g.lineTo(x1 - 6, base + up * 10);
        g.lineTo(x1 + 6, base + up * 10);
        g.fill();
        if (x1 > 0) tag(t.label, clamp(x1, g.measureText(t.label).width / 2 + 4, w - right - 50), base + (up > 0 ? 25 : -16), "center", "--ink");
        g.fillStyle = css(won);
        dot(g, x2, y2, 4.5);
        tag(money(t.net / 100), Math.min(x2 + 9, w - right - 48), y2 + 4, "left", won);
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
        tag(label, w - right - 6, y(v) - 6, "right", "--ink");
      }
      if (close != null) {
        // Tag at the last close; nudged clear of the setup tags, with a tick back to the true price.
        let ty = y(close);
        for (const l of [...lines].sort((a, b) => Math.abs(y(a.price) - ty) - Math.abs(y(b.price) - ty))) if (Math.abs(y(l.price) - ty) < 23) ty = y(l.price) + (ty >= y(l.price) ? 23 : -23);
        ty = clamp(ty, 11, h - foot - 11);
        g.globalAlpha = .55;
        g.strokeStyle = tone;
        g.lineWidth = 1;
        g.setLineDash([2, 4]);
        line(g, [[0, y(close)], [w - right, y(close)]]);
        g.setLineDash([]);
        line(g, [[w - right, y(close)], [w - right + 6, ty]]);
        g.globalAlpha = 1;
        g.fillStyle = tone;
        g.beginPath();
        g.roundRect(w - right + 6, ty - 10, right - 6, 20, 5);
        g.fill();
        say(g, price(close), w - 5, ty + 4, "right", "--on");
      }
    };
  }

  // Many accounts at once: faint paths, a band holding 8 in 10 of them each day and the middle one.
  // An account that already ended keeps its last value, so the band always counts every account.
  function fan(paths, [target, floor]) {
    const days = 60, spread = Array.from({length: days + 1}, (_, d) => paths.map(p => p.path[Math.min(d, p.path.length - 1)]).sort((a, b) => a - b));
    const at = (v, q) => v[Math.round((v.length - 1) * q)];
    return (g, w, h, k) => {
      const right = 70, hi = target * 1.14, lo = floor * 1.12, x = d => d / days * (w - right), y = v => 8 + (hi - clamp(v, lo, hi)) / (hi - lo) * (h - 34);
      const n = days * k, tone = {passed: css("--good"), failed: css("--bad"), open: css("--dim")}, upto = Math.min(days, Math.ceil(n));
      const days0 = Array.from({length: upto + 1}, (_, d) => d);
      g.strokeStyle = css("--ink");
      g.lineWidth = 1;
      g.globalAlpha = .06;
      for (const {path} of paths) line(g, path.slice(0, Math.floor(n) + 1).map((v, i) => [x(i), y(v)]));
      g.globalAlpha = 1;
      g.globalAlpha = .2;
      g.fillStyle = blend(g, w - right);
      g.beginPath();
      days0.forEach(d => g.lineTo(x(d), y(at(spread[d], .9))));
      [...days0].reverse().forEach(d => g.lineTo(x(d), y(at(spread[d], .1))));
      g.fill();
      g.globalAlpha = 1;
      g.strokeStyle = blend(g, w - right);
      g.lineWidth = 2.4;
      g.lineJoin = "round";
      line(g, days0.map(d => [x(d), y(at(spread[d], .5))]));
      dash(g, 0, y(target), w - right, y(target), "--good");
      dash(g, 0, y(floor), w - right, y(floor), "--bad");
      for (const {path, end} of paths) {
        const last = path.length - 1;
        if (last > n) continue;
        g.fillStyle = g.strokeStyle = tone[end];
        g.lineWidth = 1.4;
        if (end === "open") { g.beginPath(); g.arc(x(last), y(path[last]), 2.6, 0, 7); g.stroke(); }
        else dot(g, x(last), y(path[last]), 3.2);
      }
      say(g, money(target), w, y(target) + 4, "right", "--ink");
      say(g, money(floor), w, y(floor) + 4, "right", "--ink");
      say(g, "Pass line", 2, y(target) - 7, "left", "--good");
      say(g, w < 480 ? "Loss limit, day 1" : "Loss limit on day 1. It moves up as the account grows.", 2, y(floor) + 17, "left", "--bad");
      say(g, "Day 60", w - right, h - 2, "right");
    };
  }

  function results(nets, pick = null) {
    return (g, w, h, k) => {
      const right = 70, top = Math.max(...nets.map(Math.abs), 1), mid = h / 2, slot = (w - right) / nets.length, body = clamp(slot * .7, 1.5, 28);
      g.fillStyle = css("--line");
      g.fillRect(0, mid, w - right, 1);
      nets.forEach((v, i) => {
        const t = clamp(k * 1.6 - i / nets.length * .6, 0, 1), tall = Math.abs(v) / top * (mid - 12) * t, tone = css(v < 0 ? "--bad" : "--good");
        g.fillStyle = tone;
        g.globalAlpha = pick == null || pick === i ? 1 : .35;
        g.beginPath();
        g.roundRect(i * slot + (slot - body) / 2, v < 0 ? mid + 1 : mid - tall, body, Math.max(1, tall), 3);
        g.fill();
      });
      g.globalAlpha = 1;
    };
  }

  // One picture for each test on the Report screen.
  function histogram(values, {mark = null, label = "", limit = false, even = false, format = usd} = {}) {
    return (g, w, h, k) => {
      const lo = Math.min(...values, mark ?? Infinity, limit ? 0 : Infinity), hi = Math.max(...values, mark ?? -Infinity), pad = (hi - lo) * .04 || 1;
      const n = 40, bins = Array(n).fill(0), x = v => (v - lo + pad) / (hi - lo + 2 * pad) * w, floor = h - 22, slot = w / n;
      for (const v of values) bins[clamp(Math.floor(x(v) / slot), 0, n - 1)]++;
      const most = Math.max(...bins);
      bins.forEach((c, i) => {
        const tall = c / most * (floor - 24) * k, over = !even && mark != null && (i + .5) * slot > x(mark);
        g.fillStyle = css(over ? (limit ? "--bad" : "--good") : "--chart");
        g.globalAlpha = .85;
        g.beginPath();
        g.roundRect(i * slot + 1, floor - tall, slot - 2, tall, 2);
        g.fill();
      });
      g.globalAlpha = 1;
      if (mark != null) {
        dash(g, x(mark), 18, x(mark), floor, limit ? "--bad" : "--ink");
        const half = label.length * 3.8;
        say(g, label, clamp(x(mark), half, w - half), 11, "center", "--ink");
      }
      say(g, format(lo), 0, h - 4);
      say(g, format(hi), w, h - 4, "right");
    };
  }
  const pictures = {
    "Enough trades": r => (g, w, h, k) => {
      const most = Math.max(...r.years.map(y => y[1] + y[2]), 1), slot = w / r.years.length, room = h - 42;
      r.years.forEach(([year, done, skipped], i) => {
        const x = i * slot + 3, wide = slot - 6, a = done / most * room * k, b = skipped / most * room * k;
        g.fillStyle = css("--dim");
        g.beginPath();
        g.roundRect(x, h - 22 - a, wide, a, 4);
        g.fill();
        g.fillStyle = "#ffffff14";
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
        g.fillStyle = css(v < 0 ? "--bad" : i ? "--chart" : "--dim");
        g.beginPath();
        g.roundRect(0, y + 10, Math.max(3, wide), 24, 6);
        g.fill();
        say(g, money(v / 100), wide + 10, y + 27, "left", "--ink");
      });
    },
    "Nearby settings work": r => (g, w, h, k) => {
      results(r.nearby)(g, w, h - 20, k);
      say(g, "Each bar is one nearby setting. Green made money, red lost.", 0, h - 4);
    },
    "More than luck": r => (g, w, h, k) => {
      const all = [...r.scores, r.luck, r.sharpe].filter(v => v != null), lo = Math.min(...all), hi = Math.max(...all), pad = (hi - lo) * .06 || .01;
      const x = v => (v - lo + pad) / (hi - lo + 2 * pad) * w, floor = h - 22, piles = {};
      for (const v of [...r.scores].sort((a, b) => a - b)) {
        const slot = Math.round(x(v) / 11), n = piles[slot] = (piles[slot] || 0) + 1, ours = v === r.sharpe;
        g.fillStyle = css(ours ? "--chart" : "--dim");
        g.globalAlpha = ours ? 1 : .5;
        dot(g, slot * 11, floor - (n - .5) * 11 * k, ours ? 7 : 4.5);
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
      g.strokeStyle = css("--chart");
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
        g.fillStyle = css(v < 0 ? "--bad" : "--chart");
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
      g.fillStyle = css(v < 0 ? "--bad" : i ? "--chart" : "--dim");
      g.beginPath();
      g.roundRect(x, v < 0 ? mid : mid - tall, w * .28, Math.max(2, tall), 6);
      g.fill();
      say(g, label, x + w * .14, v < 0 ? mid - 8 : h - 4, "center");
    });
  };

  return {css, still, usd, money, clamp, paint, repaint, account, curve, under, compare, histogram, squares, steps, terrain, forming, candles, fan, results, pictures};
})();
