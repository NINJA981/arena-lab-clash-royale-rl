# Arena Lab

**Compact deep learning agent for Clash Royale — trained from blank weights, instrumented end-to-end.**

Arena Lab is a single repository that contains the policy networks, training loops, parallel battle simulator dashboard, observation/action contracts, shipped checkpoints, judge-facing reports, and the technical website used to explain every decision the agent makes.

It also embeds two full training stacks under [`tracks/`](tracks/):

- **`tracks/royale-lab/`** — RoyaleSim/RoyaleGym PPO control room (~4.06M MLP), generation checkpoints, phone bridge
- **`tracks/cr-agent/`** — entity-token Transformer with BC→PPO, headless sim workers, live tooling

> Use **Training Camp** or **Friendly Battles** only. Automating competitive matchmaking can violate the game’s Terms of Service.

---

## Why this repo exists

Hard-coded bots collapse on unfamiliar decks. Huge remote models are too slow for elixir races. This project answers a narrower, harder ask:

1. Design a **&lt;10M parameter** policy.
2. Initialize it from **random weights**.
3. Train it with imitation and/or PPO inside a fast local simulator.
4. Deploy the same action interface to a live Training Camp match.
5. Show **placement heatmaps** and **win-rate from checkpoint 0 → final** on a live dashboard.

Agents evolving this repository should treat [`AGENTS.md`](AGENTS.md) as the scoring rubric and [`PROBLEM.md`](PROBLEM.md) as the immutable brief.

---

## Repository layout

| Path | Responsibility |
|---|---|
| [`tracks/royale-lab/`](tracks/royale-lab/) | **Integrated full stack** — RoyaleSim PPO lab, FastAPI dashboard, live phone path |
| [`tracks/cr-agent/`](tracks/cr-agent/) | **Integrated full stack** — token Transformer BC/PPO, sim bridge, live tooling |
| [`tracks/README.md`](tracks/README.md) | How the two tracks relate; per-track quick starts |
| [`agent/`](agent/) | Curated policy implementations: phone CNN + token Transformer mirrors |
| [`train/`](train/) | Curated BC / PPO / distill entrypoints |
| [`sim/`](sim/) | Curated parallel battle runner + Arena Lab dashboard (`server.py`, `ui/`) |
| [`bridge/`](bridge/) | `GameView` ↔ observation ↔ `Play` contracts; sim-as-device demos |
| [`live/`](live/) | Device / Training Camp path notes |
| [`models/`](models/) | Shipped curated checkpoints, curves, and metadata |
| [`docs/site/`](docs/site/) | Technical website (overview, policy, training, team guide, Decision Lab) |
| [`docs/dashboard/`](docs/dashboard/) | Static mirror of the simulator UI |
| [`reports/`](reports/) | Judge brief + engineering brief |
| [`runs/`](runs/) | Fresh experiment outputs |
| [`data/fixtures/`](data/fixtures/) | Frozen boards / masks for regression |
| [`AGENTS.md`](AGENTS.md) | How coding agents should evaluate and evolve the repo |
| [`PROBLEM.md`](PROBLEM.md) | Challenge statement |

---

## Quick start

### 1. Python env

```bash
python -m venv .venv
# Windows
.\.venv\Scripts\pip install -r requirements.txt
# Unix
.venv/bin/pip install -r requirements.txt
```

Point the local battle engine (required for `sim/` and structured PPO) with env vars:

```bash
# Windows PowerShell
$env:ARENA_ENGINE_INSTALL = "<path-to-engine-install>"
$env:ARENA_TABLES = "<path-to-game-tables>"
```

### 2. Simulator dashboard (live battles + heatmaps)

```bash
python sim/server.py
# open http://127.0.0.1:8765/
```

### 3. Technical website

```bash
python scripts/serve_docs.py
# open http://127.0.0.1:4173/ and http://127.0.0.1:4173/team.html
```

### 4. Count parameters / smoke the phone CNN

```bash
python -m agent.model
```

### 5. Run structured PPO (engine required)

```bash
python train/train_ppo.py --out runs/ppo_smoke --minutes 5 --eval-every 1
```

### 6. Load a shipped checkpoint in the bridge demo

```bash
python bridge/run_sim_demo.py --checkpoint models/ppo/best.pt --battles 3 --realtime
```

---

## Model lineages (shipped)

Full detail: [`models/MANIFEST.md`](models/MANIFEST.md).

