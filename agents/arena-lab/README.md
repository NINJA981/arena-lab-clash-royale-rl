# Arena Lab (supporting experiment)

Structured-entity PPO and a distilled student on [crforge](https://github.com/voonhous/crforge) (Apache-2.0, by voonhous), a Java battle engine that is not shipped here, plus the GameView ↔ observation ↔ Play bridge contracts and the parallel-battle dashboard.

| Path | What |
|---|---|
| `train/train_ppo.py`, `train/distill.py` | PPO and distillation (need the engine: `ARENA_ENGINE_INSTALL`, `ARENA_TABLES`) |
| `agent/model.py` | Phone CNN policy, 1,806,382 params (`python -m agent.model`, no engine needed); no shipped checkpoint |
| `models/` | Shipped PPO / distill checkpoints (374,809 params) and curves, see `models/MANIFEST.md` |
| `sim/server.py` | Parallel-battle dashboard, http://127.0.0.1:8765 (engine required) |
| `bridge/` | Contracts, round-trip tests and reports |

**Results (honest):** PPO does not beat random (28.1% at update 0 and at update 70, 32 games each, `models/ppo/curve.csv`). Distill wins 32/32 vs random and 53% vs scripted (32 games, `models/distill/curve.csv`). This is not the submission; see [`../README.md`](../README.md).

## Dataset

Simulator output from the dashboard: [`data/sim_dataset/`](data/sim_dataset/README.md).
