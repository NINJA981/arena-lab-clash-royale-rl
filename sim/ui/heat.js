/* Arena Lab · heat.js — arena heatmaps (deployments, unit presence, territory control),
   their growth over snapshots, small multiples and PNG exports.
   Registers with AL.onData((A, SNAPS) => ...); every draw is idempotent, listeners are attached once. */
(function () {
  'use strict';
  const AL = window.AL;
  if (!AL) return;
  const C = AL.COLORS, ROWS = AL.ROWS, COLS = AL.COLS, N = ROWS * COLS;
  const $ = id => document.getElementById(id);

  /* ---------- palette (validated; do not change) ---------- */
  const BLUE = ['#0e3d7e', '#1757ac', '#2370cd', '#338ced', '#6aabf1', '#b6d5f8'];
  const RED = ['#5a1a22', '#8f2a33', '#c23f45', '#eb6263', '#f39a9a', '#fcd6d6'];
  const MID = '#383838';
  const DIV_B = [MID, BLUE[1], BLUE[3], BLUE[4]];   // grey -> blue, contested -> held
  const DIV_R = [MID, RED[1], RED[3], RED[4]];
  const EMPTY_CELL = 'rgba(255,255,255,0.028)';

  const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
  function makeLut(stops, n) {
    const rgb = stops.map(hex), out = [];
    for (let k = 0; k < n; k++) {
      const t = (k / (n - 1)) * (rgb.length - 1), i = Math.min(rgb.length - 2, Math.floor(t)), f = t - i;
      const c = rgb[i].map((v, j) => Math.round(v + (rgb[i + 1][j] - v) * f));
      out.push(`rgb(${c[0]},${c[1]},${c[2]})`);
    }
    return out;
  }
  const LUT = { blue: makeLut(BLUE, 256), red: makeLut(RED, 256) };
  const LUT_DB = makeLut(DIV_B, 128), LUT_DR = makeLut(DIV_R, 128);
  const GRAD_STOPS = { blue: BLUE, red: RED, terr: [...DIV_B].reverse().concat(DIV_R.slice(1)) };
  const cssGrad = k => `linear-gradient(90deg,${GRAD_STOPS[k].join(',')})`;

  const seqColor = (v, max, side) => LUT[side][Math.max(0, Math.min(255, Math.round(Math.sqrt(v / max) * 255)))];
  const divColor = d => (d >= 0 ? LUT_DB[Math.min(127, Math.round(d * 127))] : LUT_DR[Math.min(127, Math.round(-d * 127))]);
  const terrAlpha = (t, maxT) => 0.12 + 0.88 * Math.sqrt(Math.min(1, t / maxT));

  const UNIT = { deploy: ['card plays', 'plays'], presence: ['unit-seconds', 'unit-s'] };
  const MODE_NAME = { deploy: 'card deployments', presence: 'unit presence' };
  const SIDE_NAME = { blue: 'Blue', red: 'Red' };

  // towers: [centre x, centre y, size] in tiles, y up from blue's back line
  const TOWERS = [[9, 3, 4], [3.5, 6.5, 3], [14.5, 6.5, 3], [9, 29, 4], [3.5, 25.5, 3], [14.5, 25.5, 3]];

  /* ---------- state ---------- */
  const st = { mode: 'deploy', gScale: 'fixed', idx: 0, follow: true, timer: null };
  const views = {};   // canvas vid -> view spec (used by hover and export)

  /* ---------- data helpers ---------- */
  function stats(g) {
    let sum = 0, max = 0;
    if (g) for (let i = 0; i < N; i++) { const v = g[i] || 0; sum += v; if (v > max) max = v; }
    return { sum, max };
  }
  function terrMax(b, r) {
    let m = 0;
    if (b && r) for (let i = 0; i < N; i++) { const t = (b[i] || 0) + (r[i] || 0); if (t > m) m = t; }
    return m;
  }
  function seqView(grid, side, mode, fixedMax, when) {
    const s = stats(grid);
    if (!s.sum) return null;
    return { kind: 'seq', side, mode, grid, sum: s.sum, max: Math.max(s.max, fixedMax || 0), when };
  }
  function terrView(b, r, fixedMax, when) {
    if (!b || !r) return null;
    let sb = 0, sr = 0, mt = 0;
    for (let i = 0; i < N; i++) { const x = b[i] || 0, y = r[i] || 0; sb += x; sr += y; if (x + y > mt) mt = x + y; }
    if (!mt) return null;
    return { kind: 'terr', b, r, sumB: sb, sumR: sr, maxT: Math.max(mt, fixedMax || 0), when };
  }

  /* ---------- drawing ---------- */
  function rr(ctx, x, y, w, h, r) {
    ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }

  /* Draw one arena heatmap into (X, Y, W, H) in CSS px; s = device pixels per CSS px (for snapping). */
  function drawMap(ctx, X, Y, W, H, v, s, opt) {
    opt = opt || {};
    const tw = W / COLS, th = H / ROWS;
    const sx = x => Math.round((X + x * tw) * s) / s, sy = y => Math.round((Y + H - y * th) * s) / s;
    const gap = Math.max(1, Math.round(s)) / s;
    ctx.save();
    if (opt.radius) { rr(ctx, X, Y, W, H, opt.radius); ctx.clip(); }
    ctx.globalAlpha = 1;
    ctx.fillStyle = C.tile; ctx.fillRect(X, Y, W, H);
    // river and bridges (under the cells)
    ctx.fillStyle = 'rgba(51,140,237,0.12)'; ctx.fillRect(X, sy(17), W, sy(15) - sy(17));
    ctx.fillStyle = 'rgba(214,190,150,0.13)';
    [[2, 5], [13, 16]].forEach(([a, b]) => ctx.fillRect(sx(a), sy(17), sx(b) - sx(a), sy(15) - sy(17)));
    // cells
    for (let r = 0; r < ROWS; r++) {
      const y0 = sy(r + 1), hh = sy(r) - y0 - gap;
      for (let c = 0; c < COLS; c++) {
        const i = r * COLS + c, x0 = sx(c), ww = sx(c + 1) - x0 - gap;
        let col = null, a = 1;
        if (v && v.kind === 'seq') {
          const val = v.grid[i] || 0;
          if (val > 0) col = seqColor(val, v.max, v.side);
        } else if (v && v.kind === 'terr') {
          const b = v.b[i] || 0, rd = v.r[i] || 0, t = b + rd;
          if (t > 0) { col = divColor((b - rd) / t); a = terrAlpha(t, v.maxT); }
        }
        ctx.globalAlpha = col ? a : 1;
        ctx.fillStyle = col || EMPTY_CELL;
        ctx.fillRect(x0, y0, ww, hh);
      }
    }
    ctx.globalAlpha = 1;
    // towers (outline only, on top)
    ctx.strokeStyle = 'rgba(255,255,255,0.35)';
    ctx.lineWidth = Math.max(1, W / 260);
    TOWERS.forEach(([cx, cy, sz]) => {
      const x = X + (cx - sz / 2) * tw, y = Y + H - (cy + sz / 2) * th;
      rr(ctx, x, y, sz * tw, sz * th, Math.min(3, tw * 0.25)); ctx.stroke();
    });
    if (!v && W > 200) {
      ctx.fillStyle = C.muted; ctx.font = `600 ${Math.round(Math.min(14, W / 22))}px ${AL.FONT}`;
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText('Waiting for the first batch…', X + W / 2, Y + H / 2);
    }
    ctx.restore();
  }

  function drawCanvas(cv, vid, v) {
    if (!cv) return;
    cv.dataset.vid = vid;
    views[vid] = v;
    const [w, h, d] = AL.fitCanvas(cv);
    if (!w) return;
    const ctx = cv.getContext('2d');
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, w, h);
    ctx.setTransform(d, 0, 0, d, 0, 0);
    drawMap(ctx, 0, 0, w / d, h / d, v, d);
  }

  /* legend drawn into an export canvas */
  function drawLegend(ctx, x, y, w, v) {
    const terr = v.kind === 'terr';
    const L = terr ? 'Blue holds' : '0', R = terr ? 'Red holds' : `${AL.fmt(v.max)} ${UNIT[v.mode][1]}`;
    ctx.save();
    ctx.font = `12px ${AL.FONT}`; ctx.textBaseline = 'middle'; ctx.fillStyle = C.muted;
    const lw = ctx.measureText(L).width, rw = ctx.measureText(R).width;
    const bx = x + lw + 10, bw = w - lw - rw - 20;
    ctx.textAlign = 'left'; ctx.fillText(L, x, y + 4);
    ctx.textAlign = 'right'; ctx.fillText(R, x + w, y + 4);
    const g = ctx.createLinearGradient(bx, 0, bx + bw, 0), stops = GRAD_STOPS[terr ? 'terr' : v.side];
    stops.forEach((c, k) => g.addColorStop(k / (stops.length - 1), c));
    ctx.fillStyle = g; rr(ctx, bx, y, bw, 8, 4); ctx.fill();
    ctx.restore();
  }

  /* ---------- small DOM helpers (write only on change: no flicker, no layout jumps) ---------- */
  function setHTML(el, html) { if (el && el._h !== html) { el._h = html; el.innerHTML = html; } }
  function seqLegend(v, side) {
    return `<span>0</span><i style="background:${cssGrad(side)}${v ? '' : ';opacity:.35'}"></i>` +
      `<span>${v ? AL.fmt(v.max) : '—'}</span><span style="color:${C.dim}" title="Colour follows the square root of the value, so quiet tiles stay visible">√ scale</span>`;
  }
  const terrLegend = () => `<span>Blue holds</span><i style="background:${cssGrad('terr')}"></i><span>Red holds</span>` +
    `<span style="color:${C.dim}" title="Hue: who holds the tile. Strength: how much happens there (√ of total presence)">faint = quiet</span>`;
  const capOf = (v, mode) => (v ? `${AL.fmt(v.sum)} ${UNIT[mode][0]}` : '');

  /* ---------- main heatmaps ---------- */
  function renderMain(A) {
    const H = (A && A.heat) || {}, m = st.mode, when = 'all battles so far';
    const vB = seqView(H[m + '_blue'], 'blue', m, 0, when);
    const vR = seqView(H[m + '_red'], 'red', m, 0, when);
    const vT = terrView(H.presence_blue, H.presence_red, 0, when);
    drawCanvas($('hmB'), 'hmB', vB);
    drawCanvas($('hmR'), 'hmR', vR);
    drawCanvas($('hmT'), 'hmT', vT);
    setHTML($('hmCapB'), vB ? AL.esc(capOf(vB, m)) : 'no data yet');
    setHTML($('hmCapR'), vR ? AL.esc(capOf(vR, m)) : 'no data yet');
    setHTML($('hmScaleB'), seqLegend(vB, 'blue'));
    setHTML($('hmScaleR'), seqLegend(vR, 'red'));
    setHTML($('hmScaleT'), terrLegend());
  }

  /* ---------- growth ---------- */
  const playBtn = $('grPlay'), slider = $('grSlider');
  function setPlayBtn() { if (playBtn) playBtn.textContent = st.timer ? '❚❚ Pause' : '▶ Play'; }
  function stopPlay() { if (st.timer) { clearInterval(st.timer); st.timer = null; } setPlayBtn(); }

  function drawFrame() {
    const SN = AL.SNAPS || [], n = SN.length, m = st.mode;
    if (!n) {
      ['grB', 'grR', 'grT'].forEach(id => drawCanvas($(id), id, null));
      setHTML($('grCapB'), ''); setHTML($('grCapR'), '');
      setHTML($('grLabel'), 'Waiting for the first batch…');
      return;
    }
    st.idx = Math.max(0, Math.min(n - 1, st.idx));
    if (slider) { slider.max = String(n - 1); slider.value = String(st.idx); slider.disabled = n < 2; }
    const s = SN[st.idx], last = SN[n - 1], fixed = st.gScale === 'fixed';
    const when = `after batch ${s.batch} · ${AL.fmt(s.battles)} battles`;
    const vB = seqView(s[m + '_blue'], 'blue', m, fixed ? stats(last[m + '_blue']).max : 0, when);
    const vR = seqView(s[m + '_red'], 'red', m, fixed ? stats(last[m + '_red']).max : 0, when);
    const vT = terrView(s.presence_blue, s.presence_red, fixed ? terrMax(last.presence_blue, last.presence_red) : 0, when);
    drawCanvas($('grB'), 'grB', vB);
    drawCanvas($('grR'), 'grR', vR);
    drawCanvas($('grT'), 'grT', vT);
    setHTML($('grCapB'), AL.esc(capOf(vB, m)));
    setHTML($('grCapR'), AL.esc(capOf(vR, m)));
    setHTML($('grLabel'), `After batch <b>${AL.fmt(s.batch)}</b> · <b>${AL.fmt(s.battles)}</b> battles · <b>${AL.fmt(s.plays)}</b> plays` +
      (n > 1 ? ` <span style="color:${C.dim}">· frame ${st.idx + 1} of ${n}</span>` : ''));
  }

  const mult = { box: $('multiples'), items: [] };
  function multIndices(n) {
    if (!n) return [];
    const k = Math.min(8, n), out = [];
    for (let i = 0; i < k; i++) {
      const j = k === 1 ? n - 1 : Math.round((i * (n - 1)) / (k - 1));
      if (!out.includes(j)) out.push(j);
    }
    return out;
  }
  function renderMultiples() {
    const box = mult.box; if (!box) return;
    const SN = AL.SNAPS || [], n = SN.length, idx = multIndices(n), count = n ? idx.length : 8;
    if (mult.items.length !== count) {
      box.innerHTML = '';
      mult.items = [];
      for (let i = 0; i < count; i++) {
        const fig = document.createElement('figure'), cv = document.createElement('canvas'), cap = document.createElement('figcaption');
        fig.append(cv, cap); box.append(fig);
        mult.items.push({ cv, cap });
      }
    }
    const last = SN[n - 1], maxT = last ? terrMax(last.presence_blue, last.presence_red) : 0;
    mult.items.forEach((it, i) => {
      const s = n ? SN[idx[i]] : null;
      const v = s ? terrView(s.presence_blue, s.presence_red, maxT, `after batch ${s.batch} · ${AL.fmt(s.battles)} battles`) : null;
      drawCanvas(it.cv, 'mp' + i, v);
      it.cap.textContent = s ? `after ${AL.fmt(s.battles)} battles` : '—';
      it.snap = s;
    });
  }

  function renderGrowth() {
    const n = (AL.SNAPS || []).length;
    if (!n) stopPlay();
    if (st.follow && !st.timer) st.idx = Math.max(0, n - 1);
    drawFrame();
    renderMultiples();
  }

  function renderAll() { if (AL.A) { renderMain(AL.A); renderGrowth(); } }

  /* ---------- controls (attached once) ---------- */
  const hmMode = $('hmMode');
  if (hmMode) hmMode.addEventListener('click', e => {
    const b = e.target.closest('button[data-m]'); if (!b || b.dataset.m === st.mode) return;
    st.mode = b.dataset.m;
    hmMode.querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
    renderMain(AL.A); drawFrame();
  });
  const grScale = $('grScale');
  if (grScale) grScale.addEventListener('click', e => {
    const b = e.target.closest('button[data-s]'); if (!b || b.dataset.s === st.gScale) return;
    st.gScale = b.dataset.s;
    grScale.querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
    drawFrame();
  });
  if (slider) slider.addEventListener('input', () => {
    stopPlay();
    st.idx = +slider.value;
    st.follow = st.idx >= (AL.SNAPS || []).length - 1;
    drawFrame();
  });
  if (playBtn) playBtn.addEventListener('click', () => {
    const n = (AL.SNAPS || []).length;
    if (st.timer) { stopPlay(); st.follow = st.idx >= n - 1; return; }
    if (n < 2) return;
    if (st.idx >= n - 1) st.idx = 0;
    st.follow = false;
    drawFrame();
    st.timer = setInterval(() => {
      const len = (AL.SNAPS || []).length;
      if (st.idx < len - 1) st.idx++;
      if (st.idx >= len - 1) { stopPlay(); st.follow = true; }
      drawFrame();
    }, 350);
    setPlayBtn();
  });

  /* ---------- hover tooltips (one delegated listener for every heatmap canvas) ---------- */
  const zone = (c, r) => (r < 15 ? "Blue's half" : r < 17 ? ((c >= 2 && c < 5) || (c >= 13 && c < 16) ? 'Bridge' : 'River') : "Red's half");
  const pct = (v, t) => { if (!t) return '0%'; const p = (100 * v) / t; return p > 0 && p < 0.1 ? '<0.1%' : p.toFixed(1) + '%'; };
  const muted = t => `<span style="color:${C.muted}">${t}</span>`;
  function tipHtml(v, c, r) {
    const i = r * COLS + c, head = `tile (${c}, ${r}) · ${zone(c, r)}`;
    if (v.kind === 'seq') {
      const val = v.grid[i] || 0, u = UNIT[v.mode][0];
      return `<b>${SIDE_NAME[v.side]} · ${head}</b>${AL.swatch(val ? seqColor(val, v.max, v.side) : C.tile)}${AL.fmt(val)} ${u}<br>` +
        muted(`${pct(val, v.sum)} of ${SIDE_NAME[v.side]}'s ${AL.fmt(v.sum)}`) + '<br>' + muted(v.when);
    }
    const b = v.b[i] || 0, rd = v.r[i] || 0, t = b + rd;
    let hold = 'No units seen here';
    if (t) {
      const d = (b - rd) / t;
      hold = Math.abs(d) < 0.1 ? `Contested (blue ${Math.round((100 * b) / t)}%)`
        : d > 0 ? `<span style="color:${C.blue}">Blue holds it</span> · ${Math.round((100 * b) / t)}%`
          : `<span style="color:${C.red}">Red holds it</span> · ${Math.round((100 * rd) / t)}%`;
    }
    return `<b>Territory · ${head}</b>${AL.swatch(C.blue)}Blue ${AL.fmt(b)} unit-s<br>${AL.swatch(C.red)}Red ${AL.fmt(rd)} unit-s<br>` +
      `${hold}<br>` + muted(`${pct(t, v.sumB + v.sumR)} of all presence · ${v.when}`);
  }
  const root = $('view-analytics') || document;
  root.addEventListener('mousemove', e => {
    const cv = e.target;
    if (!cv || cv.tagName !== 'CANVAS' || !cv.dataset.vid || !(cv.dataset.vid in views)) return;
    const v = views[cv.dataset.vid];
    if (!v) { AL.tip(null); return; }
    const rc = cv.getBoundingClientRect();
    const c = Math.max(0, Math.min(COLS - 1, Math.floor(((e.clientX - rc.left) / rc.width) * COLS)));
    const r = Math.max(0, Math.min(ROWS - 1, ROWS - 1 - Math.floor(((e.clientY - rc.top) / rc.height) * ROWS)));
    AL.tip(tipHtml(v, c, r), e.clientX, e.clientY);
  });
  root.addEventListener('mouseout', e => { if (e.target && e.target.dataset && e.target.dataset.vid in views) AL.tip(null); });

  /* ---------- PNG exports ---------- */
  const battlesNow = () => (AL.A && AL.A.kpis ? AL.A.kpis.battles : 0);
  function titleOf(v) { return v.kind === 'terr' ? 'Territory control' : `${SIDE_NAME[v.side]} · ${MODE_NAME[v.mode]}`; }
  function subOf(v) {
    if (v.kind === 'terr') return `Unit presence, blue vs red · ${AL.fmt(battlesNow())} battles`;
    return `${AL.fmt(v.sum)} ${UNIT[v.mode][0]} · ${AL.fmt(battlesNow())} battles`;
  }
  function noteOf(v) {
    return v.kind === 'terr' ? ['Hue: who holds the tile. Strength: how busy it is (√ scale).', "Blue's back line at the bottom."]
      : ['Colour on a √ scale; empty tiles saw nothing.', "Blue's back line at the bottom."];
  }
  function slugOf(v) { return v.kind === 'terr' ? 'territory' : `${v.side}-${v.mode}`; }

  function exportOne(vid) {
    const v = views[vid]; if (!v) return;
    const W = 360, H = 640;
    const e = AL.exportCanvas(titleOf(v), subOf(v), W, H + 76);
    drawMap(e.ctx, e.x, e.y, W, H, v, 2, { radius: 10 });
    drawLegend(e.ctx, e.x, e.y + H + 18, W, v);
    e.ctx.fillStyle = C.dim; e.ctx.font = `11.5px ${AL.FONT}`; e.ctx.textAlign = 'left'; e.ctx.textBaseline = 'alphabetic';
    noteOf(v).forEach((t, k) => e.ctx.fillText(t, e.x, e.y + H + 50 + k * 16));
    AL.downloadCanvas(e.canvas, `arena-lab-heatmap-${slugOf(v)}.png`);
  }
  function exportSheet() {
    const list = ['hmB', 'hmR', 'hmT'].map(id => views[id]);
    if (!list.some(Boolean)) return;
    const W = 320, H = Math.round((W * ROWS) / COLS), gap = 32, head = 26;
    const e = AL.exportCanvas(`Arena heatmaps · ${MODE_NAME[st.mode]}`,
      `All ${AL.fmt(battlesNow())} battles so far · colour on a √ scale · Blue's back line at the bottom of every map`,
      W * 3 + gap * 2, head + H + 40);
    const labels = ['Blue', 'Red', 'Territory control'];
    list.forEach((v, k) => {
      const x = e.x + k * (W + gap), ctx = e.ctx;
      ctx.fillStyle = C.text; ctx.font = `700 14px ${AL.FONT}`; ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'left';
      ctx.fillText(labels[k], x, e.y + 14);
      const sub = v ? (v.kind === 'terr' ? 'unit presence, blue vs red' : `${AL.fmt(v.sum)} ${UNIT[v.mode][0]}`) : 'no data yet';
      const lw = ctx.measureText(labels[k]).width;
      ctx.fillStyle = C.muted; ctx.font = `12px ${AL.FONT}`; ctx.fillText(sub, x + lw + 8, e.y + 14);
      drawMap(ctx, x, e.y + head, W, H, v, 2, { radius: 10 });
      if (v) drawLegend(ctx, x, e.y + head + H + 18, W, v);
    });
    AL.downloadCanvas(e.canvas, `arena-lab-heatmaps-${st.mode}.png`);
  }
  function exportStrip() {
    const items = mult.items.filter(it => it.snap);
    if (!items.length) return;
    const W = 150, H = Math.round((W * ROWS) / COLS), gap = 14, capH = 26, n = items.length;
    const bodyW = Math.max(n * W + (n - 1) * gap, 420);
    const e = AL.exportCanvas('Territory control, step by step',
      `Unit presence, blue vs red, after each of ${n} snapshots · all frames share the final colour scale`, bodyW, H + capH + 40);
    const ctx = e.ctx;
    items.forEach((it, k) => {
      const x = e.x + k * (W + gap), v = views['mp' + mult.items.indexOf(it)];
      drawMap(ctx, x, e.y, W, H, v, 2, { radius: 7 });
      ctx.fillStyle = C.muted; ctx.font = `12px ${AL.FONT}`; ctx.textAlign = 'center'; ctx.textBaseline = 'alphabetic';
      ctx.fillText(`after ${AL.fmt(it.snap.battles)} battles`, x + W / 2, e.y + H + 18);
    });
    drawLegend(ctx, e.x, e.y + H + capH + 10, Math.min(bodyW, 420), { kind: 'terr' });
    AL.downloadCanvas(e.canvas, 'arena-lab-territory-growth.png');
  }
  document.querySelectorAll('[data-png]').forEach(b => b.addEventListener('click', () => exportOne(b.dataset.png)));
  const sheetBtn = $('hmSheet'); if (sheetBtn) sheetBtn.addEventListener('click', exportSheet);
  const gifBtn = $('grGif'); if (gifBtn) gifBtn.addEventListener('click', exportStrip);

  /* ---------- register ---------- */
  setPlayBtn();
  AL.onData(() => renderAll());

  // Open the Analytics tab directly when the page is loaded as /#analytics (harmless otherwise).
  if (location.hash === '#analytics') {
    const tab = document.querySelector('#tabs [data-view=analytics]');
    if (tab) setTimeout(() => tab.click(), 0);
  }
})();
