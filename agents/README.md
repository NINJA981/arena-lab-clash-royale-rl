# The three agents

Three team members trained agents in parallel, each on a different simulator. All three meet the hard constraints: under 10M parameters, trained from random weights, no external AI APIs. **CR Agent is the submission** because it has the strongest evaluated results and the only working live-phone path.

| | **CR Agent** (submission) | Royale Lab | Arena Lab |
|---|---|---|---|
| Folder | [`cr-agent/`](cr-agent/) | [`royale-lab/`](royale-lab/) | [`arena-lab/`](arena-lab/) |
| Simulator | Third-party open-source clone (Node), fetched at setup | RoyaleSim 0.1.66 Rust engine via RoyaleGym 0.1.35 (PyPI) | crforge Java battle engine (third party, not shipped) |
| Policy | Board-as-tokens Transformer | MLP actor–critic | Structured-entity PPO policy + distilled student |
| Parameters | **847,619** (counted by `python -m agent.model`) | 4,058,626 (README; checkpoints not shipped) | 374,809 (from the shipped checkpoints) |
| Training | Imitation of the built-in bot → PPO (KL to BC) → self-play | PPO generations over parallel arenas | PPO vs random/scripted; distillation from a scripted teacher |
| Headline result | **99.6%** vs random legal moves; **52.0%** vs built-in bot (1,000 games each, held-out seeds) | gen 200: 56% (28/50) vs scripted; random actions 44% (22/50), so the intervals overlap | PPO: 28% vs random at update 0 and at update 70 (32 games each), no learning; distill: 32/32 vs random, 53% vs scripted (32 games) |
| Evidence | `runs/eval_baselines*.json`, `runs/final_eval.json`, `training_evidence/` | `runs/royale/*/evaluation_*.json`, `history.json` | `models/*/curve.csv`, `models/*/train_log.csv` |
| Live phone play | Yes: 6 Training Camp/tutorial matches, 3 W / 3 L | Screen capture and perception only; autonomous play not claimed | Bridge contracts and dry-run only |
| Dashboard | Streamlit, http://127.0.0.1:8501 | FastAPI control room, http://127.0.0.1:8765 | Parallel-battle dashboard, http://127.0.0.1:8765 |
| Runs without private parts? | Yes, once the simulator is fetched | Yes (`pip install -r requirements.txt`) | No: needs a local crforge build (`ARENA_ENGINE_INSTALL`, `ARENA_TABLES`) |

Royale Lab and Arena Lab both default to port 8765, so run one at a time.

## Isolation rule

The agents share the action codec idea (`0` = wait, `1 + slot·576 + row·18 + col`), but their observations, decks and engine semantics differ. Never load one agent's checkpoint into another, and never put two agents' numbers in one chart or table without labelling which agent each row belongs to.

## Quick starts

**CR Agent**: see the [top-level README](../README.md#verify-in-under-5-minutes).

**Royale Lab**
```bash
cd agents/royale-lab
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m arena_lab.server          # http://127.0.0.1:8765
.venv/bin/python -m unittest discover -s tests -v
```

**Arena Lab** (engine required)
```bash
cd agents/arena-lab
pip install -r requirements.txt
export ARENA_ENGINE_INSTALL=<engine-install> ARENA_TABLES=<tables>
python sim/server.py                          # http://127.0.0.1:8765
python -m agent.model                         # phone CNN parameter count, no engine needed
```
