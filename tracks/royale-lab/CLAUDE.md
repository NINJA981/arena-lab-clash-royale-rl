# Project rules

- **Check GitHub first.** Before building any component (perception, detectors, simulator, emulator/phone control, training method, UI), search GitHub for the latest open-source implementations and reuse or adapt the best one. Build from scratch only what nothing usable covers. Record what was found and why it was or wasn't used.
- **Gameplay policy stays from scratch.** The policy network is trained from random weights with no pretrained gameplay policies and no outside AI APIs (hackathon rule). Reused perception models, simulators and tools are allowed; list them in the README.
- **Phones.** Training Camp only, never ladder Battle. Never use the owner's main game account; always Cancel on "load Google account progress".
- **Disk.** The dev Mac's disk is nearly full. Check `df -h` before long runs; each checkpoint is 16 MB and each recorded match is about 10–40 MB.

# Handoff notes (2026-12-04)

## Goal

Hackathon PS-AI-02 (IEEE RAS VITC "Clash of Commits"): a compact model (<10M params), trained from random weights, that plays Clash Royale live (Training Camp), plus a dashboard. Judging:

| Weight | Criterion |
|---|---|
| 25% | Genuine from-scratch build |
| 30% | Live gameplay |
| 25% | Training rigour and experiments |
| 20% | Efficiency and visualiser |

Training has to happen **inside the 24 h hackathon window**: start a fresh random-weight run at the event and keep its generation 0 and provenance.

## What exists

- `arena_lab/` is the main app: a FastAPI server plus a static dashboard. `./start.sh` serves training on http://127.0.0.1:8765.
- **Policy:** `policy.py`, a 4.06M-parameter MLP actor–critic. Input is RoyaleGym's observation (13,279 floats). Output is 2,305 masked actions: wait, or 4 hand slots × 18 × 32 tiles.
- **Trainer:** `trainer.py`, PPO over N parallel RoyaleSim arenas (Rust engine). Full checkpoints (model, optimizer, RNG, engine snapshots) mean resuming gives bit-identical results; `tests/` checks this.
- **Profiles:** set in `environment.py`.
  - `classic`: the original deck (Zap instead of Mini P.E.K.K.A) at level 11.
  - `arena1`: the real starter deck (Giant, Knight, Archer, Musketeer, Fireball, Arrows, Minions, MiniPekka) at real card levels [3,2,1,3,3,1,1,3], with level-1 towers (King 2400, princess 1400). This matches a new account at Arena 1.
- **Opponents:** `scripted` (lane push), `random`, or `mixed`. `mixed` picks a new opponent per match from push, push_mirror, defend, patient, first-affordable and random.
- **Evaluation:** `evaluation.py` compares a saved generation against random play on held-out seeds, with Wilson 95% intervals.

### Results so far (simulator)

| Model | Opponent | Games | Result |
|---|---|---|---|
| Classic, generation 0 | Lane-push bot | 50 | 42% win rate |
| Random legal actions | Lane-push bot | 50 | 44% win rate |
| Classic, generation 200 | Lane-push bot | 50 | 56% win rate (intervals overlap with random, so not yet a clear win) |
| `arena1-mixed` → `arena1-mixed-cont` | Mixed | ongoing | Generation 849 of 1500 when paused, training win rate 40–50% |

The `arena1-mixed-cont` run is **paused** on the 8765 server because the disk filled up. Resume it from the dashboard, or with `POST /api/control {"action":"pause"}` (the same call toggles).

## Real phones (`arena_lab/live_cr.py`, port 8766)

