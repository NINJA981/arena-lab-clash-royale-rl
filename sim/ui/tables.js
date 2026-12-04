/* Arena Lab tables: analytics KPI tiles, the sortable card table, and the Datasets view
   (run folder, file list with downloads, column dictionary). Registers with AL.onData.
   Every region is rewritten only when its own data (or the user's table state) changed. */
(function () {
  const AL = window.AL;
  if (!AL) return;
  const $ = id => document.getElementById(id);
  const esc = AL.esc;

  const pct = r => (r == null ? '—' : `${Math.round(r * 1000) / 10}%`);
  const dec1 = v => (v == null ? '—' : Number(v).toFixed(1));
  const swatch = c => `<i style="display:inline-block;width:9px;height:9px;border-radius:2px;background:${c};margin-right:6px;vertical-align:2px"></i>`;
  const sep = '<span style="color:var(--dim);font-size:inherit;margin:0 7px">·</span>';
  const pair = (a, f) => `${swatch(AL.COLORS.blue)}${f(a[0])}${sep}${swatch(AL.COLORS.red)}${f(a[1])}`;

  /* Remember what each region was last built from; rebuild only on change. */
  const last = {};
  const changed = (key, val) => {
    const s = JSON.stringify(val);
    if (last[key] === s) return false;
    last[key] = s;
    return true;
  };

  /* ------------------------------------------------------------------ KPI tiles */
  function renderKpis(k) {
    const el = $('aKpis');
    if (!el || !k || !changed('kpis', k)) return;
    const n = k.battles || 0;
    const ppb = k.plays_per_battle, epm = k.elixir_per_min;
    const noCost = !epm || (!epm[0] && !epm[1]);
    const tiles = [
      [AL.fmt(k.battles), 'Battles analysed', n ? 'finished battles, refused ones left out' : 'waiting for the first battle'],
      [AL.fmt(k.plays), 'Cards played', 'both sides, every battle'],
      [AL.mmss(k.avg_duration), 'Average match length',
        k.overtime_rate == null ? 'regulation 3:00' : `${pct(k.overtime_rate)} go to overtime`],
      [ppb ? pair(ppb, dec1) : '—', 'Plays per battle', 'blue · red'],
      [noCost ? '—' : pair(epm, v => Number(v).toFixed(2)), 'Elixir per minute',
        noCost ? 'cost data unavailable' : 'blue · red, spent on plays'],
      [pct(k.three_crown_rate), '3-crown rate', 'battles where a side took all three towers'],
    ];
    el.innerHTML = tiles.map(([v, label, ctx]) =>
      `<div class="kpi"><b>${v}</b><span>${esc(label)}</span><small>${esc(ctx)}</small></div>`).join('');
  }

  /* ------------------------------------------------------------------ card table */
  const COLS = [
    { k: 'name', label: 'Card', text: true },
    { k: 'type', label: 'Type', text: true },
    { k: 'plays', label: 'Plays', num: true },
    { k: 'plays_blue', label: 'Blue', num: true },
    { k: 'plays_red', label: 'Red', num: true },
    { k: 'decks', label: 'In decks', num: true },
    { k: 'win_rate', label: 'Win rate when in deck', num: true },
    { k: 'avg_own_row', label: 'Depth', num: true },
    { k: 'avg_cost', label: 'Avg cost', num: true },
  ];
  const TOP = 25, LOWP = 10;
  const state = { key: 'plays', dir: 'desc', q: '', all: false };
  let cards = [], byCard = new Map(), dataVer = 0;

  const table = $('cardTable');
  let tbody = null, tfoot = null;
  if (table) {
    table.innerHTML = `<thead><tr>${COLS.map(c =>
      `<th data-k="${c.k}"${c.num ? ' class="num"' : ''}>${esc(c.label)}</th>`).join('')}</tr></thead><tbody></tbody><tfoot></tfoot>`;
    tbody = table.tBodies[0];
    tfoot = table.tFoot;
    table.tHead.addEventListener('click', e => {
      const th = e.target.closest('th[data-k]');
      if (!th) return;
      const col = COLS.find(c => c.k === th.dataset.k);
      if (state.key === col.k) state.dir = state.dir === 'asc' ? 'desc' : 'asc';
      else { state.key = col.k; state.dir = col.text ? 'asc' : 'desc'; }
      renderTable(true);
    });
    tbody.addEventListener('mousemove', e => {
      const tr = e.target.closest('tr[data-card]');
      const c = tr && byCard.get(tr.dataset.card);
      if (!c) { AL.tip(null); return; }
      AL.tip(cardTip(c), e.clientX, e.clientY);
    });
    tbody.addEventListener('mouseleave', () => AL.tip(null));
  }
  const search = $('cardSearch');
  if (search) search.addEventListener('input', () => { state.q = search.value.trim().toLowerCase(); renderTable(true); });
  const allBtn = $('cardAll');
  if (allBtn) allBtn.addEventListener('click', () => { state.all = !state.all; renderTable(true); });

  function cardTip(c) {
    const total = c.plays || 0;
    const blueShare = total ? Math.round(100 * c.plays_blue / total) : 0;
    const lines = [
      `<b>${esc(c.name)}</b>`,
      `<span style="color:var(--muted)">${esc(c.type)}${c.avg_cost ? ` · ${dec1(c.avg_cost)} elixir` : ''}</span>`,
      `${swatch(AL.COLORS.blue)}${AL.fmt(c.plays_blue)} plays by blue${total ? ` (${blueShare}%)` : ''}`,
      `${swatch(AL.COLORS.red)}${AL.fmt(c.plays_red)} plays by red`,
      c.decks ? `In ${AL.fmt(c.decks)} decks, won ${AL.fmt(c.wins)} (${pct(c.win_rate)})` : 'Not yet in a finished battle\'s deck',
    ];
    if (c.avg_own_row != null) lines.push(`Placed on average ${dec1(c.avg_own_row)} rows from its own back line`);
    if (c.decks && c.decks < LOWP) lines.push('<span style="color:var(--dim)">Fewer than 10 battles: treat the win rate with care</span>');
    return lines.join('<br>');
  }

  function cmp(a, b) {
    const k = state.key, s = state.dir === 'asc' ? 1 : -1;
    const x = a[k], y = b[k];
    const nx = x == null || x === '', ny = y == null || y === '';
    if (nx || ny) return nx && ny ? 0 : nx ? 1 : -1; // empty values always last
    const r = typeof x === 'string' ? x.localeCompare(y, undefined, { sensitivity: 'base' }) : x - y;
    return r * s || (b.plays - a.plays) || String(a.name).localeCompare(b.name);
  }

  function winCell(c) {
    if (c.win_rate == null) return '<td class="num">—</td>';
    const d = c.win_rate - 0.5, w = Math.min(28, Math.abs(d) * 56); // ±50 points spans half the 56px track
    const col = d >= 0 ? 'var(--green)' : 'var(--gold)';
    const bar = `<i style="position:absolute;top:2px;height:5px;border-radius:2px;background:${col};${d >= 0 ? 'left:28px' : `right:28px`};width:${w.toFixed(1)}px"></i>`;
    return `<td class="num${c.decks < LOWP ? ' lowp' : ''}"><span style="display:inline-flex;align-items:center;gap:9px;justify-content:flex-end">${pct(c.win_rate)}` +
      `<i style="position:relative;display:inline-block;width:56px;height:9px;border-radius:3px;background:#1a2233">` +
      `<i style="position:absolute;left:27.5px;top:0;bottom:0;width:1px;background:var(--axis)"></i>${bar}</i></span></td>`;
  }

  function rowHtml(c, maxPlays) {
    const w = maxPlays ? Math.max(2, Math.round(80 * c.plays / maxPlays)) : 2;
    const type = ['troop', 'building', 'spell'].includes(c.type) ? c.type : 'troop';
    return `<tr data-card="${esc(c.card)}">` +
      `<td><span class="tdot ${type}"></span>${esc(c.name)}</td>` +
      `<td style="color:var(--muted)">${esc(c.type)}</td>` +
      `<td class="num"><div class="ibar">${AL.fmt(c.plays)}<i style="display:block;width:80px"><span style="width:${w}px"></span></i></div></td>` +
      `<td class="num">${AL.fmt(c.plays_blue)}</td>` +
      `<td class="num">${AL.fmt(c.plays_red)}</td>` +
      `<td class="num${c.decks < LOWP ? ' lowp' : ''}">${AL.fmt(c.decks)}</td>` +
      winCell(c) +
      `<td class="num">${dec1(c.avg_own_row)}</td>` +
      `<td class="num">${c.avg_cost ? dec1(c.avg_cost) : '—'}</td></tr>`;
  }

  function renderTable(force) {
    if (!tbody) return;
    const sig = { v: dataVer, s: state };
    if (!changed('table', sig) && !force) return;
    if (force) last.table = JSON.stringify(sig);
    table.querySelectorAll('th[data-k]').forEach(th =>
      th.dataset.k === state.key ? th.setAttribute('data-dir', state.dir) : th.removeAttribute('data-dir'));
    const rows = (state.q ? cards.filter(c => String(c.name).toLowerCase().includes(state.q) ||
      String(c.card).toLowerCase().includes(state.q)) : cards.slice()).sort(cmp);
    const shown = state.all ? rows : rows.slice(0, TOP);
    const maxPlays = cards.reduce((m, c) => Math.max(m, c.plays || 0), 0);
    tbody.innerHTML = shown.length ? shown.map(c => rowHtml(c, maxPlays)).join('')
      : `<tr><td colspan="${COLS.length}" style="color:var(--muted);text-align:center;padding:22px">${
        cards.length ? 'No card matches the filter' : 'No cards played yet'}</td></tr>`;
    const note = rows.length > shown.length ? `Showing ${shown.length} of ${rows.length} cards`
      : rows.length ? `${rows.length} card${rows.length === 1 ? '' : 's'}${state.q ? ` matching “${esc(state.q)}”` : ''}` : '';
    tfoot.innerHTML = note ? `<tr><td colspan="${COLS.length}" style="color:var(--dim);font-size:12px;border:0;padding-top:10px">${note}</td></tr>` : '';
    if (allBtn) {
      allBtn.textContent = state.all ? `Show top ${TOP}` : 'Show all';
      allBtn.hidden = !state.all && rows.length <= TOP;
    }
  }

  /* ------------------------------------------------------------------ datasets view */
  const size = b => b == null ? 'built on download'
    : b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(1)} KB` : `${(b / 1048576).toFixed(2)} MB`;
  const UNIT = { 'heatmaps.json': ['grid', 'grids'], 'snapshots.json': ['snapshot', 'snapshots'] };

  function renderDir(dir) {
    const el = $('runDir');
    if (!el || !changed('dir', dir)) return;
    el.innerHTML = `<span style="font-family:var(--font);font-size:11px;text-transform:uppercase;letter-spacing:.8px;color:var(--dim);font-weight:700;margin-right:10px">Run folder</span>${esc(dir || '—')}`;
  }

  function renderFiles(files) {
    const el = $('fileList');
    if (!el || !changed('files', files)) return;
    el.innerHTML = (files || []).map(f => {
      const ext = /\.json$/i.test(f.name) ? 'json' : 'csv';
      const [one, many] = UNIT[f.name] || ['row', 'rows'];
      const rows = f.rows == null ? '—' : `${AL.fmt(f.rows)} ${f.rows === 1 ? one : many}`;
      return `<div class="file"><div class="ext ${ext}">${ext.toUpperCase()}</div>` +
        `<div><b>${esc(f.name)}</b><small>${esc(f.desc || '')}</small></div>` +
        `<div class="n">${rows}</div><div class="n">${size(f.bytes)}</div>` +
        `<a class="btn sm" style="text-decoration:none;color:var(--text)" href="/api/export/${encodeURIComponent(f.name)}" download="${esc(f.name)}">Download</a></div>`;
    }).join('') || '<div class="note">No files yet.</div>';
  }

  const SCHEMA = [
    ['battles.csv', 'One row per finished battle (refused battles are left out).', [
      ['batch', 'Batch number, from 1; a batch is one round of parallel battles'],
      ['battle', 'Battle number within its batch, from 1'],
      ['seed', 'Random seed; the battle replays exactly from seed + both decks'],
      ['outcome', 'Winner: blue | red | draw'],
      ['crowns_blue, crowns_red', 'Towers each side took, 0–3 (3 = king tower)'],
      ['duration_s', 'Match time in seconds; regulation ends at 180, overtime runs to 300'],
      ['overtime', '1 when the battle went past 3:00, else 0'],
      ['plays_blue, plays_red', 'Cards each side played'],
      ['elixir_blue, elixir_red', 'Elixir each side spent on plays (sum of the played cards’ costs)'],
      ['deck_blue, deck_red', 'The eight card ids of each deck, space-separated'],
    ]],
    ['plays.csv', 'One row per card played.', [
      ['batch, battle, seed', 'The battle the play belongs to (joins to battles.csv)'],
      ['side', 'Who played it: blue | red'],
      ['card', 'Card id, as in the decks'],
      ['card_type', 'troop | building | spell'],
      ['col', 'Tile column 0–17, left → right as blue sees the arena'],
      ['row', "Tile row 0–31 in blue's frame: 0 is blue's back line, 31 is red's"],
      ['own_row', "Row from the player's own back line: row for blue, 31 − row for red"],
      ['time_s', 'Match time of the play in seconds (50 ms ticks)'],
      ['cost', 'Elixir cost of the card'],
      ['elixir_before', 'Elixir the player held just before the play'],
    ]],
    ['cards.csv', 'One row per card seen so far; rebuilt after every batch.', [
      ['card, type', 'Card id and troop | building | spell'],
      ['plays', 'Times played, both sides; split into plays_blue and plays_red'],
      ['decks', 'Battles where the card was in a side\'s deck (counted once per side)'],
      ['wins', 'Of those, battles that side won'],
      ['win_rate', 'wins ÷ decks, 0–1; empty with no decks. Under 10 decks it is noisy'],
      ['avg_own_row', "Depth: mean own_row of its plays, 0 = own back line, 31 = enemy's"],
      ['avg_cost', 'Mean elixir paid per play'],
    ]],
  ];

  function renderSchema() {
    const el = $('schema');
    if (!el || el.dataset.built) return;
    el.dataset.built = '1';
    const dl = cols => `<dl style="display:grid;grid-template-columns:max-content 1fr;gap:5px 14px;margin:8px 0 0;line-height:1.45">${
      cols.map(([k, v]) => `<dt style="font-family:var(--mono);font-size:12px;color:var(--text);white-space:nowrap">${
        k.split(', ').map(esc).join('<br>')}</dt><dd style="margin:0">${esc(v)}</dd>`).join('')}</dl>`;
    el.innerHTML =
      `<div style="background:var(--panel2);border:1px solid var(--line);border-radius:11px;padding:10px 13px;margin-bottom:16px;line-height:1.55">` +
      `<b style="color:var(--text)">Coordinates.</b> The arena is 18 × 32 tiles. <code style="font-family:var(--mono);color:var(--text)">col</code> runs 0–17 left → right and ` +
      `<code style="font-family:var(--mono);color:var(--text)">row</code> runs 0–31 from blue's back line to red's, both in blue's frame for every play. ` +
      `<code style="font-family:var(--mono);color:var(--text)">own_row</code> measures from the player's own back line, so blue and red placements compare directly. ` +
      `Heatmap grids in the JSON files are 32 rows × 18 columns with row 0 at blue's back line.</div>` +
      `<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:22px">${SCHEMA.map(([name, about, cols]) =>
        `<section><div style="display:flex;align-items:baseline;gap:10px"><b style="font-family:var(--mono);color:var(--text);font-size:13px">${esc(name)}</b>` +
        `<span style="font-size:12px">${esc(about)}</span></div>${dl(cols)}</section>`).join('')}</div>`;
  }

  /* ------------------------------------------------------------------ entry */
  AL.onData(A => {
    if (!A) return;
    renderKpis(A.kpis);
    const data = A.cards || [];
    const sig = JSON.stringify(data);
    if (sig !== last.cardsData) {
      last.cardsData = sig;
      cards = data;
      dataVer++;
      byCard = new Map(data.map(c => [c.card, c]));
    }
    renderTable(false);
    renderDir(A.dir);
    renderFiles(A.files);
    renderSchema();
  });

  /* Open the view named in the URL hash (#analytics or #data) once on load. */
  const v = location.hash.slice(1);
  if (v === 'analytics' || v === 'data') {
    const b = document.querySelector(`#tabs [data-view=${v}]`);
    if (b) b.click();
  }
})();
