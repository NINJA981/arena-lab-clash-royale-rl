# Agent criteria for Arena Lab

This file is the contract between human authors and coding agents that evolve this repository.
Read it before changing architecture, training, docs, or evaluation claims.

## Mission

Build and improve a **compact (<10M params) deep learning agent trained from blank weights** that plays Clash Royale in real time. Prefer measurable learning over clever if-else bots and over remote LLM APIs.

## Quality bar for changes

Changes are measured against the problem's weighted criteria. A change that improves one score while silently breaking another is a regression.

| Weight | Criterion | Pass signal | Fail signal |
|---:|---|---|---|
| 25% | **From-scratch integrity** | Policy starts at random init; training scripts and README state blank weights; no gameplay checkpoint imported as a teacher weight | Pretrained gameplay weights, external AI APIs, or unexplained warm starts |
| 30% | **Live competence** | Beats random / naive / scripted baselines in sim; dry-run live path exists; Training Camp / Friendly only | Claims without eval tables; ladder automation; broken observation→action bridge |
| 25% | **Training rigor** | Curves from epoch/update 0; holdout or fixed-seed eval; logged KL/clip/entropy or BC losses; reproducible seeds | Charts without checkpoint zero; missing metadata; unreproducible “best” claims |
| 20% | **Efficiency + instrumentation** | Param count printed and <10M; dashboard shows placement heatmap and win-rate progression | Giant models; no heatmap/telemetry; dashboard decoupled from real decisions |

### Secondary quality gates (any fail blocks merge-quality work)

1. **Contract first** — observation schema, action codec (`wait` + 4×18×32), legality mask, and deck vocabulary stay versioned together with checkpoints.
2. **One lineage per claim** — every chart names a directory under `agents/<name>/` and a data/table version.
3. **Attribution** — every third-party simulator, library or idea is listed in `THIRD_PARTY.md`; no third-party gameplay weights.
4. **Agent-operable** — every capability has a single command in README; paths are repo-relative or env vars (`ARENA_ENGINE_INSTALL`, `ARENA_TABLES`).
5. **Evidence over narrative** — win rates cite N games and opponent; heatmaps cite deck + seat + batch id.

## Repository map (edit in place)

```
agents/cr-agent/     # SUBMISSION: token Transformer BC -> PPO, live phone, dashboard, evidence
agents/royale-lab/   # RoyaleSim PPO lab
agents/arena-lab/    # crforge PPO/distill, bridge contracts, sim dashboard (8765)
agents/README.md     # the three agents compared
EVALUATION.md        # rubric -> evidence map
docs/site/           # technical website (Decision Lab, team guide, mechanics)
docs/dashboard/      # static mirror of the simulator UI
reports/             # pitch, judge + engineering briefs
AGENTS.md            # this file
PROBLEM.md           # challenge statement
README.md            # human + agent entrypoint
```

### Track isolation rule

Never load one agent's checkpoints into another agent's models (or the reverse). Observation dims, action masking details, and engine semantics differ. Cite one track per metric table.

## Evolution rules for coding agents

1. **Do not invent win rates.** Only write numbers produced by an evaluation command you ran, or already present under `agents/*/runs/` or `agents/arena-lab/models/`.
2. **Preserve blank-weight story.** New architectures must print `n_params` and refuse to load unrelated gameplay checkpoints unless the user explicitly asks for a resume of *this* lineage.
3. **Prefer surgical diffs.** Touch the smallest set of files that advances a criterion above.
4. **Keep docs isomorphic to code.** If you change obs shape, action space, or param count, update `docs/site/` and that agent's `README.md` in the same change.
5. **Dashboard is part of the product.** Placement heatmap + win-rate progression must remain driven by real telemetry (`decisions.jsonl` / sim SSE), not static mockups.
6. **Safety.** Automate Training Camp or Friendly Battles only. Never instruct Ladder / Path of Legends automation.
7. **Secrets & paths.** No absolute machine paths in committed docs. Engine location via env vars.

## Definition of done for a training improvement

- [ ] `n_params < 10_000_000` logged
- [ ] Checkpoint 0 evaluated
- [ ] Final checkpoint evaluated on fixed seeds with N≥50 (prefer N≥200)
- [ ] Curve artifact written under `agents/<name>/runs/` or `agents/arena-lab/models/<lineage>/`
- [ ] The agent's `README.md` updated with the lineage name and opponent
- [ ] New dependencies added to `THIRD_PARTY.md`; no third-party weights

## Preferred work order

1. Submission tests and contracts (`agents/cr-agent/tests/`)
2. Train / eval loop (`agents/cr-agent/agent/`, `agents/cr-agent/runs/`)
3. Dashboard telemetry (`agents/cr-agent/dashboard/`)
4. Live dry-run (`python -m live.play --dry-run` in `agents/cr-agent/`)
5. `EVALUATION.md` and docs site sync (`docs/site/`)
