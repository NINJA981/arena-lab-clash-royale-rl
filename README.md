# Arena Lab: a Clash Royale agent trained from blank weights

**PS-AI-02 — Build & train a deep learning model from scratch to play Clash Royale** ([problem statement](PROBLEM.md))

Our submission is **CR Agent**: an 847,619-parameter board-as-tokens Transformer. It starts from PyTorch's random initialisation, is trained by imitation and then PPO plus self-play in a headless simulator, and plays live Training Camp matches on an Android phone through screen reading and ADB taps. A Streamlit dashboard shows its win rate from epoch 0 to the final checkpoint, where it places cards, and a live view of the phone.

| | |
|---|---|
| Submission checkpoint | [`agents/cr-agent/checkpoints/ppo/final.pt`](agents/cr-agent/checkpoints/ppo/final.pt) (3.4 MB) |
| Parameters | **847,619** (limit 10,000,000) |
| Initialisation | random (`torch.manual_seed(0)`); no pre-trained gameplay weights, no external AI APIs |
| Full evidence pack | [`agents/cr-agent/training_evidence/EVIDENCE.md`](agents/cr-agent/training_evidence/EVIDENCE.md) |
| Rubric → evidence map | [`EVALUATION.md`](EVALUATION.md) |

---

## Results

All simulator numbers are on **held-out seeds** (starting at 10,000,000, never used in training), with **1,000 games per row**. The 95% intervals are Wilson intervals.

| Opponent | Untrained network (epoch 0) | After imitation (BC) | **Final (BC → PPO → self-play)** | Source |
|---|---|---|---|---|
| Random legal moves | 36.8% (368/1000) | — | **99.6%** (996/1000, CI 99.0–99.8) | [`runs/eval_baselines*.json`](agents/cr-agent/runs/) |
| Simulator's built-in scripted bot, same deck | 0.4% (4/1000) | 46.7% | **52.0%** (520/1000, CI 48.9–55.1)¹ | [`runs/eval_baselines*.json`](agents/cr-agent/runs/), [`final_eval.log`](agents/cr-agent/training_evidence/logs/final_eval.log) |
| Built-in bot with a random deck | — | 61.7% | **66.9%** | [`final_eval.log`](agents/cr-agent/training_evidence/logs/final_eval.log) |
| Idle opponent (never plays; sanity check) | 100% | — | 100% | [`runs/eval_baselines.json`](agents/cr-agent/runs/eval_baselines.json) |

¹ A separate 1,000-game run during training gave 51.7%; both runs are inside each other's interval.