- **Run it:** `ARENA_PORT=8766 .venv/bin/python -m arena_lab.server`, then open http://127.0.0.1:8766/phones.html to see every phone side by side. Each panel shows the annotated screen (unit boxes, card names and probabilities, elixir, tower HP, the network's placement heatmap and chosen tile), plus Start / Watch only / Stop buttons.
- **Perception** is **Pbatch/ClashRoyaleBuildABot** (MIT), in `vendor/ClashRoyaleBuildABot`, accessed through `arena_lab/crbab.py`. It uses trained OpenVINO detectors for units on both teams, cards, elixir, tower-HP digits, the timer and the screen type.
  - It needs the phone at **720×1280**. The agent runs `adb shell wm size 720x1280` itself; `wm size reset` undoes it.
  - The timer confidence cutoff was lowered from 0.95 to 0.3 for our adb frames.
  - Its lobby detection misses our frames, so after 6 s on an "unknown" screen the agent opens menu → Training Camp itself. It only taps once it has confirmed the blue OK button in the Training Camp dialog, and it never taps the lobby Battle button.
- **Translation:** BuildABot readings are turned into a RoyaleSim `BattleState` (`StateBuilder` in `live.py`), so the simulator-trained network sees the same observation format it trained on.
- **Older fallback:** the hand-written OpenCV perception in `live.py` (`perception: "opencv"`) works at native resolution but is much weaker.
- **Phones:**
  - Samsung SM-S711B (`RZCX904D1QV`), on the throwaway account "ArenaLabAI". The tutorial is done, so it's on Training Camp.
  - Redmi (`ecb9a5f5`), on a fresh guest account. It keeps dropping off ADB.
  - Stay-awake setting: `svc power stayon usb`.
- **Recording.** Every session goes to `runs/real/<serial>/session-*/`:
  - `session.jsonl`: every event and menu tap with its pixel position.
  - One folder per match, `match_NNN/`, containing:
    - `decisions.jsonl`: one line per frame, with the full perception (troop tiles and pixels), the network's card probabilities, its top 5 actions with probabilities, value, the chosen action, and the tap pixels for card and tile.
    - `raw/` and `annotated/` JPEG frames, plus `match.mp4`.
    - `sheet_NN.jpg`: contact sheets of 12 frames each, for review.
    - `steps.npz`: observations, masks, actions, log-probabilities and values, for fine-tuning.
    - `match.json`: the outcome.

## Plan / next steps (in order)

1. **Get the Samsung playing Training Camp continuously** on the BuildABot loop.
   - Review contact sheets after each match: are taps landing on the intended tiles, and are units detected?
   - Fix the tile mapping in `live_cr.tile_px` if they're off.
2. **Second phone.** Reconnect the Redmi, set it to 720×1280, and run both from phones.html.
3. **Better simulator.** voonhous/crforge (Apache-2.0, Java 21) is a tick-exact simulator at about 20k decisions/s.
   - It's cloned in `vendor/crforge`. See `vendor/CRFORGE_NOTES.md`.
   - It's blocked by disk space: it needs a JDK 21 and Gradle, about 3 GB.
   - If it builds, port the trainer to it: better sim-to-real transfer and much faster training.
4. **Fine-tune on real games.** Write `arena_lab/real_finetune.py`: a PPO / advantage-weighted update on `runs/real/**/steps.npz`, with reward = match outcome plus tower-HP change. Save the result as a new generation whose lineage points to the simulator parent.
5. **Model.** Replace the MLP with a small CNN over the 32×18 spatial grid (still under 10M params). Train against the mixed opponents plus self-play snapshots, and consider a short behaviour-cloning warm start from scripted bots (still random-weights start).
6. **Proof of learning for the judges.** Evaluate generations 0, mid and final against random play over 200+ games each, add a reward ablation (`terminal` vs `shaped`), and report real-phone win/loss from `match.json` files.
7. **Disclose in the README:** BuildABot perception (MIT), RoyaleSim / RoyaleGym (simulator), crforge if used. The policy itself is ours, from random weights.

## Don't

- Use GPT or any other outside model to write or edit weights. It breaks the from-scratch rule.
- Commit `*.pt`, `.venv`, `vendor/*/models`, or `runs/real/**/raw|annotated|*.mp4` (too big). Re-download BuildABot's models with `python -c "import sys; sys.path.insert(0,'vendor/ClashRoyaleBuildABot'); from clashroyalebuildabot import install; install.install_models()"`.
