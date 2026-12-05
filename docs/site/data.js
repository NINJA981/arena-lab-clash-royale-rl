window.REPO_DATA = {
  repo: {
    name: "arena-lab-clash-royale-rl",
    owner: "NINJA981",
    url: "https://github.com/NINJA981/arena-lab-clash-royale-rl",
    challenge: "PS-AI-02 — Build & Train a Deep Learning Model From Scratch to Play Clash Royale",
    team: "Thanni Lorry",
    params: 847619,
    paramBudget: 10000000,
    checkpointSizeMB: 3.4,
    testsCount: 110,
    coveragePct: 81
  },
  architecture: {
    tokens: "[CLS, STATE, HAND x4, NEXT, UNIT x64] (71 tokens)",
    obsDim: 399,
    nActions: 2305,
    trunk: "3-layer Pre-LN Transformer (d=128, 4 heads, ff=512, GELU)",
    groups: [
      { group: "Embeddings (cards, sides, slots, tiles)", params: 84736, initToBc: 10.13, bcToPpo: 0.153 },
      { group: "Input layers", params: 2176, initToBc: 10.30, bcToPpo: 0.074 },
      { group: "Transformer layer 1", params: 198272, initToBc: 24.71, bcToPpo: 0.437 },
      { group: "Transformer layer 2", params: 198272, initToBc: 22.34, bcToPpo: 0.714 },
      { group: "Transformer layer 3", params: 198272, initToBc: 21.39, bcToPpo: 0.870 },
      { group: "Card / wait head (+ final norm)", params: 16897, initToBc: 31.69, bcToPpo: 0.709 },
      { group: "Tile head (18x32 cross-attn)", params: 132353, initToBc: 34.42, bcToPpo: 0.784 },
      { group: "Value head (detached CLS)", params: 16641, initToBc: 0.00, bcToPpo: 8.463 }
    ],
    fingerprint: {
      l2Seed0ToBc: 17.215,
      l2OtherSeedsToBc: "157 - 159",
      l2Seed0ToPpo: 17.220,
      l2BcToPpo: 0.698,
      valueHeadBitIdenticalAfterBc: true,
      paramsChangedInBc: 830722
    }
  },
  dataset: {
    file: "data/bc_20000.npz",
    sizeGB: 1.41,
    samples: 1376485,
    cardPlays: 601200,
    waits: 775285
  },
  epochs: [
    { step: 0, label: "Init", phase: "init", win: 0.000, crownsFor: 0.070, crownsAgainst: 2.315, cards: 23.51, loss: null, valTileAcc: null, kl: null, ent: null },
    { step: 1, label: "BC 1", phase: "bc", win: 0.460, crownsFor: 0.540, crownsAgainst: 0.610, cards: 33.32, loss: 2.802, valTileAcc: 0.564, kl: null, ent: null },
    { step: 2, label: "BC 2", phase: "bc", win: 0.425, crownsFor: 0.625, crownsAgainst: 0.730, cards: 31.29, loss: 1.127, valTileAcc: 0.613, kl: null, ent: null },
    { step: 3, label: "BC 3", phase: "bc", win: 0.440, crownsFor: 0.545, crownsAgainst: 0.680, cards: 31.11, loss: 0.846, valTileAcc: 0.646, kl: null, ent: null },
    { step: 4, label: "BC 4", phase: "bc", win: 0.500, crownsFor: 0.590, crownsAgainst: 0.595, cards: 31.65, loss: 0.716, valTileAcc: 0.763, kl: null, ent: null },
    { step: 5, label: "BC 5", phase: "bc", win: 0.380, crownsFor: 0.480, crownsAgainst: 0.725, cards: 31.29, loss: 0.602, valTileAcc: 0.777, kl: null, ent: null },
    { step: 6, label: "PPO 1", phase: "ppo-bot", win: 0.445, crownsFor: 0.545, crownsAgainst: 0.740, cards: 32.48, loss: 0.005, valTileAcc: null, kl: 0.000, ent: 0.070 },
    { step: 7, label: "PPO 2", phase: "ppo-bot", win: 0.465, crownsFor: 0.615, crownsAgainst: 0.610, cards: 31.83, loss: 0.007, valTileAcc: null, kl: 0.007, ent: 0.079 },
    { step: 8, label: "PPO 3", phase: "ppo-bot", win: 0.370, crownsFor: 0.480, crownsAgainst: 0.750, cards: 31.33, loss: 0.008, valTileAcc: null, kl: 0.015, ent: 0.083 },
    { step: 9, label: "PPO 4", phase: "ppo-bot", win: 0.435, crownsFor: 0.535, crownsAgainst: 0.705, cards: 31.71, loss: 0.007, valTileAcc: null, kl: 0.015, ent: 0.090 },
    { step: 10, label: "PPO 5", phase: "ppo-bot", win: 0.480, crownsFor: 0.550, crownsAgainst: 0.620, cards: 32.60, loss: 0.007, valTileAcc: null, kl: 0.025, ent: 0.086 },
    { step: 11, label: "PPO 6", phase: "ppo-bot", win: 0.500, crownsFor: 0.595, crownsAgainst: 0.580, cards: 31.54, loss: 0.008, valTileAcc: null, kl: 0.025, ent: 0.086 },
    { step: 12, label: "PPO 7", phase: "ppo-bot", win: 0.495, crownsFor: 0.610, crownsAgainst: 0.610, cards: 32.17, loss: 0.009, valTileAcc: null, kl: 0.030, ent: 0.086 },
    { step: 13, label: "PPO 8", phase: "ppo-bot", win: 0.530, crownsFor: 0.635, crownsAgainst: 0.550, cards: 31.62, loss: 0.009, valTileAcc: null, kl: 0.038, ent: 0.083 },
    { step: 14, label: "PPO 9", phase: "ppo-selfplay", win: 0.475, crownsFor: 0.595, crownsAgainst: 0.615, cards: 31.66, loss: 0.008, valTileAcc: null, kl: 0.033, ent: 0.072 },
    { step: 15, label: "PPO 10", phase: "ppo-selfplay", win: 0.565, crownsFor: 0.645, crownsAgainst: 0.495, cards: 30.46, loss: 0.008, valTileAcc: null, kl: 0.034, ent: 0.083 },
    { step: 16, label: "PPO 11", phase: "ppo-selfplay", win: 0.560, crownsFor: 0.660, crownsAgainst: 0.545, cards: 31.63, loss: 0.009, valTileAcc: null, kl: 0.035, ent: 0.088 },
    { step: 17, label: "PPO 12", phase: "ppo-selfplay", win: 0.615, crownsFor: 0.725, crownsAgainst: 0.500, cards: 30.97, loss: 0.008, valTileAcc: null, kl: 0.036, ent: 0.090 },
    { step: 18, label: "PPO 13", phase: "ppo-selfplay", win: 0.530, crownsFor: 0.610, crownsAgainst: 0.545, cards: 31.12, loss: 0.010, valTileAcc: null, kl: 0.034, ent: 0.087 },
    { step: 19, label: "PPO 14", phase: "ppo-selfplay", win: 0.610, crownsFor: 0.720, crownsAgainst: 0.515, cards: 31.96, loss: 0.008, valTileAcc: null, kl: 0.030, ent: 0.090 }
  ],
  heldOut1000: [
    { opponent: "Idle opponent", initWin: 1.000, initCI: [0.996, 1.000], finalWin: 1.000, finalCI: [0.996, 1.000], crownsFor: 3.00, crownsAgainst: 0.00 },
    { opponent: "Random legal moves", initWin: 0.368, initCI: [0.339, 0.398], finalWin: 0.996, finalCI: [0.990, 0.998], crownsFor: 2.27, crownsAgainst: 0.13 },
    { opponent: "Scripted bot (same deck)", initWin: 0.004, initCI: [0.002, 0.010], finalWin: 0.520, finalCI: [0.489, 0.551], crownsFor: 0.61, crownsAgainst: 0.55 },
    { opponent: "Scripted bot (random deck)", initWin: null, initCI: null, finalWin: 0.669, finalCI: null, crownsFor: null, crownsAgainst: null }
  ],
  latency: [
    { machine: "Apple Silicon (arm64, 1 CPU thread)", meanMs: 1.177, p50Ms: 1.181, p95Ms: 1.224 },
    { machine: "AMD Ryzen 9 8940HX (x86-64, 1 CPU thread)", meanMs: 4.841, p50Ms: 4.685, p95Ms: 5.604 },
    { machine: "End-to-end phone loop (scrcpy + CV + policy + ADB)", meanMs: 100.0, p50Ms: 100.0, p95Ms: 140.0 }
  ],
  deckSweep: [
    { deck: "Random Decks (vs BC)", win: 0.80, crownsFor: 1.45, crownsAgainst: 0.65, lockup: 0.00 },
    { deck: "Hog Cycle", win: 0.80, crownsFor: 1.15, crownsAgainst: 0.35, lockup: 0.00 },
    { deck: "Royal Giant", win: 0.80, crownsFor: 0.80, crownsAgainst: 0.25, lockup: 0.00 },
    { deck: "Air Balloon", win: 0.60, crownsFor: 0.70, crownsAgainst: 0.45, lockup: 0.729 },
    { deck: "Default Mirror", win: 0.55, crownsFor: 0.65, crownsAgainst: 0.60, lockup: 0.00 },
    { deck: "PEKKA Bridge", win: 0.10, crownsFor: 0.05, crownsAgainst: 1.10, lockup: 0.00 }
  ],
  judgesTakes: {
    strengths: [
      { title: "No cherry-picking", detail: "Ships PPO epoch 14 (52.0% on 1,000 unseen seeds) even though epoch 12 hit 56.0% — and discloses both in EVALUATION.md." },
      { title: "Cryptographic-style from-scratch proof", detail: "Seed-0 init fingerprint (17.2 L2 vs 157-159 for other seeds) and bit-identical value head after BC prove training from blank weights." },
      { title: "Exact sim-to-live contract", detail: "399-float observation and 2,305-action legal mask match the Node simulator across 11,200 tested states (test_obs_builder.py)." },
      { title: "Real CI & security hygiene", detail: "110 tests at 81% coverage, ruff + bandit S rules, pip-audit, weights_only=True checkpoint loading, and ToS-safe Training Camp launcher." }
    ],
    critiques: [
      { title: "Small live phone sample (3W / 3L)", detail: "Only 6 live matches on a real phone (2W / 1L after adding enemy badge detection) — not statistically significant on hardware." },
      { title: "Semi-blind live perception", detail: "Without models/units.pt, detect_badges() only detects enemy crimson level badges (no troop types, no HP, and zero visibility of friendly troops)." },
      { title: "Modest PPO lift (+5.3 pp)", detail: "14 PPO epochs (~18 min) swing between 37% and 61.5% on 200-game evals and gain +5.3 pp over BC (46.7% -> 52.0%) due to strong KL anchoring." },
      { title: "Untrained network wins 36.8% vs random", detail: "Legal masking alone lets a random-init network win 36.8% vs uniform random play; the 52.0% scripted-bot result is the real skill proof." },
      { title: "Unused YOLO/Roboflow script optics", detail: "live/train_yolo.py and ROBOFLOW_API_KEY in .env.example can trigger reviewer questions unless clearly shown to be unused in live/play.py." }
    ]
  },
  qa: [
    { cat: "integrity", q: "How do we know you didn't start from pre-trained weights?", a: "agent/train_bc.py sets torch.manual_seed(0) before constructing Policy(). training_evidence/verify_training.py proves checkpoints/bc/final.pt is 17.215 L2 from seed-0 init vs 157-159 from seeds 1-3, and the value head (unused in BC) is bit-identical to seed-0. Epoch 0 wins 0/200 (metrics.jsonl) and 4/1000 vs bot (eval_baselines_init.json)." },
    { cat: "integrity", q: "Did you copy code or weights from hastylmao/Hasty-CR?", a: "No. THIRD_PARTY.md and docs/TECHNICAL.md disclose that only high-level architectural ideas (MIT) were borrowed: board-as-tokens, card pointer + wait logit, 18x32 tile head, detached value head, and split decoding." },
    { cat: "integrity", q: "Did you build the Clash Royale simulator yourselves?", a: "No — we use Tamoura/clash-royale-clone unmodified at pinned commit 23b483e5 (scripts/setup_sim.sh). Our original work is the Python-Node IPC bridge (sim/), 399-float contract, 847,619-param Transformer, BC+PPO training, live perception/ADB loop, and dashboard." },
    { cat: "integrity", q: "Why does live/train_yolo.py mention COCO weights and ROBOFLOW_API_KEY?", a: "It is an unused optional perception experiment (pixels -> bounding boxes, zero gameplay decisions). No detector weights are shipped, and live/play.py makes zero network calls." },
    { cat: "training", q: "Why did PPO only gain +5.3 percentage points over BC (46.7% -> 52.0%)?", a: "Training ran ~85 min total on one laptop (67 min BC + 18 min PPO) with KL-to-BC anchoring so the policy wouldn't forget legal timing. Even so, 52.0% beats the mirrored teacher itself (44.5%) and hits 66.9% against random-deck bots." },
    { cat: "training", q: "Why ship epoch 14 (52.0%) when epoch 12 scored 56.0%?", a: "To avoid cherry-picking. 200-game per-epoch evals have ~+/-3.5 pp sampling noise (swings 37%-61.5%). We re-evaluated epoch 12 on 1,000 unseen seeds (56.0% same deck) and still shipped the final epoch 14 checkpoint." },
    { cat: "training", q: "Why does random-init already win 36.8% against random legal moves?", a: "Uniform random legal play wastes elixir and plays spells on empty tiles, so legal masking + low wait temperature already wins 36.8%. That is why we pair the 99.6% vs-random check with the 52.0% vs-scripted-bot benchmark (up from 0.4% untrained)." },
    { cat: "training", q: "Does the agent generalize beyond the 8-card Giant Beatdown deck?", a: "Against the scripted bot playing random decks in the simulator, win rate rises from 52.0% to 66.9%. In live play, hand template matching is calibrated to the 8-card Giant Beatdown deck." },
    { cat: "live", q: "How does live perception work without a trained vision model?", a: "Hand-written OpenCV rules: HSV purple-pixel bar for elixir, template matching for hand cards, deck-cycle tracking for next card, health-bar/roof color for towers, and crimson level-badge detection (detect_badges) for enemy troops." },
    { cat: "live", q: "How much did the perception gap hurt on the real phone?", a: "Matches 2 and 3 (before detect_badges) were lost 1-2 and 0-3 because the agent never defended. After adding detect_badges, 9 of 29 plays were defensive and it won 3-1 (OT) and 2-0 (overall 6 matches: 3W / 3L)." },
    { cat: "live", q: "Is the --reserve guard in live/play.py a rule-based override?", a: "It is an optional CLI flag (--reserve, default 0 = off) tested in match 6. It reduced broke-elixir time (98s -> 59s) but made play too passive (0-1 loss), so it remains disabled by default." },
    { cat: "live", q: "How do you prevent Supercell ToS violations during live demos?", a: "live/launcher.py only taps Battle during the locked tutorial, then opens Training Camp from the side menu and explicitly refuses multiplayer Battle. All testing uses a secondary account." },
    { cat: "efficiency", q: "How fast is inference vs end-to-end phone latency?", a: "1.18 ms mean (1.22 ms p95) on 1 CPU thread on Apple Silicon, and 4.84 ms (5.60 ms p95) on AMD Ryzen 9 8940HX. End-to-end phone capture + CV + inference + ADB tap is ~100 ms, well inside the 0.5 s sim step." },
    { cat: "efficiency", q: "How do you guarantee live-to-sim observation parity?", a: "Both sim/env.py and live/obs_builder.py emit the identical 399-float vector. test_python_mask_matches_server_mask verifies legal mask parity across 11,200 states, and sanitize_state clamps malformed readings." },
    { cat: "security", q: "What security controls protect checkpoint loading and the dashboard?", a: "All checkpoints load via load_checkpoint() with weights_only=True and repo-path restriction; Streamlit escapes HTML and validates stream URLs (safe_stream_url); npm ci uses --ignore-scripts; ruff bandit S rules and pip-audit run in CI; servers bind to 127.0.0.1." },
    { cat: "security", q: "What is your test coverage and what is excluded?", a: "110 pytest tests at 81% line coverage (80% floor in CI), including an end-to-end pipeline test against the real Node simulator. Hardware-only phone scripts (device, launcher, calibrate, preview) are omitted in pyproject.toml." }
  ],
  improvements: [
    { area: "Code Quality", severity: "High", title: "Deduplicate arena & contract constants", detail: "COLS=18, ROWS=32, TILES=576, OBS_DIM=399, N_ACTIONS=2305 and DEFAULT_DECK are repeated across agent/model.py, sim/env.py, live/obs_builder.py, live/play.py, live/calibrate.py, and dashboard/data.py. Centralize in a shared contract module." },
    { area: "Code Quality", severity: "Medium", title: "Context-manage CREnv & subprocess handles", detail: "Wrap env_bot/env_sp in train_ppo.py with contextlib.ExitStack, close log FD in live/launcher.py::start_agent, and check returncode in live/device.py::adb." },
    { area: "Code Quality", severity: "Medium", title: "Fix edge-case division/env bugs & double build_obs", detail: "Guard len(tr_idx) < batch in train_bc.py, envs==1 in train_ppo.py, and avoid calling build_obs(p) twice in live/play.py::_infer_action." },
    { area: "Testing", severity: "High", title: "Test live/launcher.py ToS safety & Streamer", detail: "Add unit tests for Matcher, ToS battle-button refusal in live/launcher.py, Perceiver.__call__, and Streamer HTTP endpoints in live/play.py." },
    { area: "Accessibility", severity: "Medium", title: "Add live map table fallback & pause-refresh toggle", detail: "Add a top-tile dataframe beside the live MJPEG map, text summary for latency trend, visible tile axis labels, and a pause auto-refresh toggle in dashboard/app.py." },
    { area: "Security", severity: "Medium", title: "Validate --run path & Zip-Slip in train_yolo.py", detail: "Apply path-traversal checks to --run in train_bc.py/train_ppo.py, validate zip member paths in live/train_yolo.py::download, and rotate logs/live.jsonl." },
    { area: "Sim/Live Parity", severity: "High", title: "Fix HAND_ALIAS order & King Tower / friendly unit perception", detail: "Apply HAND_ALIAS before build_mask() in live/play.py::_infer_action so cost-3 Minions isn't masked against cost-4 Baby Dragon, and add friendly unit / King HP detection." }
  ]
};