**On a real phone** (Training Camp and the tutorial, against the game's own trainer AI), the record is 3 wins and 3 losses over 6 matches: W 3–0, L 1–2, L 0–3, W 3–1, W 2–0, L 0–1. It is a small sample, documented match by match in [`agents/cr-agent/README.md`](agents/cr-agent/README.md#on-the-phone-so-far) with screenshots in [`training_evidence/images/`](agents/cr-agent/training_evidence/images/INDEX.md).

![Win rate vs the built-in bot by epoch, from random init](agents/cr-agent/training_evidence/charts/02_win_rate_by_epoch.png)

---

## Verify in under 5 minutes

```bash
cd agents/cr-agent
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m agent.model                                # prints 847,619 parameters
.venv/bin/streamlit run dashboard/app.py                       # dashboard -> http://127.0.0.1:8501
```

With the simulator installed (`npm install && npm run setup:sim -- <simulator-git-url>`; see [Limitations](#limitations)):

```bash
.venv/bin/python -m pytest -q tests                            # 12 tests: masks, determinism, live mask == sim mask
.venv/bin/python training_evidence/verify_training.py          # hashes, random-init fingerprint, quick 100-game checks (~30 s)
.venv/bin/python -m agent.eval_baselines --games 1000          # final model vs random / idle / built-in bot
.venv/bin/python -m agent.eval_baselines --ckpt init --games 1000 --out eval_baselines_init.json
```

Retraining from scratch: `python -m agent.train_bc` (20,000 teacher games, then imitation), then `python -m agent.train_ppo`.

---

## Three links

| # | Link | What you see | Start it with |
|---|---|---|---|
| 1 | http://127.0.0.1:4173/ | Technical website: architecture, observation/action contract, training, evaluation, Decision Lab | `python scripts/serve_docs.py` (standard library only) |
| 2 | http://127.0.0.1:4173/team.html | Team engineering guide | same server |
| 3 | http://127.0.0.1:8765/ | Parallel-battle simulator dashboard: 20 live battles, placement heatmaps, analytics | `python agents/arena-lab/sim/server.py` (needs the Arena Lab battle engine, see [agents/arena-lab](agents/arena-lab/README.md)) |

A static copy of link 3 is served at http://127.0.0.1:4173/dashboard/. The submission model's own live dashboard runs at http://127.0.0.1:8501 (see above).

---

## How it works (submission model)

```mermaid
flowchart LR
  subgraph Train["Training (simulator, ~120 games/s)"]
    S[Headless simulator<br/>8 Node workers] -->|399-float obs + legal mask| P
    T[Built-in bot<br/>run on mirrored board] -->|teacher labels| BC[Imitation<br/>20k games]
    BC --> P[Policy<br/>847,619 params]
    P -->|PPO + KL to BC,<br/>then self-play| P
  end
  subgraph Live["Live (Android phone)"]
    C[scrcpy frames] --> R[Screen reading<br/>elixir, hand, towers, enemies]
    R -->|same 399-float obs| P2[Same policy]
    P2 -->|wait or card + tile| A[ADB tap]
  end
  P -. checkpoint .-> P2
  P2 --> D[Dashboard<br/>win rate by epoch,<br/>placement heatmap, live view]
```

- **Observation:** 64 entity tokens `[type, side, x, y, hp, valid]` plus globals (elixir, time, tower HP, hand, next card). The board is mirrored so the agent always plays from the bottom.
- **Action:** `0` = wait, else `1 + slot·576 + row·18 + col`. That is 2,305 actions, masked by the simulator's own deploy rules.
- **Network:** `[CLS, STATE, HAND×4, NEXT, UNIT×64]` tokens → 3-layer Transformer (d=128, 4 heads). It has a gate head (wait + card pointer), an 18×32 tile head and a detached value head.
- **Training:** imitation of the built-in bot (5 epochs; epoch 4 is kept), then PPO with action masking and a KL penalty toward the imitation policy (8 epochs against the bot, then 6 epochs of self-play).
- **Reward:** +1 for a win, −1 for a loss, plus 0.5 × the change in tower-damage difference.

---

## Repository layout

```
README.md            you are here
EVALUATION.md        rubric criterion -> evidence file -> command to check it
PROBLEM.md           challenge statement
THIRD_PARTY.md       everything we did not write, and how it is used
agents/
  README.md          the three agents side by side
  cr-agent/          SUBMISSION: token Transformer, BC -> PPO, live phone play, dashboard, evidence pack
  royale-lab/        supporting experiment: 4.06M MLP actor-critic, PPO in RoyaleSim, FastAPI control room
  arena-lab/         supporting experiment: structured-entity PPO + distillation on a private battle engine, bridge contracts
docs/
  site/              technical website (link 1 and 2)
  dashboard/         static copy of the simulator dashboard
reports/             pitch deck, judge brief, engineering brief
scripts/serve_docs.py
```

The three agents were built in parallel by team members on different simulators. They share the action codec (wait + 4 slots × 18 × 32) but not observations or weights; checkpoints are never loaded across agents. See [`agents/README.md`](agents/README.md).

---

## Limitations

- **Simulator.** CR Agent trains in a third-party open-source Clash Royale clone that we use unmodified. It is not shipped in this repo; `npm run setup:sim -- <url>` fetches it, pinned to commit `23b483e5`. It approximates the real game, and its built-in bot is both the imitation teacher and the main opponent.
- **Live sample is small.** Six phone matches (3 W / 3 L). The simulator results are the statistically meaningful ones.
- **Screen reading is hand-written** (template matching and colour rules, not a trained detector). Enemy troops are seen as positions without types, and our own troops are not seen.
- **Idle-opponent row is a sanity check only.** Even the untrained network wins those games.
- **Supporting agents:** the Royale Lab gen-200 policy wins 56% (28/50) against its scripted opponent while random actions win 44% (22/50); the intervals overlap. The Arena Lab PPO lineage does not beat random (28% at update 0 and at update 70, 32 games each). Its battle engine is private. Both are reported for completeness, not as the submission.

## Rules we follow

- Training Camp / Friendly Battles only, on a secondary account; never ladder.
- Policy weights trained from random init inside this project; no pre-trained gameplay models; no external AI APIs at decision time.
- Third-party code and ideas are listed in [`THIRD_PARTY.md`](THIRD_PARTY.md).

Licensed under MIT ([`LICENSE`](LICENSE)); third-party components keep their own licences.
