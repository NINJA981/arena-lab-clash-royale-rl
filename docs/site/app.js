(function () {
  "use strict";
  const D = window.REPO_DATA;
  const $ = (id) => document.getElementById(id);

  // Tab navigation (keyboard + ARIA)
  const tabs = Array.from(document.querySelectorAll('nav.tabs button[role="tab"]'));
  const panels = Array.from(document.querySelectorAll('section[role="tabpanel"]'));
  function activateTab(tabId) {
    tabs.forEach((b) => {
      const on = b.getAttribute("aria-controls") === tabId;
      b.setAttribute("aria-selected", String(on));
    });
    panels.forEach((p) => p.classList.toggle("active", p.id === tabId));
  }
  tabs.forEach((b) => b.addEventListener("click", () => activateTab(b.getAttribute("aria-controls"))));

  // PoC 1 & PoC 2 Cards + Tap-to-Jump Code Directory
  const REPO_BLOB = `${D.repo.url}/blob/main`;
  $("poc-grid").innerHTML = [
    {
      badge: "PoC 1 · From-Scratch & Imitation",
      title: "PoC 1 Results: Seed-0 Init -> Behavior Cloning",
      points: [
        "847,619-parameter Transformer (8.48% of 10M budget), initialized from torch.manual_seed(0).",
        "Init L2 fingerprint: 17.215 to BC vs 157-159 for seeds 1-3; value head bit-identical after BC.",
        "Trained on 20,000 games (1,376,485 samples): BC loss 2.802 -> 0.602, tile acc 56.4% -> 77.7%.",
        "1,000-game held-out: 0.4% (init) -> 46.7% (BC) vs scripted bot; 99.6% vs random (final)."
      ],
      tabJump: "tab-training",
      tabLabel: "Tap for Epoch & Weight Tables",
      extUrl: `${REPO_BLOB}/training_evidence/verify_training.py`,
      extLabel: "Open Verification Code ↗"
    },
    {
      badge: "PoC 2 · PPO, Self-Play & Live Tap",
      title: "PoC 2 Results: PPO + Live Phone Tap Execution",
      points: [
        "14 PPO + self-play epochs: 52.0% (520/1000, CI 48.9-55.1%) same-deck; 66.9% random-deck.",
        "Inference: 1.18 ms (arm64) / 4.84 ms (x86-64); end-to-end phone frame-to-tap ~100 ms.",
        "11,200-state mask parity verified between Python live/obs_builder.py and Node sim/env.py.",
        "Live phone (Training Camp, ToS-safe): 6 matches, 3W / 3L (2W / 1L with badge detection)."
      ],
      tabJump: "tab-dashboards",
      tabLabel: "Tap for Live Dashboards",
      extUrl: `${REPO_BLOB}/live/play.py`,
      extLabel: "Open Live Tap Code ↗"
    }
  ].map((p) => `
    <div class="card">
      <div class="kpi-sub">${p.badge}</div>
      <h3>${p.title}</h3>
      <ul class="muted">${p.points.map((pt) => `<li>${pt}</li>`).join("")}</ul>
      <div class="btn-row">
        <button class="btn primary" data-jump-tab="${p.tabJump}">${p.tabLabel}</button>
        <a class="btn" href="${p.extUrl}" target="_blank" rel="noopener">${p.extLabel}</a>
      </div>
    </div>`).join("");

  const CODE_LINKS = [
    { name: "Policy Transformer (847k params)", path: "agent/model.py", desc: "3-layer Pre-LN Transformer, gate pointer, 18x32 tile cross-attention, detached value head." },
    { name: "Behavior Cloning Trainer", path: "agent/train_bc.py", desc: "Seed-0 init and 20,000-game imitation training loop." },
    { name: "PPO & Self-Play Trainer", path: "agent/train_ppo.py", desc: "Clipped PPO, GAE, KL-to-BC anchor, and opponent pool." },
    { name: "Live Play & ADB Tap Loop", path: "live/play.py", desc: "Capture -> perceive -> 399-float obs -> policy -> card/tile ADB tap." },
    { name: "ADB Device & Tapper", path: "live/device.py", desc: "scrcpy/screencap frame capture and coordinate tap execution." },
    { name: "ToS-Safe Training Camp Launcher", path: "live/launcher.py", desc: "Opens Training Camp only and refuses multiplayer Battle." },
    { name: "Observation & Legal Mask Parity", path: "live/obs_builder.py", desc: "Builds the 399-float obs and 2,305-action legal mask." },
    { name: "Vectorized Simulator Bridge", path: "sim/env.py", desc: "Multi-worker Node IPC bridge to pinned Tamoura engine." },
    { name: "Security & Test Suite", path: "tests/test_security.py", desc: "weights_only=True, path checks, input sanitization, and 110 tests." }
  ];

  $("code-links-grid").innerHTML = CODE_LINKS.map((c) => `
    <div class="card">
      <div class="kpi-sub"><code>${c.path}</code></div>
      <h3>${c.name}</h3>
      <p class="muted">${c.desc}</p>
      <div class="btn-row">
        <a class="btn primary" href="${REPO_BLOB}/${c.path}" target="_blank" rel="noopener">Tap to Open Code ↗</a>
      </div>
    </div>`).join("");

  document.querySelectorAll("[data-jump-tab]").forEach((btn) => {
    btn.addEventListener("click", () => activateTab(btn.getAttribute("data-jump-tab")));
  });

  // Probe connected local services for live status dots
  document.querySelectorAll("[data-probe]").forEach((dot) => {
    fetch(dot.getAttribute("data-probe"), { mode: "no-cors" })
      .then(() => dot.classList.add("up"))
      .catch(() => {});
  });

  // Connected Dashboards Hub Cards + Inline Frame Switcher
  const DASHBOARDS = [
    {
      name: "Simulator & Live Heatmaps",
      url: "http://127.0.0.1:8765/",
      desc: "20-battle real-time simulation stream, deployment/presence heatmaps, deck presets, and dataset export.",
      badge: "Port 8765"
    },
    {
      name: "Sim Mechanics Reference",
      url: "http://127.0.0.1:8765/docs",
      desc: "Detailed battle mechanics documentation and verified game rules.",
      badge: "Port 8765/docs"
    },
    {
      name: "Model 1 vs Model 2 Multi-Page",
      url: "http://127.0.0.1:8501/",
      desc: "Multi-page analytics: Heatmaps & Baseline, Self-Eval & Lag, Deck Matchups & Max Win %, Lockup Diagnostics.",
      badge: "Port 8501"
    },
    {
      name: "Main Submission Dashboard",
      url: "http://127.0.0.1:8502/",
      desc: "Held-out 1,000-game results, training curve, per-epoch placement heatmap, and live phone view.",
      badge: "Port 8502"
    },
    {
      name: "Technical Guide & Decision Lab",
      url: "http://127.0.0.1:4173/",
      desc: "Standalone technical documentation covering inputs, policy architecture, training, and interactive decision lab.",
      badge: "Port 4173"
    }
  ];

  $("dashboard-cards").innerHTML = DASHBOARDS.map((d, idx) => `
    <div class="card">
      <div class="kpi-sub">${d.badge}</div>
      <h3>${d.name}</h3>
      <p class="muted">${d.desc}</p>
      <div class="btn-row">
        <button class="btn primary" data-embed-idx="${idx}">View Inline</button>
        <a class="btn" href="${d.url}" target="_blank" rel="noopener">Open Tab ↗</a>
      </div>
    </div>`).join("");

  document.querySelectorAll("[data-embed-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const d = DASHBOARDS[Number(btn.getAttribute("data-embed-idx"))];
      $("portal-frame").src = d.url;
      $("embed-title").innerHTML = `<strong>Embedded View:</strong> ${d.name} (${d.url})`;
      $("embed-ext").href = d.url;
    });
  });

  // Overview KPIs
  $("kpi-grid").innerHTML = [
    { label: "Parameters (Budget <10M)", val: D.repo.params.toLocaleString(), sub: "8.48% of budget · 3.4 MB checkpoint", cls: "ok" },
    { label: "vs Random Legal Moves (1,000 games)", val: "99.6%", sub: "996/1000 · CI [99.0%, 99.8%] · Init: 36.8%", cls: "ok" },
    { label: "vs Scripted Bot Same Deck (1,000)", val: "52.0%", sub: "520/1000 · CI [48.9%, 55.1%] · Init: 0.4%", cls: "ok" },
    { label: "vs Scripted Bot Random Deck (1,000)", val: "66.9%", sub: "Beats mirrored teacher (44.5%)", cls: "ok" },
    { label: "Inference Latency (1 CPU thread)", val: "1.18 ms", sub: "arm64 (p95 1.22 ms) · x86-64: 4.84 ms", cls: "ok" },
    { label: "Test Suite & Coverage", val: `${D.repo.testsCount} tests`, sub: `${D.repo.coveragePct}% line coverage (80% CI floor)`, cls: "ok" },
    { label: "Live Phone Matches (Training Camp)", val: "3W / 3L", sub: "2W / 1L after adding enemy badge detection", cls: "warn" },
    { label: "Training Dataset (bc_20000.npz)", val: "1.38M steps", sub: "601,200 plays + 775,285 waits (1.41 GB)", cls: "" }
  ].map((k) => `<div class="card"><div class="kpi-sub">${k.label}</div><div class="kpi-val ${k.cls}">${k.val}</div><div class="kpi-sub">${k.sub}</div></div>`).join("");

  // SVG Win-Rate Progression Chart
  const W = 820, H = 260, PAD = { l: 48, r: 20, t: 20, b: 34 };
  const pw = W - PAD.l - PAD.r, ph = H - PAD.t - PAD.b;
  const xPos = (i) => PAD.l + (i / (D.epochs.length - 1)) * pw;
  const yPos = (v) => PAD.t + (1 - v) * ph;
  const pts = D.epochs.map((e, i) => `${xPos(i).toFixed(1)},${yPos(e.win).toFixed(1)}`).join(" ");
  const colors = { init: "#94a3b8", bc: "#4c9aff", "ppo-bot": "#f5c542", "ppo-selfplay": "#3ddc97" };
  const dots = D.epochs.map((e, i) =>
    `<circle cx="${xPos(i).toFixed(1)}" cy="${yPos(e.win).toFixed(1)}" r="4.5" fill="${colors[e.phase]}"><title>${e.label}: ${(e.win * 100).toFixed(1)}% win</title></circle>`
  ).join("");
  const gridY = [0, 0.25, 0.5, 0.75, 1.0].map((v) =>
    `<line x1="${PAD.l}" y1="${yPos(v)}" x2="${W - PAD.r}" y2="${yPos(v)}" stroke="#26334d" stroke-dasharray="3,3"/>` +
    `<text x="${PAD.l - 8}" y="${yPos(v) + 4}" text-anchor="end" fill="#94a3b8" font-size="11">${Math.round(v * 100)}%</text>`
  ).join("");
  const teacherY = yPos(0.445);
  $("win-chart").innerHTML = `
    <svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Win rate progression from Epoch 0 to PPO 14">
      ${gridY}
      <line x1="${PAD.l}" y1="${teacherY}" x2="${W - PAD.r}" y2="${teacherY}" stroke="#b48cff" stroke-dasharray="5,4"/>
      <text x="${PAD.l + 6}" y="${teacherY - 6}" fill="#b48cff" font-size="11">Mirrored teacher baseline (44.5%)</text>
      <polyline fill="none" stroke="#4c9aff" stroke-width="2.5" points="${pts}"/>
      ${dots}
      <text x="${xPos(0)}" y="${H - 8}" text-anchor="middle" fill="#94a3b8" font-size="11">Init</text>
      <text x="${xPos(5)}" y="${H - 8}" text-anchor="middle" fill="#4c9aff" font-size="11">BC 5</text>
      <text x="${xPos(13)}" y="${H - 8}" text-anchor="middle" fill="#f5c542" font-size="11">PPO 8</text>
      <text x="${xPos(19)}" y="${H - 8}" text-anchor="middle" fill="#3ddc97" font-size="11">PPO 14</text>
    </svg>`;

  // Tables
  $("heldout-body").innerHTML = D.heldOut1000.map((r) => `
    <tr>
      <td>${r.opponent}</td>
      <td>${r.initWin === null ? "-" : (r.initWin * 100).toFixed(1) + "%"}</td>
      <td>${(r.finalWin * 100).toFixed(1)}%</td>
      <td>${r.finalCI ? `[${(r.finalCI[0] * 100).toFixed(1)}%, ${(r.finalCI[1] * 100).toFixed(1)}%]` : "-"}</td>
      <td>${r.crownsFor === null ? "-" : `${r.crownsFor.toFixed(2)} / ${r.crownsAgainst.toFixed(2)}`}</td>
    </tr>`).join("");

  $("epochs-body").innerHTML = D.epochs.map((e) => `
    <tr>
      <td>${e.label}</td><td>${e.phase}</td><td>${(e.win * 100).toFixed(1)}%</td>
      <td>${e.crownsFor.toFixed(2)} / ${e.crownsAgainst.toFixed(2)}</td><td>${e.cards.toFixed(1)}</td>
      <td>${e.loss === null ? "-" : e.loss.toFixed(3)}</td>
      <td>${e.valTileAcc === null ? "-" : (e.valTileAcc * 100).toFixed(1) + "%"}</td>
      <td>${e.kl === null ? "-" : e.kl.toFixed(3)}</td>
    </tr>`).join("");

  $("arch-body").innerHTML = D.architecture.groups.map((g) => `
    <tr><td>${g.group}</td><td>${g.params.toLocaleString()}</td><td>${g.initToBc.toFixed(2)}%</td><td>${g.bcToPpo.toFixed(3)}%</td></tr>`
  ).join("");

  $("latency-body").innerHTML = D.latency.map((l) => `
    <tr><td>${l.machine}</td><td>${l.meanMs.toFixed(2)} ms</td><td>${l.p50Ms.toFixed(2)} ms</td><td>${l.p95Ms.toFixed(2)} ms</td></tr>`
  ).join("");

  $("deck-body").innerHTML = D.deckSweep.map((d) => `
    <tr><td>${d.deck}</td><td>${(d.win * 100).toFixed(0)}%</td><td>${d.crownsFor.toFixed(2)} / ${d.crownsAgainst.toFixed(2)}</td><td>${(d.lockup * 100).toFixed(1)}%</td></tr>`
  ).join("");

  // Judges' Takes
  $("strengths-list").innerHTML = D.judgesTakes.strengths.map((s) =>
    `<div class="card"><h3><span class="ok">✓</span> ${s.title}</h3><p class="muted">${s.detail}</p></div>`
  ).join("");
  $("critiques-list").innerHTML = D.judgesTakes.critiques.map((c) =>
    `<div class="card"><h3><span class="warn">!</span> ${c.title}</h3><p class="muted">${c.detail}</p></div>`
  ).join("");

  // Searchable Q&A
  function renderQA() {
    const q = $("qa-search").value.trim().toLowerCase();
    const cat = $("qa-cat").value;
    const filtered = D.qa.filter((item) =>
      (cat === "all" || item.cat === cat) &&
      (!q || item.q.toLowerCase().includes(q) || item.a.toLowerCase().includes(q))
    );
    $("qa-count").textContent = `Showing ${filtered.length} of ${D.qa.length} questions`;
    $("qa-list").innerHTML = filtered.map((item) => `
      <details class="qa-item" open>
        <summary><span class="pill-cat">${item.cat}</span>${item.q}</summary>
        <p>${item.a}</p>
      </details>`).join("");
  }
  $("qa-search").addEventListener("input", renderQA);
  $("qa-cat").addEventListener("change", renderQA);
  renderQA();

  // Improvements
  $("improve-body").innerHTML = D.improvements.map((i) => `
    <tr><td>${i.area}</td><td class="sev-${i.severity}">${i.severity}</td><td><strong>${i.title}</strong></td><td>${i.detail}</td></tr>`
  ).join("");
})();