| Lineage | Path | Role | Notes |
|---|---|---|---|
| BC Transformer | `models/bc/final.pt` | Imitation of legal teacher plays | ~0.85M-class token policy |
| PPO (Hog curriculum) | `models/ppo/` | Structured-entity PPO vs scripted/random | `best.pt`, `curve.csv`, epoch checkpoints |
| Distill student | `models/distill/` | Compact student distilled from scripted teacher | Update curve + sparse checkpoints |

Every lineage starts from blank weights for the **decision** policy. Perception helpers, if used for live pixels, are separate from the gameplay policy and must not be presented as “pretrained Clash Royale brains.”

---

## Observation & action contract

### Structured seat observation (PPO / distill)

- Seat-oriented board: the learning seat is always at the bottom.
- Header fields (elixir, time, tower HP fractions, …) scaled to ~`[0, 1]`.
- Entity rows: card/type embeddings + side + position + HP; pooled with mean/max.
- Legal mask over the flat action space; illegal logits are suppressed before sampling.

### Phone CNN observation

- Two RGB frames stacked → **6×288×128**, plus elixir scalar in `[0, 1]`.
- Outputs: card logits `(wait + 4 slots)` and per-slot tile maps **32×18**.

### Action codec (shared idea)

```
0                      = wait
1 + slot*576 + row*18 + col = play hand[slot] at tile (col, row)
slot ∈ {0..3}, col ∈ {0..17}, row ∈ {0..31}
```

Tile centres are `(col + 0.5, row + 0.5)` in seat space. Live play converts those centres through a calibrated screen map; the simulator consumes the same integer tile indices.

### Reward (PPO)

- Terminal: `+1` win / `-1` loss / `0` draw.
- Optional potential shaping on tower-HP balance so intermediate pressure is learnable without rewriting the terminal return.

---

## Training stack (technical)

### Behavioral cloning

- Teacher labels = legal scripted (or recorded) decisions.
- Losses: wait/slot cross-entropy + tile cross-entropy on play rows (token policy), or a single masked categorical over 2,305 actions (flat head).
- Always evaluate **checkpoint 0** before claiming imitation progress.

### PPO

- GAE advantages (`γ`, `λ` logged per run).
- Clipped policy objective, value loss, entropy bonus.
- Action masking at both sample time and update time (same temperature policy).
- Opponents: `random`, `wait`, `scripted`, or frozen self-play checkpoints.
- Artifacts: `policy.pt`, `best.pt`, `curve.csv`, `train_log.csv`, `metadata.json` (vocab + schema + provenance).

### Distillation

- Student clones the teacher’s action distribution on states collected in parallel battles.
- Keeps the student under the param budget while transferring scripted competence quickly.

---

## Dashboard & website

| Surface | URL (local) | Source |
|---|---|---|
| Arena Lab battles / heatmaps / analytics | `http://127.0.0.1:8765/` | `sim/server.py` + `sim/ui/` |
| Technical docs + Decision Lab | `http://127.0.0.1:4173/` | `docs/site/` |
| Team engineering guide | `http://127.0.0.1:4173/team.html` | `docs/site/team.html` |

The dashboard streams parallel battles over SSE, renders placement heatmaps, exports datasets, and is the judging instrument for “live instrumentation.” The docs site explains architecture, rewards, mechanics, and the bridge-push decision fixture end-to-end.

Reports for presentation:

- `reports/judge-brief.pptx`
- `reports/engineering-brief.pptx`

---

## Reproducibility checklist

1. Pin engine install + tables paths via env vars; record data version in `metadata.json`.
2. Log `n_params` at train start; abort narrative if ≥10M.
3. Save checkpoint 0 and evaluate it.
4. Prefer fixed-seed eval with N≥200 for headline win rates (±~3.5 pp at 200 games).
5. Name one lineage per chart; never mix BC Transformer metrics with CNN/PPO curves.
6. Keep `docs/site/` synchronized when contracts change.

---

## Safety & scope

- Decision policy: **from scratch**, no external AI APIs.
- Live automation: Training Camp / Friendly only.
- This repository does not redistribute the commercial game client.

---

## For coding agents

1. Read [`AGENTS.md`](AGENTS.md) — scoring rubric and evolution rules.
2. Read [`PROBLEM.md`](PROBLEM.md) — immutable challenge text.
3. Prefer changes that move a rubric score with evidence artifacts under `models/` or `runs/`.
4. Do not add external product URLs, model-hub warm starts, or absolute machine paths to committed docs.
