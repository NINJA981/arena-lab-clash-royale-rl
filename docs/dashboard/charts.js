/* Arena Lab analytics charts: outcome per batch, play timeline, match length, crowns per battle.
   Each chart is an <svg> rebuilt on every AL.onData call (every 2.5 s and on resize), with its viewBox set to
   its rendered size. Colours are concrete fill/stroke attributes so AL.svgToPng can export them.
   Pointer and keyboard listeners are bound once per <svg>; each rebuild only swaps the chart's hover spec. */
(function () {
  const AL = window.AL;
  if (!AL) return;
  const C = AL.COLORS, NS = 'http://www.w3.org/2000/svg';
  const SER = { blue: '#338ced', red: '#eb6263', draw: '#5b6780', single: '#c6a35a' };
  const SURFACE = C.surface || '#121826';
  const HOVER_FILL = C.grid, HOVER_OPACITY = 0.6;
  const BAR_MAX = 24, GAP = 2, RADIUS = 4;

  /* ------------------------------------------------------------------ svg helpers */
  const r1 = v => Math.round(v * 10) / 10;
  function el(tag, attrs, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) if (attrs[k] != null) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function label(parent, x, y, s, attrs) {
    const t = el('text', Object.assign({ x: r1(x), y: r1(y), fill: C.muted, 'font-size': 11 }, attrs), parent);
    t.textContent = s;
    return t;
  }
  /* A column with a rounded data end (top) and a square baseline. */
  function colPath(x, y, w, h, r) {
    r = Math.max(0, Math.min(r, w / 2, h));
    const b = y + h;
    return `M${r1(x)},${r1(b)}V${r1(y + r)}A${r},${r} 0 0 1 ${r1(x + r)},${r1(y)}H${r1(x + w - r)}` +
      `A${r},${r} 0 0 1 ${r1(x + w)},${r1(y + r)}V${r1(b)}Z`;
  }
  /* Nice round axis: step from 1 / 2 / 2.5 / 5 x 10^k (no 2.5 for integer data), ticks from 0 to the top. */
  function niceAxis(max, n, int) {
    if (!(max > 0)) max = int ? n : 1;
    const raw = max / n, p = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / p;
    const steps = int && p < 10 ? [1, 2, 5, 10] : [1, 2, 2.5, 5, 10];
    let s = steps.find(k => f <= k) * p;
    if (int) s = Math.max(1, Math.round(s));
    s = +s.toPrecision(12);
    const top = +(Math.ceil(max / s - 1e-9) * s).toPrecision(12), ticks = [];
    for (let v = 0; v <= top + s / 1e6; v += s) ticks.push(+v.toPrecision(12));
    const dec = (String(s).split('.')[1] || '').length;
    return { top, ticks, fmt: v => (int ? AL.fmt(v) : v.toFixed(dec)) };
  }
  const pct = (v, tot) => (tot ? Math.round((v / tot) * 100) : 0) + '%';
  const row = (color, name, value) =>
    `<div style="display:flex;justify-content:space-between;gap:16px"><span>${color ? AL.swatch(color) : ''}${name}</span><span>${value}</span></div>`;

  /* ------------------------------------------------------------------ frame, hover, keyboard */
  const charts = {};   // svg id -> {svg, spec, idx, ptr, hov: [elements], f}

  function frame(id, m) {
    const svg = document.getElementById(id);
    if (!svg) return null;
    const W = Math.round(svg.clientWidth), H = Math.round(svg.clientHeight);
    if (!W || !H) return null;                       // hidden view: keep the last render
    let st = charts[id];
    if (!st) { st = charts[id] = { id, svg, spec: null, idx: -1, ptr: null, hov: [] }; bind(st); }
    st.spec = null; st.hov = [];
    svg.textContent = '';
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.setAttribute('font-family', AL.FONT);
    svg.style.fontVariantNumeric = 'tabular-nums';
    const f = { st, svg, W, H, L: m.l, R: m.r, T: m.t, B: m.b, pw: Math.max(10, W - m.l - m.r), ph: Math.max(10, H - m.t - m.b) };
    f.base = f.T + f.ph;
    f.gGrid = el('g', {}, svg);
    f.gUnder = el('g', {}, svg);
    f.gMarks = el('g', {}, svg);
    f.gText = el('g', {}, svg);
    f.gOver = el('g', {}, svg);
    st.f = f;
    return f;
  }

  function empty(f, msg) {
    label(f.gText, f.W / 2, f.H / 2, msg, { 'text-anchor': 'middle', 'font-size': 12.5, dy: '0.35em' });
    f.svg.setAttribute('aria-label', msg);
    settle(f.st);
  }

  /* y axis: hairline gridlines (baseline in the axis colour), round tick labels on the left. */
  function yAxis(f, ax, fmt) {
    const y = v => f.T + f.ph * (1 - v / ax.top);
    ax.ticks.forEach(v => {
      const yy = Math.round(y(v)) + 0.5;
      el('line', { x1: f.L, x2: f.W - f.R, y1: yy, y2: yy, stroke: v === 0 ? C.axis : C.grid, 'stroke-width': 1,
        'shape-rendering': 'crispEdges' }, f.gGrid);
      label(f.gText, f.L - 8, yy, (fmt || ax.fmt)(v), { 'text-anchor': 'end', dy: '0.35em' });
    });
    return y;
  }
  function xLabel(f, x, s, anchor) {
    label(f.gText, x, f.base + 17, s, { 'text-anchor': anchor || 'middle' });
  }
  /* Dashed reference line: these mark game phases (a threshold), never used for the grid. */
  function refLine(f, x, s) {
    const xx = Math.round(x) + 0.5;
    el('line', { x1: xx, x2: xx, y1: f.T - 4, y2: f.base, stroke: C.dim, 'stroke-width': 1, 'stroke-dasharray': '4 3' }, f.gGrid);
    label(f.gText, xx + 5, f.T - 6, s, { 'font-size': 10.5 });
  }
  /* A column-wide band behind the hovered mark. */
  function band(f, x, w) {
    return el('rect', { x: r1(x), y: f.T, width: r1(w), height: f.ph, rx: 3, fill: HOVER_FILL, 'fill-opacity': HOVER_OPACITY }, f.gUnder);
  }
  function dot(parent, x, y, color) {
    return el('circle', { cx: r1(x), cy: r1(y), r: 4, fill: color, stroke: SURFACE, 'stroke-width': 2 }, parent);
  }

  function bind(st) {
    const svg = st.svg;
    svg.setAttribute('tabindex', '0');
    svg.setAttribute('role', 'img');
    svg.addEventListener('mousemove', e => { st.ptr = [e.clientX, e.clientY]; fromPointer(st); });
    svg.addEventListener('mouseleave', () => { st.ptr = null; show(st, -1); });
    svg.addEventListener('blur', () => { if (!st.ptr) show(st, -1); });
    svg.addEventListener('keydown', e => {
      const s = st.spec;
      if (!s || !s.count) return;
      let i = st.idx;
      if (e.key === 'ArrowRight' || e.key === 'ArrowUp') i = i < 0 ? 0 : Math.min(s.count - 1, i + 1);
      else if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') i = i < 0 ? s.count - 1 : Math.max(0, i - 1);
      else if (e.key === 'Home') i = 0;
      else if (e.key === 'End') i = s.count - 1;
      else if (e.key === 'Escape') i = -1;
      else return;
      e.preventDefault();
      show(st, i);
    });
  }
  function local(st, cx, cy) {
    const b = st.svg.getBoundingClientRect(), f = st.f;
    return [(cx - b.left) * (f.W / (b.width || 1)), (cy - b.top) * (f.H / (b.height || 1)), b];
  }
  function fromPointer(st) {
    if (!st.spec || !st.f) { show(st, -1); return; }
    const [x, y] = local(st, st.ptr[0], st.ptr[1]);
    show(st, st.spec.at(x, y));
  }
  function show(st, i) {
    st.hov.forEach(e => e.remove());
    st.hov = [];
    const was = st.idx;
    st.idx = i;
    if (i < 0 || !st.spec) { if (was >= 0) AL.tip(null); st.idx = -1; return; }
    const r = st.spec.show(i);
    st.hov = st.spec.mark(i) || [];
    if (st.ptr) AL.tip(r.html, st.ptr[0], st.ptr[1]);
    else {
      const b = st.svg.getBoundingClientRect(), f = st.f;
      AL.tip(r.html, b.left + r.ax * (b.width / f.W), b.top + r.ay * (b.height / f.H));
    }
  }
  /* After a rebuild: re-apply the hover so the tooltip follows the fresh numbers. */
  function settle(st) {
    if (st.ptr) fromPointer(st);
    else if (st.idx >= 0 && document.activeElement === st.svg && st.spec) show(st, Math.min(st.idx, st.spec.count - 1));
    else if (st.idx >= 0) show(st, -1);
  }

  /* ------------------------------------------------------------------ 1. outcome per batch */
  function outcome(A) {
    const f = frame('cOutcome', { l: 40, r: 8, t: 12, b: 26 });
    if (!f) return;
    const rows = (A.per_batch || []).slice(-40).filter(d => d.blue + d.red + d.draw > 0);
    if (!rows.length) return empty(f, 'No finished battles yet: each batch adds a column here.');
    yAxis(f, { top: 100, ticks: [0, 25, 50, 75, 100] }, v => v + '%');
    const n = rows.length, bw = f.pw / n, w = Math.max(1, Math.min(BAR_MAX, bw - GAP));
    const keys = [['blue', SER.blue, 'Blue win'], ['red', SER.red, 'Red win'], ['draw', SER.draw, 'Draw']];
    const cx = i => f.L + i * bw + bw / 2;
    rows.forEach((d, i) => {
      const tot = d.blue + d.red + d.draw, x = cx(i) - w / 2;
      const live = keys.filter(k => d[k[0]] > 0);
      let cum = 0;
      live.forEach((k, j) => {
        const h = (d[k[0]] / tot) * f.ph, top = j === live.length - 1;
        const y0 = f.base - cum - h;              // segment top
        cum += h;
        if (top) el('path', { d: colPath(x, y0, w, h, RADIUS), fill: k[1] }, f.gMarks);
        else if (h - GAP > 0.3) el('rect', { x: r1(x), y: r1(y0 + GAP), width: r1(w), height: r1(h - GAP), fill: k[1] }, f.gMarks);
      });
    });
    // sparse batch labels, always including the latest batch
    const step = [1, 2, 5, 10, 20, 40].find(s => s * bw >= 34) || 40;
    rows.forEach((d, i) => { if ((n - 1 - i) % step === 0) xLabel(f, cx(i), String(d.batch)); });
    const last = rows[n - 1];
    f.svg.setAttribute('aria-label', `Outcome per batch, last ${n} batches. Latest batch ${last.batch}: blue ${last.blue}, red ${last.red}, draws ${last.draw}.`);
    f.st.spec = {
      count: n,
      at: (x, yy) => (x >= f.L && x < f.L + n * bw && yy >= f.T - 4 && yy <= f.base + 4 ? Math.floor((x - f.L) / bw) : -1),
      mark: i => [band(f, cx(i) - w / 2 - 3, w + 6)],
      show: i => {
        const d = rows[i], tot = d.blue + d.red + d.draw;
        return {
          ax: cx(i), ay: f.T,
          html: `<b>Batch ${d.batch}</b>` + keys.map(k => row(k[1], k[2], `${d[k[0]]} · ${pct(d[k[0]], tot)}`)).join('') +
            `<div style="color:${C.muted};margin-top:3px">${tot} battle${tot === 1 ? '' : 's'}</div>`,
        };
      },
    };
    settle(f.st);
  }

  /* ------------------------------------------------------------------ 2. when cards are played */
  function timeline(A) {
    const f = frame('cTimeline', { l: 40, r: 74, t: 22, b: 26 });
    if (!f) return;
    const tl = A.timeline || {}, P = tl.plays || [], bin = tl.bin_s || 5;
    const battles = A.kpis ? A.kpis.battles : 0;
    if (!battles || P.length < 2 || !P.some(s => s.some(v => v > 0))) return empty(f, 'No card plays recorded yet.');
    const n = P[0].length, X = n * bin;
    const x = t => f.L + (t / X) * f.pw;
    const ax = niceAxis(Math.max(...P[0], ...P[1]), 4, false);
    const y = yAxis(f, ax);
    for (let t = 0; t <= X; t += 60) xLabel(f, x(t), AL.mmss(t));
    refLine(f, x(120), '2× elixir');
    refLine(f, x(180), 'Overtime');
    const sides = [['Blue', SER.blue, P[0]], ['Red', SER.red, P[1]]];
    const px = i => x(i * bin + bin / 2);
    sides.forEach(([, c, s]) => {
      el('path', { d: 'M' + s.map((v, i) => `${r1(px(i))},${r1(y(v))}`).join('L'), fill: 'none', stroke: c, 'stroke-width': 2,
        'stroke-linejoin': 'round', 'stroke-linecap': 'round' }, f.gMarks);
    });
    // end labels: a dot on each line, the value beside it; leader lines when the two ends are too close
    const ex = px(n - 1), ends = sides.map(([name, c, s]) => ({ name, c, v: s[n - 1], y: y(s[n - 1]) }));
    const ly = ends.map(e => e.y);
    if (Math.abs(ly[0] - ly[1]) < 14) {
      const mid = (ly[0] + ly[1]) / 2, up = ly[0] <= ly[1] ? 0 : 1;
      ly[up] = mid - 7; ly[1 - up] = mid + 7;
      if (ly[1 - up] > f.base - 2) { ly[1 - up] = f.base - 2; ly[up] = ly[1 - up] - 14; }
    }
    ends.forEach((e, k) => {
      if (Math.abs(ly[k] - e.y) > 0.5)
        el('polyline', { points: `${r1(ex + 5)},${r1(e.y)} ${r1(ex + 10)},${r1(ly[k])} ${r1(ex + 13)},${r1(ly[k])}`, fill: 'none',
          stroke: C.axis, 'stroke-width': 1 }, f.gText);
      dot(f.gText, ex, e.y, e.c);
      label(f.gText, ex + 15, ly[k], `${e.name} ${e.v.toFixed(2)}`, { fill: C.text, dy: '0.35em' });
    });
    f.svg.setAttribute('aria-label', `Average card plays per battle in each ${bin} s window, blue and red, 0 to ${AL.mmss(X)}.`);
    f.st.spec = {
      count: n,
      at: (xx, yy) => (xx >= f.L && xx <= f.L + f.pw && yy >= f.T - 4 && yy <= f.base + 4 ? Math.min(n - 1, Math.floor(((xx - f.L) / f.pw) * n)) : -1),
      mark: i => {
        const xx = Math.round(px(i)) + 0.5;
        return [el('line', { x1: xx, x2: xx, y1: f.T, y2: f.base, stroke: C.muted, 'stroke-opacity': 0.55, 'stroke-width': 1 }, f.gUnder),
          ...sides.map(([, c, s]) => dot(f.gOver, px(i), y(s[i]), c))];
      },
      show: i => ({
        ax: px(i), ay: Math.min(y(P[0][i]), y(P[1][i])),
        html: `<b>${AL.mmss(i * bin)}–${AL.mmss((i + 1) * bin)}</b>` +
          sides.map(([name, c, s]) => row(c, name, `${s[i].toFixed(2)} plays`)).join('') +
          `<div style="color:${C.muted};margin-top:3px">average per battle</div>`,
      }),
    };
    settle(f.st);
  }

  /* ------------------------------------------------------------------ 3. match length */
  function duration(A) {
    const f = frame('cDuration', { l: 40, r: 10, t: 22, b: 26 });
    if (!f) return;
    const D = A.duration || {}, counts = D.counts || [], bin = D.bin_s || 10;
    const total = counts.reduce((a, b) => a + b, 0);
    if (!total) return empty(f, 'No finished battles yet.');
    const k = counts.length, X = k * bin;
    const x = t => f.L + (t / X) * f.pw;
    const ax = niceAxis(Math.max(...counts), 4, true);
    const y = yAxis(f, ax);
    const bw = f.pw / k, w = Math.max(1, Math.min(BAR_MAX, bw - GAP));
    const cx = i => f.L + i * bw + bw / 2;
    counts.forEach((v, i) => {
      if (v > 0) el('path', { d: colPath(cx(i) - w / 2, y(v), w, f.base - y(v), RADIUS), fill: SER.single }, f.gMarks);
    });
    for (let t = 0; t <= X; t += 60) xLabel(f, x(t), AL.mmss(t));
    if (180 < X) refLine(f, x(180), 'Regulation ends');
    f.svg.setAttribute('aria-label', `Match length histogram, ${AL.fmt(total)} battles in ${bin} s bins.`);
    f.st.spec = {
      count: k,
      at: (xx, yy) => (xx >= f.L && xx < f.L + k * bw && yy >= f.T - 4 && yy <= f.base + 4 ? Math.floor((xx - f.L) / bw) : -1),
      mark: i => [band(f, cx(i) - w / 2 - 3, w + 6)],
      show: i => ({
        ax: cx(i), ay: y(counts[i]),
        html: `<b>${AL.mmss(i * bin)}–${AL.mmss((i + 1) * bin)}</b>` +
          row(SER.single, 'Battles', AL.fmt(counts[i])) + row('', 'Share', pct(counts[i], total)),
      }),
    };
    settle(f.st);
  }

  /* ------------------------------------------------------------------ 4. crowns per battle */
  function crowns(A) {
    const f = frame('cCrowns', { l: 40, r: 10, t: 20, b: 26 });
    if (!f) return;
    const c = A.crowns || [[], []];
    const tot = [0, 1].map(s => (c[s] || []).reduce((a, b) => a + b, 0));
    if (!tot[0] && !tot[1]) return empty(f, 'No finished battles yet.');
    const ax = niceAxis(Math.max(...c[0], ...c[1]), 4, true);
    const y = yAxis(f, ax);
    const gb = f.pw / 4, w = Math.max(1, Math.min(BAR_MAX, (gb - GAP) / 2 - 4));
    const sides = [['Blue', SER.blue], ['Red', SER.red]];
    const bx = (g, s) => f.L + g * gb + gb / 2 - w - GAP / 2 + s * (w + GAP);
    const word = k => (k === 0 ? 'no crowns' : k === 1 ? '1 crown' : `${k} crowns`);
    for (let g = 0; g < 4; g++) {
      sides.forEach(([, col], s) => {
        const v = c[s][g] || 0, x0 = bx(g, s);
        if (v > 0) el('path', { d: colPath(x0, y(v), w, f.base - y(v), RADIUS), fill: col }, f.gMarks);
        label(f.gText, x0 + w / 2, y(v) - 6, AL.fmt(v), { 'text-anchor': 'middle', fill: C.text });
      });
      xLabel(f, f.L + g * gb + gb / 2, g === 1 ? '1 crown' : `${g} crowns`);
    }
    f.svg.setAttribute('aria-label', 'Crowns per battle: ' + sides.map(([n], s) => `${n} ${c[s].join(', ')}`).join('; ') + ' battles for 0 to 3 crowns.');
    f.st.spec = {
      count: 8,
      at: (xx, yy) => {
        if (xx < f.L || xx >= f.L + f.pw || yy < f.T - 16 || yy > f.base + 4) return -1;
        const g = Math.floor((xx - f.L) / gb);
        return g * 2 + (xx < f.L + g * gb + gb / 2 ? 0 : 1);
      },
      mark: i => [band(f, bx(i >> 1, i & 1) - 3, w + 6)],
      show: i => {
        const g = i >> 1, s = i & 1, v = c[s][g] || 0;
        return {
          ax: bx(g, s) + w / 2, ay: y(v),
          html: row(sides[s][1], `${sides[s][0]} took ${word(g)} in ${AL.fmt(v)} battle${v === 1 ? '' : 's'} (${pct(v, tot[s])})`, ''),
        };
      },
    };
    settle(f.st);
  }

  /* ------------------------------------------------------------------ registration */
  AL.onData(A => {
    [outcome, timeline, duration, crowns].forEach(fn => { try { fn(A); } catch (e) { console.error(e); } });
  });

  /* ------------------------------------------------------------------ PNG export */
  const LEGENDS = {
    cOutcome: [['Blue win', SER.blue], ['Red win', SER.red], ['Draw', SER.draw]],
    cTimeline: [['Blue', SER.blue], ['Red', SER.red]],
    cCrowns: [['Blue', SER.blue], ['Red', SER.red]],
  };
  document.querySelectorAll('[data-svgpng]').forEach(btn => btn.addEventListener('click', async () => {
    const id = btn.dataset.svgpng, svg = document.getElementById(id);
    if (!svg) return;
    const st = charts[id];
    if (st) show(st, -1);
    const card = btn.closest('.card'), p = card && card.querySelector('.card-head p');
    const sub = p ? p.textContent.trim() : '';
    // The HTML legend is not part of the SVG: add it above the plot for the duration of the clone.
    const vb = svg.getAttribute('viewBox'), items = LEGENDS[id];
    let g = null;
    if (items && vb && svg.clientWidth) {
      const [, , W, H] = vb.split(/\s+/).map(Number);
      g = el('g', {}, svg);
      let x = 0;
      items.forEach(([name, col]) => {
        el('rect', { x, y: -19, width: 8, height: 8, rx: 2, fill: col }, g);
        const t = label(g, x + 13, -15, name, { dy: '0.35em', 'font-size': 11.5 });
        x += 13 + t.getComputedTextLength() + 16;
      });
      svg.setAttribute('viewBox', `0 -26 ${W} ${H + 26}`);
    }
    let job;
    try { job = AL.svgToPng(svg, btn.dataset.title || id, sub, `arena-lab-${id}.png`); }
    finally {                                           // svgToPng clones synchronously, so restore at once
      if (g) { g.remove(); svg.setAttribute('viewBox', vb); }
    }
    try { await job; } catch (e) { console.error(e); }
  }));

  /* Deep link: /#analytics opens the Analytics tab on load. */
  if (location.hash === '#analytics') {
    const b = document.querySelector('#tabs [data-view=analytics]');
    if (b) b.click();
  }
})();
