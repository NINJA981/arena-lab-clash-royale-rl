# Model manifest

All decision policies below were trained from **blank random weights**. Each lineage is self-contained: weights + curve + metadata where available.


## `ppo/` — structured-entity PPO (Hog curriculum)

| File | Purpose |
|---|---|
| `policy.pt` | Last policy snapshot |
| `best.pt` | Best eval snapshot |
| `metadata.json` | Vocab, schema, run provenance |
| `curve.csv` | Eval win-rate over updates |
| `train_log.csv` | Losses / diagnostics |
| `../epoch_curve/checkpoint_XXXXX.pt` | Sparse progression checkpoints |

**Result:** this lineage does not beat random (0.281 at update 0 and 0.281 at update 70, 32 games each). Kept as a negative result; not the submission.

## `distill/` — compact student

| File | Purpose |
|---|---|
| `policy.pt` / `best.pt` | Student snapshots |
| `metadata.json` | Run provenance |
| `curve.csv` / `train_log.csv` | Learning evidence |
| `checkpoint_*.pt` | Sparse update checkpoints |

Teacher labels come from the local engine’s scripted bot (labels only — not loaded as student weights).

## Reporting rules

- Cite the directory name (`ppo` or `distill`) in every chart caption.
- Never average metrics across lineages.
- When publishing a new run, copy artifacts into a new folder under `models/` or leave them in `runs/<exp>/` and link them from this file.
