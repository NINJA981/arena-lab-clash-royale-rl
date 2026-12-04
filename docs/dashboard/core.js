/* Arena Lab analytics core: shared state, polling, tabs, tooltip and image-download helpers.
   Feature modules (heat.js, charts.js, tables.js) register a renderer with AL.onData(fn);
   fn(A, SNAPS) is called whenever new analytics arrive and on window resize. */
(function () {
  const AL = (window.AL = {
    A: null,            // GET /api/analytics (see analytics.py Analytics.summary)
    SNAPS: [],          // GET /api/snapshots (one entry per finished batch)
    view: 'live',
    renderers: [],
    COLORS: {
      blue: '#338ced', red: '#eb6263', draw: '#5b6780', neutral: '#c6a35a',
      text: '#e8edf4', muted: '#93a0b5', dim: '#8492a6', grid: '#243044', axis: '#3c4b64',
      surface: '#101722', page: '#070b12', tile: '#0d1320',
    },
    FONT: '"Segoe UI Variable Text","Segoe UI Variable","Segoe UI",system-ui,sans-serif',
    ROWS: 32, COLS: 18,
  });

  AL.esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  AL.fmt = n => (n == null ? '—' : Number(n).toLocaleString());
  AL.mmss = s => (s == null ? '—' : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`);

  /* Size a canvas to its CSS box at device pixel ratio. Returns [width, height, dpr]; width 0 when hidden. */
  AL.fitCanvas = cv => {
    const r = cv.getBoundingClientRect(), d = window.devicePixelRatio || 1;
    const w = Math.round(r.width * d), h = Math.round(r.height * d);
    if (w && (cv.width !== w || cv.height !== h)) { cv.width = w; cv.height = h; }
    return [w, h, d];
  };

  AL.onData = fn => { AL.renderers.push(fn); if (AL.A) safe(fn); };
  const safe = fn => { try { fn(AL.A, AL.SNAPS); } catch (e) { console.error(e); } };
  AL.render = () => { if (AL.A && AL.view !== 'live') AL.renderers.forEach(safe); };

  /* ---- tooltip: AL.tip(html, clientX, clientY) / AL.tip(null) to hide ---- */
  const tip = document.getElementById('tip');
  AL.tip = (html, x, y) => {
    if (!html) { tip.classList.remove('show'); return; }
    tip.innerHTML = html;
    tip.classList.add('show');
    const r = tip.getBoundingClientRect();
    let left = x + 14, top = y + 14;
    if (left + r.width > innerWidth - 8) left = x - r.width - 14;
    if (top + r.height > innerHeight - 8) top = y - r.height - 14;
    tip.style.left = left + 'px'; tip.style.top = top + 'px';
  };
  AL.swatch = c => `<span class="sw" style="background:${c}"></span>`;

  /* ---- downloads ---- */
  AL.downloadCanvas = (canvas, filename) => canvas.toBlob(b => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(b); a.download = filename; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }, 'image/png');

  /* A titled export canvas: draws a header (title, subtitle, footer note) and returns
     {canvas, ctx, x, y, w} where (x, y) is the top-left of the free area of width w (CSS px, 2x scale). */
  AL.exportCanvas = (title, subtitle, bodyW, bodyH) => {
    const pad = 28, head = subtitle ? 74 : 54, foot = 34, s = 2;
    const c = document.createElement('canvas');
    c.width = (bodyW + pad * 2) * s; c.height = (bodyH + head + foot) * s;
    const ctx = c.getContext('2d'); ctx.scale(s, s);
    ctx.fillStyle = AL.COLORS.surface; ctx.fillRect(0, 0, bodyW + pad * 2, bodyH + head + foot);
    ctx.fillStyle = AL.COLORS.text; ctx.font = `700 19px ${AL.FONT}`; ctx.fillText(title, pad, 36);
    if (subtitle) { ctx.fillStyle = AL.COLORS.muted; ctx.font = `13px ${AL.FONT}`; ctx.fillText(subtitle, pad, 58); }
    const k = AL.A ? AL.A.kpis : null;
    ctx.fillStyle = AL.COLORS.dim; ctx.font = `11.5px ${AL.FONT}`;
    ctx.fillText(`Arena Lab · battle engine simulation · ${k ? AL.fmt(k.battles) + ' battles' : ''} · ${new Date().toLocaleString()}`,
      pad, bodyH + head + 22);
    return { canvas: c, ctx, x: pad, y: head, w: bodyW };
  };

  /* SVG chart -> titled PNG. The SVG must carry concrete colours (fill/stroke attributes), not CSS vars. */
  AL.svgToPng = async (svg, title, subtitle, filename) => {
    const vb = svg.viewBox.baseVal, W = vb.width || svg.clientWidth, H = vb.height || svg.clientHeight;
    const clone = svg.cloneNode(true);
    clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
    clone.setAttribute('width', W); clone.setAttribute('height', H);
    clone.setAttribute('font-family', AL.FONT);
    const img = new Image();
    img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(clone));
    await img.decode();
    const e = AL.exportCanvas(title, subtitle, W, H);
    e.ctx.drawImage(img, e.x, e.y, W, H);
    AL.downloadCanvas(e.canvas, filename);
  };

  /* ---- views and polling ---- */
  const views = ['live', 'analytics', 'data'];
  document.querySelectorAll('#tabs button').forEach(b => b.onclick = () => setView(b.dataset.view));
  function setView(v) {
    AL.view = v;
    document.querySelectorAll('#tabs button').forEach(b => b.classList.toggle('on', b.dataset.view === v));
    views.forEach(x => document.getElementById('view-' + x).hidden = x !== v);
    if (v !== 'live') refresh(true);
  }
  let busy = false;
  async function refresh(force) {
    if (busy) return; busy = true;
    try {
      const A = await (await fetch('/api/analytics')).json();
      if (force || A.snapshots !== AL.SNAPS.length) AL.SNAPS = await (await fetch('/api/snapshots')).json();
      AL.A = A;
      AL.render();
    } catch (e) { console.error(e); } finally { busy = false; }
  }
  AL.refresh = refresh;
  setInterval(() => { if (AL.view !== 'live' && !document.hidden) refresh(false); }, 2500);
  let rt; addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(AL.render, 120); });
})();
