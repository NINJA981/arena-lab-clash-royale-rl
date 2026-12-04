# Arena Lab — PS-AI-02

Local Clash Royale reinforcement-learning workspace. Custom **4,058,626-parameter** PyTorch actor–critic trained from random weights using PPO, running the **RoyaleSim 0.1.66 Rust engine** through RoyaleGym 0.1.35. No pretrained policies or external AI calls are used by the application.

## Run

```sh
./start.sh
# Open http://127.0.0.1:8765
```

The project `.venv` is configured on this Mac. For a clean installation use Python 3.13:

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m arena_lab.server
```

## Controls

- **Training:** choose total generations, independent arenas (4/8/16/32), rollout length, random seed, reward and opponent. One generation is one PPO update, with four optimization epochs. Arenas share a policy, not battle state; independent engine calls run through a pool of up to four worker threads and inference is batched.
- **Training pace:** 1×, 5×, 20×, 100× or maximum throughput. Pacing limits wall-clock simulation advance per arena. It never changes the engine's 50 ms tick or the policy's 500 ms decision interval. PPO optimization takes additional wall time. Display refresh is separate and drops intermediate frames at high speed.
- **Pause:** stops at a rollout boundary between decisions, or after an in-progress optimizer update. Continue resumes the same run.
- **Save generation:** queues an atomic checkpoint after the current PPO update. If paused mid-rollout, continue to finish the update before the save happens.
- **Save & stop:** finishes the current generation without pacing, writes a full checkpoint, then stops.
- **Generations:** download any save or continue it into a new run. The target is an absolute generation number: continuing generation 30 to target 200 performs 170 additional updates. Parent runs are never overwritten. Configuration affecting reproducibility is inherited.
- **Evaluation:** stop training first; evaluate a saved generation and random legal actions against the same opponent and held-out seed set. Displays wins/draws/losses, Wilson 95% intervals and measured inference latency. Policies use sampled actions, as in training. The evaluator currently tests the blue seat and fixed starter deck; it is not a general ladder-strength benchmark.
- **Android test:** discover online ADB devices and capture the app screen. Autonomous live-app play is **not implemented**: it requires calibrated screen perception translating cards, elixir, troops and towers into the training observation schema. The user is installing an Android emulator. No claim of simulator-to-app transfer is made.

## Training and evidence

`runs/royale/<run>/` contains:

- `generation_000000.pt`: random initialization before any learning.
- `generation_NNNNNN.pt`: model, Adam optimizer, Python/NumPy/Torch random states, engine snapshots, observation memory, environment RNGs, episode counters and training history.
- Matching `.json` files: generation, total steps, file hash, save time and training win rate.
- `config.json`, `environment.json`, `provenance.json`: hyperparameters, engine/data configuration, dependency versions, source hashes and lineage.
- `history.json`: generation-by-generation return, win rate, losses, entropy, throughput and match count.
- `evaluation_*.json`: saved held-out comparisons.

Checkpoint loading accepts only local saves under the run directory. These full-state files use Python serialization; do not replace them with untrusted downloaded checkpoints.

The observation uses RoyaleGym's fair spatial and vector features, without revealing opponent hand or exact hidden elixir. The 2,305 actions are wait + four hand slots × 18 × 32 tile placements. Engine-derived masks exclude illegal actions. The deck is Giant, Knight, Archer, Musketeer, Fireball, Arrows, Minions and Zap. The lane-push opponent alternates its push direction across arena seeds.

Shaped reward is match outcome (+1 / −1 / 0) plus 0.3 × normalized tower damage advantage. Select **Match outcome only** for a reward ablation. Training win rate is a rolling window of up to 100 completed matches, not an evaluation score. An untrained checkpoint and a random-action baseline are different baselines; evaluate generation 0 separately for a before/after comparison.

RoyaleSim is substantially richer than the original prototype but is not the official game and does not guarantee exact match fidelity. RoyaleSim and RoyaleGym are third-party packages installed from PyPI (`royalesim==0.1.66`, `royalegym==0.1.35`; see `requirements.txt`). Simulator observations cannot be obtained from screenshots without a separate perception pipeline. The local arena graphics are schematic state visualizations, not official Clash Royale assets.

The earlier Claude prototype remains in `crbot/` and `runs/main/`. Its eight-card simplified physics and weight-only checkpoints are incompatible with the new model and do not appear in the new generation browser.

## Validation

```sh
.venv/bin/python -m unittest discover -s tests -v
node --check arena_lab/static/app.js
```

Tests cover action legality, engine snapshot continuation and **bit-identical model weights after checkpoint resume versus uninterrupted PPO training**. Desktop/mobile UI checks cover navigation, pause/continue, pace changes, save requests and arena selection. Network speed can affect initial dependency installation; the running trainer and dashboard work locally.

Training done before the competition is development evidence. The problem requires training inside the hackathon window: start a new random-weight run at the event and retain its provenance and generation-0 checkpoint.
