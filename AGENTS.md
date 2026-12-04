# Agent criteria for Arena Lab

This file is the contract between human authors and coding agents that evolve this repository.
Read it before changing architecture, training, docs, or evaluation claims.

## Mission

Build and improve a **compact (<10M params) deep learning agent trained from blank weights** that plays Clash Royale in real time. Prefer measurable learning over clever if-else bots and over remote LLM APIs.

## How an agent should evaluate this repo

Score a change (or the whole repo) with these weighted criteria. A change that improves one score while silently breaking another is a regression.

| Weight | Criterion | Pass signal | Fail signal |
|---:|---|---|---|
| 25% | **From-scratch integrity** | Policy starts at random init; training scripts and README state blank weights; no gameplay checkpoint imported as a teacher weight | Pretrained gameplay weights, external AI APIs, or unexplained warm starts |
| 30% | **Live competence** | Beats random / naive / scripted baselines in sim; dry-run live path exists; Training Camp / Friendly only | Claims without eval tables; ladder automation; broken observation→action bridge |
| 25% | **Training rigor** | Curves from epoch/update 0; holdout or fixed-seed eval; logged KL/clip/entropy or BC losses; reproducible seeds | Charts without checkpoint zero; missing metadata; unreproducible “best” claims |
| 20% | **Efficiency + instrumentation** | Param count printed and <10M; dashboard shows placement heatmap and win-rate progression | Giant models; no heatmap/telemetry; dashboard decoupled from real decisions |

### Secondary quality gates (any fail blocks merge-quality work)

1. **Contract first** — observation schema, action codec (`wait` + 4×18×32), legality mask, and deck vocabulary stay versioned together with checkpoints.
2. **One lineage per claim** — every chart names a directory under `models/` or `runs/` and a data/table version.
3. **No external leakage** — docs, README, and UI must not advertise external product URLs, third-party model hubs, or outside gameplay weight sources.
4. **Agent-operable** — every capability has a single command in README; paths are repo-relative or env vars (`ARENA_ENGINE_INSTALL`, `ARENA_TABLES`).
5. **Evidence over narrative** — win rates cite N games and opponent; heatmaps cite deck + seat + batch id.

## Repository map (edit in place)

```
tracks/royale-lab/   # full RoyaleSim PPO lab (integrated)
tracks/cr-agent/     # full token-Transformer BC/PPO lab (integrated)
tracks/README.md     # track map + quick starts
agent/               # curated policy mirrors (phone CNN, token transformer)
train/               # curated BC, PPO, distill entrypoints
sim/                 # curated parallel battles + dashboard (port 8765)
bridge/              # GameView ↔ obs ↔ Play contracts and demos
live/                # device / Training Camp path
models/              # curated shipped checkpoints + curves
docs/site/           # technical website (Decision Lab, team guide, mechanics)
docs/dashboard/      # static mirror of the simulator UI
reports/             # judge + engineering briefs
runs/                # fresh experiment outputs (gitignored except samples)
data/fixtures/       # frozen boards + masks for regression
AGENTS.md            # this file
PROBLEM.md           # challenge statement
README.md            # human + agent entrypoint
```

### Track isolation rule

Never load `tracks/royale-lab` checkpoints into `tracks/cr-agent` models (or the reverse). Observation dims, action masking details, and engine semantics differ. Cite one track per metric table.

## Evolution rules for coding agents

1. **Do not invent win rates.** Only write numbers produced by an evaluation command you ran, or already present under `models/**/curve.csv` / `runs/`.
2. **Preserve blank-weight story.** New architectures must print `n_params` and refuse to load unrelated gameplay checkpoints unless the user explicitly asks for a resume of *this* lineage.
3. **Prefer surgical diffs.** Touch the smallest set of files that advances a criterion above.
4. **Keep docs isomorphic to code.** If you change obs shape, action space, or param count, update `docs/site/` and `models/MANIFEST.md` in the same change.
5. **Dashboard is part of the product.** Placement heatmap + win-rate progression must remain driven by real telemetry (`decisions.jsonl` / sim SSE), not static mockups.
6. **Safety.** Automate Training Camp or Friendly Battles only. Never instruct Ladder / Path of Legends automation.
7. **Secrets & paths.** No absolute machine paths in committed docs. Engine location via env vars.

## Definition of done for a training improvement

- [ ] `n_params < 10_000_000` logged
- [ ] Checkpoint 0 evaluated
- [ ] Final checkpoint evaluated on fixed seeds with N≥50 (prefer N≥200)
- [ ] Curve artifact written under `runs/<exp>/` or updated under `models/<lineage>/`
- [ ] README or `models/MANIFEST.md` updated with the lineage name and opponent
- [ ] No new external URLs or third-party weight sources introduced

## Preferred work order

1. Contracts & fixtures (`bridge/`, `data/fixtures/`)
2. Train / eval loop (`train/`, `models/`)
3. Dashboard telemetry (`sim/`, `bridge/decisions.jsonl`)
4. Live dry-run (`live/`, `bridge/run_live.py`)
5. Docs site sync (`docs/site/`)
