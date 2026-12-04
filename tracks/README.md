# Integrated source tracks

This monorepo embeds two complete training stacks used for PS-AI-02. Prefer the track that matches the engine and observation contract you are evolving; do not mix their checkpoints or win-rate charts.

| Track | Path | Engine / obs | Policy | Dashboard |
|---|---|---|---|---|
| **Royale Lab** | [`royale-lab/`](royale-lab/) | RoyaleSim via RoyaleGym; fair spatial+vector features (~13k floats) | `ArenaPolicy` MLP actor–critic (~4.06M params), PPO generations | `python -m arena_lab.server` → `http://127.0.0.1:8765` |
| **CR Agent** | [`cr-agent/`](cr-agent/) | Headless Node battle workers + Python env; 399-float entity tokens | Board-as-tokens Transformer (~0.85M), BC then PPO; live phone perception + evidence pack | Streamlit live video dashboard under `dashboard/`, `live/`; pitch + `training_evidence/` |

## Quick start — Royale Lab

```bash
cd tracks/royale-lab
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # Windows
# .venv/bin/pip install -r requirements.txt     # Unix
./start.sh
# or: python -m arena_lab.server
```

Evidence lives under `tracks/royale-lab/runs/`. Full generation checkpoints restore model, optimizer, RNGs, and engine snapshots.

## Quick start — CR Agent

```bash
cd tracks/cr-agent
python -m venv .venv
.venv/Scripts/pip install torch numpy opencv-python pillow adbutils pytest streamlit
npm install
# vendor simulator deps as documented in tracks/cr-agent/README.md
.venv/Scripts/python -m pytest -q tests
.venv/Scripts/python -m agent.train_bc
```

Shipped BC weights: `tracks/cr-agent/checkpoints/bc/final.pt`.

## Relationship to the curated top-level tree

The repo root (`agent/`, `train/`, `sim/`, `bridge/`, `models/`, `docs/`) is the **curated Arena Lab presentation layer** (shared contracts, cleaned docs site, distilled checkpoints). The tracks below are the **full upstream codebases** integrated for reproducibility and agent evolution.

When changing behavior:

1. Edit inside the track you are training.
2. If the change is the “winning” demo path, mirror contracts/docs into the root tree in the same PR.
3. Never load a Royale Lab checkpoint into the CR Agent Transformer (or vice versa).
